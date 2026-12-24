"""Rebuild isolated benchmark images with diagnostic fault reporting."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import build_170 as previous

ROOT, HERE, base = previous.ROOT, previous.HERE, previous.base
DEST = HERE / "build170_fault_review"
FAULT = ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "v170_fault" / "fault.c"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_accepted() -> dict:
    checkpoint = json.loads((HERE / "manifest_170.json").read_text(encoding="utf-8"))
    for name, info in checkpoint["artifacts_excluding_self"].items():
        path = ROOT / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Accepted checkpoint changed: {path}")
    folder = HERE / "build170_verified"
    build = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, info in build["artifacts"].items():
        path = folder / name
        if path.stat().st_size != info["bytes"] or digest(path) != info["sha256"]:
            raise RuntimeError(f"Accepted build artifact changed: {path}")
    for name, expected in build["source_sha256"].items():
        if digest(Path(name)) != expected:
            raise RuntimeError(f"Accepted build input changed: {name}")
    return build


def main() -> None:
    if DEST.exists():
        raise RuntimeError(f"Build destination exists: {DEST}")
    accepted = verify_accepted()
    inputs = {str(Path(path)): sha for path, sha in accepted["source_sha256"].items()}
    for path in (FAULT, Path(__file__), HERE / "build170_verified" / "benchmark.ld"):
        inputs[str(path)] = digest(path)
    build_id = hashlib.sha256(
        (accepted["build_identity"] + digest(FAULT)).encode("ascii")
    ).hexdigest()[:16]
    DEST.mkdir()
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
            (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
            raise RuntimeError(f"Command exited {p.returncode}: {args[0]}")
        return p.stdout

    compiler = run([str(cc), "--version"]).splitlines()[0]
    folders = [ROOT / "lib" / module / "src" for module in base.MODULES]
    linker = HERE / "build170_verified" / "benchmark.ld"
    for name, high, fpu in (("high_soft", True, False), ("mixed_soft", False, False),
                            ("mixed_softfp", False, True)):
        out = DEST / name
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
        sources = [previous.SOURCE, FAULT, base.STAGE8B / "offline_pipeline.c", base.SYSTEM]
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
        for handler in ("HardFault_Handler", "MemManage_Handler", "BusFault_Handler", "UsageFault_Handler"):
            if not any(f" T {handler}" in line for line in symbols.splitlines()):
                raise RuntimeError(f"Missing strong fault handler {handler} in {name}")
    if any(digest(Path(path)) != sha for path, sha in inputs.items()):
        raise RuntimeError("A build input changed during execution")
    verify_accepted()
    (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
    artifacts = {str(p.relative_to(DEST)): {"bytes": p.stat().st_size, "sha256": digest(p)}
                 for p in sorted(DEST.rglob("*")) if p.is_file()}
    manifest = {"compiler": compiler, "build_identity": build_id, "commands": commands,
                "source_sha256": inputs, "artifacts": artifacts,
                "note": "Fault-reporting variants; no target execution."}
    (DEST / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Built three fault-reporting candidates; recorded {len(artifacts)} artifacts")


if __name__ == "__main__":
    main()
