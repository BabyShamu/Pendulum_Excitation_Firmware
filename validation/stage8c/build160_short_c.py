"""Build only a nominal 160 MHz short Candidate C from preserved objects."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import build_fault_review as previous

HERE = Path(__file__).resolve().parent
OLD = HERE / "build170_short_c"
PARENT = HERE / "build170_fault_review"
DEST = HERE / "build160_short_c"
CHANGES = (
    ("#define CLOCK_HZ 170000000U", "#define CLOCK_HZ 160000000U"),
    ("#define DEADLINE_CYCLES 850000U", "#define DEADLINE_CYCLES 800000U"),
    ("(85U << RCC_PLLCFGR_PLLN_Pos)", "(80U << RCC_PLLCFGR_PLLN_Pos)"),
    ("TIM2->PSC = 169;", "TIM2->PSC = 159;"),
    ('"STAGE8C170," BENCH_ID "," BENCH_BUILD_ID ",170000000,115200\\r\\n"',
     '"STAGE8C160," BENCH_ID "," BENCH_BUILD_ID ",160000000,115200\\r\\n"'),
)


def verify_inputs(folder: Path) -> dict:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, info in manifest["artifacts"].items():
        path = folder / name
        if path.stat().st_size != info["bytes"] or previous.digest(path) != info["sha256"]:
            raise RuntimeError(f"Preserved artifact changed: {path}")
    for name, expected in manifest.get("source_sha256", {}).items():
        if previous.digest(Path(name)) != expected:
            raise RuntimeError(f"Preserved source changed: {name}")
    return manifest


def main() -> None:
    if DEST.exists():
        raise RuntimeError(f"Build destination exists: {DEST}")
    previous.verify_accepted()
    parent = verify_inputs(PARENT)
    old = verify_inputs(OLD)
    parent_sha = previous.digest(PARENT / "manifest.json")
    old_sha = previous.digest(OLD / "manifest.json")
    if old["previous_manifest_sha256"] != parent_sha:
        raise RuntimeError("Prior short build does not match preserved parent")
    if previous.digest(HERE / "build_short_candidate_c.py") != old["builder_sha256"]:
        raise RuntimeError("Prior short builder changed")
    original = (OLD / "benchmark_short.c").read_text(encoding="utf-8")
    source_text = original
    for before, after in CHANGES:
        if source_text.count(before) != 1:
            raise RuntimeError(f"Unexpected source text: {before}")
        source_text = source_text.replace(before, after)
    source_sha = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    build_id = hashlib.sha256((old["build_identity"] + source_sha).encode("ascii")).hexdigest()[:16]
    compile_command, link_command = old["commands"][:2]
    if ("-c" not in compile_command or str(OLD / "benchmark_short.c") not in compile_command
            or str(OLD / "benchmark.elf") not in link_command):
        raise RuntimeError("Unexpected preserved compilation or link command")
    DEST.mkdir()
    source = DEST / "benchmark_short.c"
    source.write_text(source_text, encoding="utf-8", newline="\n")
    obj = DEST / "benchmark.o"
    elf = DEST / "benchmark.elf"
    commands: list[list[str]] = []
    logs: list[str] = []
    env = os.environ.copy()
    env["PATH"] = str(previous.base.TOOLBIN) + os.pathsep + env.get("PATH", "")

    def run(command: list[str]) -> str:
        commands.append(command)
        result = subprocess.run(command, env=env, text=True, capture_output=True)
        logs.append("$ " + json.dumps(command) + "\n" + result.stdout + result.stderr)
        if result.returncode:
            (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
            raise RuntimeError(f"Command failed: {command[0]} ({result.returncode})")
        return result.stdout

    compile_args = []
    for arg in compile_command:
        if arg == str(OLD / "benchmark_short.c"):
            arg = str(source)
        elif arg == str(OLD / "benchmark.o"):
            arg = str(obj)
        elif arg.startswith("-DBENCH_BUILD_ID="):
            arg = f'-DBENCH_BUILD_ID="{build_id}"'
        compile_args.append(arg)
    run(compile_args)
    link_args = []
    for arg in link_command:
        if arg == str(OLD / "benchmark.o"):
            arg = str(obj)
        elif arg == str(OLD / "benchmark.elf"):
            arg = str(elf)
        elif arg.startswith("-Wl,-Map,"):
            arg = f"-Wl,-Map,{DEST / 'benchmark.map'}"
        link_args.append(arg)
    run(link_args)
    run([str(previous.base.TOOLBIN / "arm-none-eabi-objcopy.exe"), "-O", "binary",
         str(elf), str(DEST / "benchmark.bin")])
    for tool, args, name in (
        ("size", ["-A"], "size.txt"), ("nm", ["-S", "--size-sort"], "symbols.txt"),
        ("nm", ["-u"], "undefined.txt"), ("objdump", ["-d"], "disassembly.txt"),
        ("readelf", ["-A", "-l"], "elf_attributes.txt"),
    ):
        output = run([str(previous.base.TOOLBIN / f"arm-none-eabi-{tool}.exe"), *args, str(elf)])
        (DEST / name).write_text(output, encoding="utf-8")
    if (DEST / "undefined.txt").read_text(encoding="utf-8").strip():
        raise RuntimeError("Undefined symbols")
    symbols = (DEST / "symbols.txt").read_text(encoding="utf-8")
    for name in ("HAL_TIM", "magnet_", "servo_", "motion_", "stepper_",
                 "HAL_GPIO_WritePin", "malloc", "_sbrk"):
        if name in symbols:
            raise RuntimeError(f"Unexpected linked symbol: {name}")
    for name in ("HardFault_Handler", "MemManage_Handler", "BusFault_Handler", "UsageFault_Handler"):
        if not any(f" T {name}" in line for line in symbols.splitlines()):
            raise RuntimeError(f"Missing strong fault handler: {name}")
    if previous.digest(PARENT / "manifest.json") != parent_sha or previous.digest(OLD / "manifest.json") != old_sha:
        raise RuntimeError("Preserved manifest changed")
    verify_inputs(PARENT)
    verify_inputs(OLD)
    previous.verify_accepted()
    (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
    files = {str(p.relative_to(DEST)): {"bytes": p.stat().st_size, "sha256": previous.digest(p)}
             for p in sorted(DEST.rglob("*")) if p.is_file()}
    result = {"build_identity": build_id, "samples": 3000, "nominal_clock_hz": 160000000,
              "previous_short_manifest_sha256": old_sha, "parent_manifest_sha256": parent_sha,
              "builder_sha256": previous.digest(Path(__file__)), "commands": commands,
              "artifacts": files, "note": "Disconnected build; target execution not performed."}
    (DEST / "manifest.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Built nominal 160 MHz short Candidate C; build ID {build_id}")


if __name__ == "__main__":
    main()
