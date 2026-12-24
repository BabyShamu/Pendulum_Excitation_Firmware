"""Build separate non-actuating ARM benchmark images using cached packages only."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark"
STAGE8B = ROOT / "validation" / "stage8b_v2"
sys.path.insert(0, str(STAGE8B))
import experimental_precision  # noqa: E402

PACKAGES = Path.home() / ".platformio" / "packages"
TOOLBIN = PACKAGES / "toolchain-gccarmnoneeabi" / "bin"
FRAMEWORK = PACKAGES / "framework-stm32cubeg4"
DEVICE = FRAMEWORK / "Drivers" / "CMSIS" / "Device" / "ST" / "STM32G4xx"
STARTUP = DEVICE / "Source" / "Templates" / "gcc" / "startup_stm32g474xx.s"
SYSTEM = DEVICE / "Source" / "Templates" / "system_stm32g4xx.c"
LDSCRIPT = PACKAGES / "tool-ldscripts-ststm32" / "stm32g4" / "STM32G474RETX_FLASH.ld"
MODULES = ("adaptive_pll", "fourier_scheduler", "actuator_compensation",
           "excitation_scaling", "fourier_command", "predictive_governor",
           "amplitude_regulator", "low_amplitude_protection")
WRAPS = ("adaptive_pll_step", "fourier_scheduler_evaluate", "actuator_compensation_evaluate",
         "excitation_scaling_evaluate", "amplitude_regulator_step", "fourier_command_evaluate",
         "predictive_governor_step", "low_amplitude_step")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    build = HERE / "build"
    if build.exists():
        raise RuntimeError("Build destination already exists")
    reference = json.loads((STAGE8B / "final_manifest.json").read_text(encoding="utf-8"))
    for name in ("offline_pipeline.c", "offline_pipeline.h", "experimental_precision.py"):
        if digest(STAGE8B / name) != reference["artifacts_excluding_self_and_caches"][name]["sha256"]:
            raise RuntimeError(f"Stage 8B source changed: {name}")
    paths = [PROJECT / "benchmark.c", STAGE8B / "offline_pipeline.c",
             STAGE8B / "offline_pipeline.h", STARTUP, SYSTEM, LDSCRIPT, Path(__file__)]
    for module in MODULES:
        paths.extend(sorted((ROOT / "lib" / module / "src").glob("*.[ch]")))
    before = {str(path): digest(path) for path in paths}
    build.mkdir()
    env = os.environ.copy()
    env["PATH"] = str(TOOLBIN) + os.pathsep + env.get("PATH", "")
    cc = TOOLBIN / "arm-none-eabi-gcc.exe"
    commands = []
    log = []

    def run(command: list[str]) -> str:
        commands.append(command)
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        log.append("$ " + json.dumps(command) + "\n" + result.stdout + result.stderr)
        if result.returncode:
            (build / "build.log").write_text("\n".join(log), encoding="utf-8")
            raise RuntimeError(f"Command failed with exit {result.returncode}: {command[0]}")
        return result.stdout

    for high, name in ((True, "high"), (False, "mixed")):
        out = build / name
        out.mkdir()
        generated = out / "generated"
        generated.mkdir()
        if high:
            experimental_precision.generate(generated)
        folders = [ROOT / "lib" / module / "src" for module in MODULES]
        flags = ["-std=gnu11", "-Os", "-Wall", "-Wextra", "-Werror",
                 "-fno-fast-math", "-ffp-contract=off", "-ffunction-sections",
                 "-fdata-sections", "-fstack-usage", "-mcpu=cortex-m4", "-mthumb",
                 "-mfloat-abi=soft", "-DSTM32G474xx",
                 f"-DPLL_SINGLE_PRECISION={int(not high)}",
                 f"-DOFFLINE_HIGH_PRECISION={int(high)}"]
        includes = [STAGE8B, generated, *(folders),
                    DEVICE / "Include", FRAMEWORK / "Drivers" / "CMSIS" / "Include"]
        include_flags = [f"-I{path}" for path in includes]
        sources = [PROJECT / "benchmark.c", STAGE8B / "offline_pipeline.c", SYSTEM]
        sources += [(generated if high and folder.parent.name in experimental_precision.INPUTS else folder)
                    / f"{folder.parent.name}.c" for folder in folders]
        objects = []
        for source in [*sources, STARTUP]:
            obj = out / f"{source.stem}.o"
            run([str(cc), *flags, *include_flags, "-c", str(source), "-o", str(obj)])
            objects.append(obj)
        elf = out / "benchmark.elf"
        link = [str(cc), "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft", "-Os",
                "--specs=nano.specs", "--specs=nosys.specs", f"-T{LDSCRIPT}",
                "-Wl,--gc-sections", f"-Wl,-Map,{out / 'benchmark.map'}",
                "-Wl,--print-memory-usage", *[f"-Wl,--wrap={symbol}" for symbol in WRAPS],
                *(str(obj) for obj in objects), "-o", str(elf), "-lm"]
        run(link)
        run([str(TOOLBIN / "arm-none-eabi-objcopy.exe"), "-O", "binary", str(elf), str(out / "benchmark.bin")])
        for tool, args, filename in (
            ("size", ["-A"], "size.txt"), ("nm", ["-S", "--size-sort"], "symbols.txt"),
            ("nm", ["-u"], "undefined.txt"), ("objdump", ["-d"], "disassembly.txt"),
            ("readelf", ["-A", "-l"], "elf_attributes.txt"),
        ):
            result = run([str(TOOLBIN / f"arm-none-eabi-{tool}.exe"), *args, str(elf)])
            (out / filename).write_text(result, encoding="utf-8")
        symbols = (out / "symbols.txt").read_text(encoding="utf-8")
        for forbidden in ("HAL_TIM", "magnet_", "servo_", "motion_", "stepper_",
                          "HAL_GPIO_WritePin", "malloc", "_sbrk"):
            if forbidden in symbols:
                raise RuntimeError(f"Forbidden dependency {forbidden} in {name}")
    if any(digest(Path(path)) != expected for path, expected in before.items()):
        raise RuntimeError("An input source changed during the build; stop")
    (build / "build.log").write_text("\n".join(log), encoding="utf-8")
    artifacts = {str(p.relative_to(build)): {"bytes": p.stat().st_size, "sha256": digest(p)}
                 for p in sorted(build.rglob("*")) if p.is_file()}
    manifest = {"commands": commands, "source_sha256": before, "artifacts": artifacts,
                "compiler": run([str(cc), "--version"]).splitlines()[0],
                "candidate_note": "Two independent images; no upload or target execution."}
    (build / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"artifacts": len(artifacts), "images": ["high", "mixed"]}, indent=2))


if __name__ == "__main__":
    main()
