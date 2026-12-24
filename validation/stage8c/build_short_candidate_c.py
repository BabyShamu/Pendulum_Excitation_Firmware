"""Build a 3,000-sample Candidate C from the preserved 12,000-sample build."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import build_fault_review as prior

HERE = Path(__file__).resolve().parent
OLD = HERE / "build170_fault_review"
DEST = HERE / "build170_short_c"


def main() -> None:
    if DEST.exists():
        raise RuntimeError(f"Destination already exists: {DEST}")
    prior.verify_accepted()
    manifest_path = OLD / "manifest.json"
    old_manifest_sha = prior.digest(manifest_path)
    old = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, info in old["artifacts"].items():
        path = OLD / name
        if path.stat().st_size != info["bytes"] or prior.digest(path) != info["sha256"]:
            raise RuntimeError(f"Prior artifact changed: {path}")
    for name, expected in old["source_sha256"].items():
        if prior.digest(Path(name)) != expected:
            raise RuntimeError(f"Prior source changed: {name}")

    original = prior.previous.SOURCE.read_text(encoding="utf-8")
    before = "n < 12000U && !failure_code"
    after = "n < 3000U && !failure_code"
    if original.count(before) != 1:
        raise RuntimeError("Unexpected benchmark loop")
    short_source = original.replace(before, after)
    build_id = hashlib.sha256(
        (old["build_identity"] + hashlib.sha256(short_source.encode("utf-8")).hexdigest()).encode("ascii")
    ).hexdigest()[:16]
    compile_commands = [cmd for cmd in old["commands"]
                        if "-c" in cmd and str(prior.previous.SOURCE) in cmd
                        and '-DBENCH_ID="mixed_softfp"' in cmd]
    link_commands = [cmd for cmd in old["commands"]
                     if any("-Map," in arg and "mixed_softfp" in arg for arg in cmd)]
    if len(compile_commands) != 1 or len(link_commands) != 1:
        raise RuntimeError("Cannot uniquely identify prior compiler and linker commands")
    DEST.mkdir()
    source = DEST / "benchmark_short.c"
    source.write_text(short_source, encoding="utf-8", newline="\n")
    obj = DEST / "benchmark.o"
    elf = DEST / "benchmark.elf"
    old_obj = OLD / "mixed_softfp" / "benchmark.o"
    old_elf = OLD / "mixed_softfp" / "benchmark.elf"
    commands: list[list[str]] = []
    logs: list[str] = []
    env = os.environ.copy()
    env["PATH"] = str(prior.base.TOOLBIN) + os.pathsep + env.get("PATH", "")

    def run(command: list[str]) -> str:
        commands.append(command)
        result = subprocess.run(command, env=env, text=True, capture_output=True)
        logs.append("$ " + json.dumps(command) + "\n" + result.stdout + result.stderr)
        if result.returncode:
            (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
            raise RuntimeError(f"Command failed: {command[0]} ({result.returncode})")
        return result.stdout

    compile_command = []
    for arg in compile_commands[0]:
        if arg == str(prior.previous.SOURCE):
            arg = str(source)
        elif arg == str(old_obj):
            arg = str(obj)
        elif arg.startswith("-DBENCH_BUILD_ID="):
            arg = f'-DBENCH_BUILD_ID="{build_id}"'
        compile_command.append(arg)
    compile_command.insert(-4, f"-I{prior.previous.SOURCE.parent}")
    run(compile_command)
    link_command = []
    for arg in link_commands[0]:
        if arg == str(old_obj):
            arg = str(obj)
        elif arg == str(old_elf):
            arg = str(elf)
        elif arg.startswith("-Wl,-Map,"):
            arg = f"-Wl,-Map,{DEST / 'benchmark.map'}"
        link_command.append(arg)
    run(link_command)
    run([str(prior.base.TOOLBIN / "arm-none-eabi-objcopy.exe"), "-O", "binary",
         str(elf), str(DEST / "benchmark.bin")])
    for tool, args, name in (
        ("size", ["-A"], "size.txt"), ("nm", ["-S", "--size-sort"], "symbols.txt"),
        ("nm", ["-u"], "undefined.txt"), ("objdump", ["-d"], "disassembly.txt"),
        ("readelf", ["-A", "-l"], "elf_attributes.txt"),
    ):
        output = run([str(prior.base.TOOLBIN / f"arm-none-eabi-{tool}.exe"), *args, str(elf)])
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
    if prior.digest(manifest_path) != old_manifest_sha:
        raise RuntimeError("Prior manifest changed")
    for name, info in old["artifacts"].items():
        path = OLD / name
        if path.stat().st_size != info["bytes"] or prior.digest(path) != info["sha256"]:
            raise RuntimeError(f"Prior artifact changed during build: {path}")
    for name, expected in old["source_sha256"].items():
        if prior.digest(Path(name)) != expected:
            raise RuntimeError(f"Prior source changed during build: {name}")
    prior.verify_accepted()
    (DEST / "build.log").write_text("\n".join(logs), encoding="utf-8")
    files = {str(p.relative_to(DEST)): {"bytes": p.stat().st_size, "sha256": prior.digest(p)}
             for p in sorted(DEST.rglob("*")) if p.is_file()}
    result = {"build_identity": build_id, "samples": 3000,
              "previous_manifest_sha256": prior.digest(manifest_path),
              "builder_sha256": prior.digest(Path(__file__)), "commands": commands,
              "artifacts": files, "note": "Disconnected build; target execution not performed."}
    (DEST / "manifest.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Built 3000-sample Candidate C; build ID {build_id}")


if __name__ == "__main__":
    main()
