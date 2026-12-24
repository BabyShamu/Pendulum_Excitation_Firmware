"""Record hashes of a completed, disconnected profiling build."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "diagnostics" / "adaptive_fourier_benchmark" / "pio_160_profile"
BUILD = PROJECT / ".pio" / "build" / "governor_profile_160_softfp"
HERE = Path(__file__).resolve().parent
PACKAGES = Path.home() / ".platformio" / "packages"
DEVICE = PACKAGES / "framework-stm32cubeg4" / "Drivers" / "CMSIS" / "Device" / "ST" / "STM32G4xx"
MODULES = ("adaptive_pll", "fourier_scheduler", "actuator_compensation", "excitation_scaling",
           "fourier_command", "predictive_governor", "amplitude_regulator", "low_amplitude_protection")


def info(path: Path) -> dict:
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main() -> None:
    out = BUILD / "provenance.json"
    if out.exists():
        raise RuntimeError(f"Provenance already exists: {out}")
    inputs = [
        PROJECT / "platformio.ini", PROJECT / "profile_sources.py",
        PROJECT / "profile_preamble.h", PROJECT / "profile_epilogue.h",
        PROJECT / "include" / "governor_profile.h", PROJECT / "src" / "main.c",
        PROJECT.parent / "pio_160" / "src" / "benchmark.c",
        PROJECT.parent / "pio_160" / "benchmark.ld",
        PROJECT.parent / "v170" / "workload.h", PROJECT.parent / "v170_fault" / "fault.c",
        ROOT / "validation" / "stage8b_v2" / "offline_pipeline.c",
        ROOT / "validation" / "stage8b_v2" / "offline_pipeline.h",
        DEVICE / "Source" / "Templates" / "system_stm32g4xx.c",
        DEVICE / "Source" / "Templates" / "gcc" / "startup_stm32g474xx.s",
        PACKAGES / "toolchain-gccarmnoneeabi" / "bin" / "arm-none-eabi-gcc.exe",
        Path(__file__),
    ]
    for module in MODULES:
        inputs.extend(sorted((ROOT / "lib" / module / "src").glob("*.[ch]")))
    artifacts = [BUILD / "firmware.bin", BUILD / "firmware.elf", BUILD / "firmware.map",
                 BUILD / "profile_generated" / "benchmark_generated.c",
                 BUILD / "profile_generated" / "governor_generated.c"]
    record = {
        "status": "Disconnected profiling build; no target execution or upload",
        "build_identity": "governor_profile_160_v1",
        "platformio_core": "6.2.0", "ststm32_platform": "19.6.0",
        "toolchain_package": "1.120301.0", "nominal_clock_hz": 160000000,
        "build_command": "platformio run --project-dir diagnostics\\adaptive_fourier_benchmark\\pio_160_profile --environment governor_profile_160_softfp",
        "inputs": {str(path): info(path) for path in inputs},
        "artifacts": {str(path.relative_to(BUILD)): info(path) for path in artifacts},
        "baseline_bin": info(HERE / "build160_short_c" / "benchmark.bin"),
        "warning": "Regenerating or rebuilding can change artifacts; record new provenance after review.",
    }
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Recorded {len(inputs)} inputs and {len(artifacts)} artifacts: {out}")


if __name__ == "__main__":
    main()
