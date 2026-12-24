"""Build isolated 170 MHz diagnostics with the existing cached ARM toolchain."""
from __future__ import annotations

import hashlib
import argparse
import json
import os
import subprocess
from pathlib import Path

import build_benchmark as base

ROOT = base.ROOT
HERE = Path(__file__).resolve().parent
SOURCE = ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "v170" / "benchmark.c"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_baseline() -> None:
    old = json.loads((HERE / "final_manifest.json").read_text(encoding="utf-8"))
    for name, info in old["artifacts_excluding_self_and_caches"].items():
        path = ROOT / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Original Stage 8C artifact changed: {path}")
    readiness = json.loads((HERE / "readiness_manifest.json").read_text(encoding="utf-8"))
    for name, info in readiness["artifacts_excluding_self"].items():
        path = HERE / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Readiness artifact changed: {path}")
    reference = json.loads((base.STAGE8B / "final_manifest.json").read_text(encoding="utf-8"))
    for name in ("offline_pipeline.c", "offline_pipeline.h", "experimental_precision.py"):
        if digest(base.STAGE8B / name) != reference["artifacts_excluding_self_and_caches"][name]["sha256"]:
            raise RuntimeError(f"Stage 8B source changed: {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "build170_verified")
    build = parser.parse_args().output.resolve()
    if build.exists():
        raise RuntimeError(f"Build destination already exists: {build}")
    verify_baseline()
    inputs = [SOURCE, SOURCE.parent / "workload.h", Path(__file__), Path(base.__file__), base.LDSCRIPT,
              base.STARTUP, base.SYSTEM, base.STAGE8B / "offline_pipeline.c",
              base.STAGE8B / "offline_pipeline.h", base.STAGE8B / "experimental_precision.py"]
    for module in base.MODULES:
        inputs.extend(sorted((ROOT / "lib" / module / "src").glob("*.[ch]")))
    before = {str(p): digest(p) for p in inputs}
    build_id = hashlib.sha256(
        (before[str(SOURCE)] + before[str(SOURCE.parent / "workload.h")]).encode("ascii")
    ).hexdigest()[:16]
    build.mkdir()
    original_ld = base.LDSCRIPT.read_text(encoding="utf-8")
    old = "_Min_Stack_Size = 0x400;"
    if original_ld.count(old) != 1:
        raise RuntimeError("Unexpected linker stack declaration")
    linker_text = original_ld.replace(
        old, "_Min_Stack_Size = 0x4000;\n"
             "__stack_limit = _estack - _Min_Stack_Size;\n"
             'ASSERT(_end + _Min_Heap_Size <= __stack_limit, "stack overlaps data or heap")')
    linker = build / "benchmark.ld"
    linker.write_text(linker_text, encoding="utf-8")
    env = os.environ.copy()
    env["PATH"] = str(base.TOOLBIN) + os.pathsep + env.get("PATH", "")
    cc = base.TOOLBIN / "arm-none-eabi-gcc.exe"
    commands: list[list[str]] = []
    logs: list[str] = []

    def run(args: list[str]) -> str:
        commands.append(args)
        p = subprocess.run(args, env=env, capture_output=True, text=True)
        logs.append("$ " + json.dumps(args) + "\n" + p.stdout + p.stderr)
        if p.returncode:
            (build / "build.log").write_text("\n".join(logs), encoding="utf-8")
            raise RuntimeError(f"Command exited {p.returncode}: {args[0]}")
        return p.stdout

    version = run([str(cc), "--version"]).splitlines()[0]
    folders = [ROOT / "lib" / module / "src" for module in base.MODULES]
    for name, high, fpu in (("high_soft", True, False), ("mixed_soft", False, False),
                            ("mixed_softfp", False, True)):
        out = build / name
        out.mkdir()
        generated = out / "generated"
        generated.mkdir()
        if high:
            base.experimental_precision.generate(generated)
        arch = ["-mcpu=cortex-m4", "-mthumb"] + (
            ["-mfpu=fpv4-sp-d16", "-mfloat-abi=softfp"] if fpu else ["-mfloat-abi=soft"])
        flags = ["-std=gnu11", "-Os", "-Wall", "-Wextra", "-Werror",
                 "-fno-fast-math", "-ffp-contract=off", "-ffunction-sections",
                 "-fdata-sections", "-fstack-usage", *arch, "-DSTM32G474xx",
                 f"-DPLL_SINGLE_PRECISION={int(not high)}",
                 f"-DOFFLINE_HIGH_PRECISION={int(high)}", f'-DBENCH_ID="{name}"',
                 f'-DBENCH_BUILD_ID="{build_id}"']
        includes = [base.STAGE8B, generated, *folders, base.DEVICE / "Include",
                    base.FRAMEWORK / "Drivers" / "CMSIS" / "Include"]
        sources = [SOURCE, base.STAGE8B / "offline_pipeline.c", base.SYSTEM]
        sources += [(generated if high and p.parent.name in base.experimental_precision.INPUTS else p)
                    / f"{p.parent.name}.c" for p in folders]
        objects = []
        for src in [*sources, base.STARTUP]:
            obj = out / f"{src.stem}.o"
            run([str(cc), *flags, *[f"-I{p}" for p in includes], "-c", str(src), "-o", str(obj)])
            objects.append(obj)
        elf = out / "benchmark.elf"
        run([str(cc), *arch, "-Os", "--specs=nano.specs", "--specs=nosys.specs",
             f"-T{linker}", "-Wl,--gc-sections", f"-Wl,-Map,{out / 'benchmark.map'}",
             "-Wl,--print-memory-usage", *[f"-Wl,--wrap={x}" for x in base.WRAPS],
             *(str(p) for p in objects), "-o", str(elf), "-lm"])
        run([str(base.TOOLBIN / "arm-none-eabi-objcopy.exe"), "-O", "binary", str(elf),
             str(out / "benchmark.bin")])
        for tool, args, dest in (
            ("size", ["-A"], "size.txt"), ("nm", ["-S", "--size-sort"], "symbols.txt"),
            ("nm", ["-u"], "undefined.txt"), ("objdump", ["-d"], "disassembly.txt"),
            ("readelf", ["-A", "-l"], "elf_attributes.txt"),
        ):
            result = run([str(base.TOOLBIN / f"arm-none-eabi-{tool}.exe"), *args, str(elf)])
            (out / dest).write_text(result, encoding="utf-8")
        symbols = (out / "symbols.txt").read_text(encoding="utf-8")
        for forbidden in ("HAL_TIM", "magnet_", "servo_", "motion_", "stepper_",
                          "HAL_GPIO_WritePin", "malloc", "_sbrk"):
            if forbidden in symbols:
                raise RuntimeError(f"Unexpected linked symbol {forbidden} in {name}")
        if (out / "undefined.txt").read_text(encoding="utf-8").strip():
            raise RuntimeError(f"Undefined symbols in {name}")
    if any(digest(Path(path)) != sha for path, sha in before.items()):
        raise RuntimeError("An input changed during build; stop")
    verify_baseline()
    (build / "build.log").write_text("\n".join(logs), encoding="utf-8")
    artifacts = {str(p.relative_to(build)): {"bytes": p.stat().st_size, "sha256": digest(p)}
                 for p in sorted(build.rglob("*")) if p.is_file()}
    manifest = {"compiler": version, "build_identity": build_id, "commands": commands, "source_sha256": before,
                "artifacts": artifacts, "note": "Disconnected build; target execution not performed."}
    (build / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built three candidates; recorded {len(artifacts)} artifacts")


if __name__ == "__main__":
    main()
