#!/usr/bin/env python3
"""Compile diagnostic and PLL C translation units with cached ARM GCC only."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "diagnostics" / "adaptive_pll_passive"
TOOLCHAIN = (
    Path(os.environ["ARM_GCC_HOME"])
    if "ARM_GCC_HOME" in os.environ
    else Path.home() / ".platformio" / "packages" / "toolchain-gccarmnoneeabi"
)
FRAMEWORK = (
    Path(os.environ["STM32CUBE_G4_HOME"])
    if "STM32CUBE_G4_HOME" in os.environ
    else Path.home() / ".platformio" / "packages" / "framework-stm32cubeg4"
)


def run(command: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")
    if result.returncode:
        raise SystemExit(result.returncode)
    return result.stdout + result.stderr


def main() -> int:
    bin_dir = TOOLCHAIN / "bin"
    compiler = bin_dir / "arm-none-eabi-gcc.exe"
    size_tool = bin_dir / "arm-none-eabi-size.exe"
    nm_tool = bin_dir / "arm-none-eabi-nm.exe"
    hal_inc = FRAMEWORK / "Drivers" / "STM32G4xx_HAL_Driver" / "Inc"
    cmsis_inc = FRAMEWORK / "Drivers" / "CMSIS" / "Include"
    device_inc = FRAMEWORK / "Drivers" / "CMSIS" / "Device" / "ST" / "STM32G4xx" / "Include"
    if not compiler.is_file() or not hal_inc.is_dir() or not device_inc.is_dir():
        raise SystemExit("cached ARM GCC or STM32CubeG4 headers are unavailable")

    child_env = os.environ.copy()
    child_env["PATH"] = str(bin_dir) + os.pathsep + child_env.get("PATH", "")
    include_flags = [
        f"-I{PROJECT / 'include'}",
        f"-I{ROOT / 'lib' / 'adaptive_pll' / 'src'}",
        f"-I{hal_inc}",
        f"-I{hal_inc / 'Legacy'}",
        f"-I{cmsis_inc}",
        f"-I{device_inc}",
    ]
    compile_flags = [
        "-std=gnu11",
        "-Os",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-common",
        "-mcpu=cortex-m4",
        "-mthumb",
        "-mfpu=fpv4-sp-d16",
        "-mfloat-abi=hard",
        "-DSTM32G474xx",
        "-DUSE_HAL_DRIVER",
        "-DPLL_SINGLE_PRECISION=1",
    ]
    sources = sorted((PROJECT / "src").glob("*.c"))
    sources.append(ROOT / "lib" / "adaptive_pll" / "src" / "adaptive_pll.c")
    with tempfile.TemporaryDirectory(prefix="adaptive-pll-arm-compile-") as temp:
        temporary = Path(temp)
        generated = temporary / "generated"
        generated.mkdir()
        (generated / "diag_build_id.h").write_text(
            "#define DIAG_FIRMWARE_BUILD_ID \"D2AAAAAAAAAAAAAA\"\n",
            encoding="ascii",
        )
        include_flags.insert(0, f"-I{generated}")
        objects: list[Path] = []
        for source in sources:
            obj = temporary / f"{source.stem}.o"
            command = [
                str(compiler), *compile_flags, *include_flags,
                "-c", str(source), "-o", str(obj),
            ]
            run(command, child_env)
            objects.append(obj)
        print("ARM compiler:")
        run([str(compiler), "--version"], child_env)
        print("Object section sizes:")
        run([str(size_tool), "-A", *(str(obj) for obj in objects)], child_env)
        print("Undefined external symbols (compile-time dependency inventory):")
        run([str(nm_tool), "-u", *(str(obj) for obj in objects)], child_env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
