"""Generate the embedded build ID and post-link artifact manifest."""

from __future__ import annotations

import configparser
import hashlib
import json
import re
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

env: Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def _file_inputs(project: Path, root: Path) -> dict[str, str]:
    paths = [
        project / "platformio.ini",
        *sorted((project / "include").rglob("*.h")),
        *sorted((project / "src").rglob("*.c")),
        *sorted((project / "host").glob("*.py")),
        *sorted((project / "host").glob("*.c")),
        *sorted((root / "lib" / "adaptive_pll" / "src").glob("*.c")),
        *sorted((root / "lib" / "adaptive_pll" / "src").glob("*.h")),
    ]
    return {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in paths
    }


def _versions(env: Any, root: Path) -> dict[str, str]:
    platform = env.PioPlatform()
    platform_dir = Path(platform.get_dir())
    platform_metadata = json.loads(
        (platform_dir / "platform.json").read_text(encoding="utf-8")
    )
    package_versions: dict[str, str] = {}
    for name in (
        "toolchain-gccarmnoneeabi",
        "framework-stm32cubeg4",
        "tool-ldscripts-ststm32",
    ):
        package_dir = platform.get_package_dir(name)
        if not package_dir:
            raise RuntimeError(f"cached PlatformIO package unavailable: {name}")
        package = json.loads(
            (Path(package_dir) / "package.json").read_text(encoding="utf-8")
        )
        package_versions[name] = str(package.get("version", "unknown"))
    gcc = Path(platform.get_package_dir("toolchain-gccarmnoneeabi"))
    compiler = gcc / "bin" / "arm-none-eabi-gcc.exe"
    linker = gcc / "bin" / "arm-none-eabi-ld.exe"
    compiler_output = subprocess.run(
        [str(compiler), "--version"], check=True, capture_output=True, text=True
    ).stdout.splitlines()[0]
    linker_output = subprocess.run(
        [str(linker), "--version"], check=True, capture_output=True, text=True
    ).stdout.splitlines()[0]
    return {
        "platform": str(platform_metadata.get("version", "unknown")),
        "toolchain_package": package_versions["toolchain-gccarmnoneeabi"],
        "framework_package": package_versions["framework-stm32cubeg4"],
        "linker_scripts_package": package_versions["tool-ldscripts-ststm32"],
        "compiler": compiler_output,
        "linker": linker_output,
        "platformio_core": str(__import__("platformio").__version__),
        "git_commit": _git(root, "rev-parse", "HEAD"),
    }


def _settings(env: Any, project: Path) -> dict[str, Any]:
    config = configparser.ConfigParser(interpolation=None)
    config.read(project / "platformio.ini", encoding="utf-8")
    section = f"env:{env.subst('$PIOENV')}"
    flags = [
        line.strip()
        for line in config.get(section, "build_flags", fallback="").splitlines()
        if line.strip()
    ]
    source_filter = [
        line.strip()
        for line in config.get(section, "build_src_filter", fallback="").splitlines()
        if line.strip()
    ]
    protocol_header = (project / "include" / "diag_protocol.h").read_text(
        encoding="utf-8"
    )
    diagnostic_settings = {}
    for name in ("DIAG_UART_BAUD_RATE", "DIAG_NOMINAL_PERIOD_US",
                 "DIAG_TIMING_TOLERANCE_US"):
        match = re.search(rf"^#define\s+{name}\s+(\d+)U\s*$",
                          protocol_header, re.MULTILINE)
        if match is None:
            raise RuntimeError(f"unable to identify diagnostic setting: {name}")
        diagnostic_settings[name] = int(match.group(1))
    return {
        "environment": env.subst("$PIOENV"),
        "build_type": env.GetBuildType(),
        "project_build_flags": flags,
        "source_filter": source_filter,
        "diagnostic_settings": diagnostic_settings,
    }


def _configure(env: Any) -> None:
    project = Path(env.subst("$PROJECT_DIR")).resolve()
    root = project.parents[1]
    host = project / "host"
    sys.path.insert(0, str(host))
    from provenance import firmware_build_id

    source_hashes = _file_inputs(project, root)
    source_tree_hash = hashlib.sha256(
        json.dumps(source_hashes, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    status = _git(root, "status", "--porcelain=v1", "--untracked-files=all")
    identity_inputs = {
        "identity_format": "D2",
        "build_timestamp_utc": _utc_now(),
        "build_nonce": secrets.token_hex(16),
        "git_commit": _git(root, "rev-parse", "HEAD"),
        "git_branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "git_working_tree_status": status.splitlines(),
        "source_hashes": source_hashes,
        "source_tree_sha256": source_tree_hash,
        "board": env.subst("$BOARD"),
        "mcu": env.BoardConfig().get("build.mcu", ""),
        "protocol_version": 2,
        "versions": _versions(env, root),
        "build_settings": _settings(env, project),
    }
    encoded = json.dumps(identity_inputs, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    firmware_id = firmware_build_id(encoded)
    build_dir = Path(env.subst("$BUILD_DIR")).resolve()
    generated = build_dir / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    (generated / "diag_build_id.h").write_text(
        "#ifndef DIAG_BUILD_ID_H\n"
        "#define DIAG_BUILD_ID_H\n"
        f'#define DIAG_FIRMWARE_BUILD_ID "{firmware_id}"\n'
        "#endif\n",
        encoding="ascii",
    )
    env.Append(CPPPATH=[str(generated)])

    input_manifest = {
        "manifest_version": 1,
        "protocol_version": 2,
        "firmware_build_id": firmware_id,
        "identity_inputs": identity_inputs,
        "identity_sha256": hashlib.sha256(encoded).hexdigest(),
        "source_hashes": source_hashes,
        "source_tree_sha256": source_tree_hash,
        "working_tree_status": status.splitlines(),
    }
    input_path = build_dir / "firmware.build-input.json"
    input_path.write_text(json.dumps(input_manifest, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")

    def write_manifest(target: Any, source: Any, env: Any) -> None:
        if not target or not source:
            raise RuntimeError("PlatformIO post-link action has no target or source")
        final_dir = Path(env.subst("$BUILD_DIR")).resolve()
        program = env.subst("$PROGNAME")
        names = {
            "elf": final_dir / f"{program}.elf",
            "bin": final_dir / f"{program}.bin",
            "map": final_dir / "firmware.map",
        }
        artifacts = {}
        for name, path in names.items():
            if path.is_file():
                artifacts[name] = {"file": path.name, "sha256": _sha256(path)}
            elif name in ("elf", "bin"):
                raise RuntimeError(f"required build artifact not found: {path}")
        manifest = {
            **input_manifest,
            "build_timestamp_utc": identity_inputs["build_timestamp_utc"],
            "manifest_generated_utc": _utc_now(),
            "linked_effective_flags": {
                name: env.subst(f"${name}")
                for name in ("CCFLAGS", "CFLAGS", "CPPFLAGS", "CXXFLAGS",
                             "ASFLAGS", "LINKFLAGS")
            },
            "artifacts": artifacts,
        }
        manifest_path = final_dir / "firmware.build-manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Adaptive PLL build manifest: {manifest_path}")
        print(f"Adaptive PLL firmware ID: {firmware_id}")

    env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", write_manifest)


import_from_scons = globals().get("Import")
if callable(import_from_scons):
    import_from_scons("env")
    env = globals().get("env")
else:
    env = None
if env is not None:
    _configure(env)
