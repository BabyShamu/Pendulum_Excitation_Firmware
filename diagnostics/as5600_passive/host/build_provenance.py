from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
REPOSITORY_ROOT = PROJECT_DIR.parents[1]
sys.path.insert(0, str(SCRIPT_DIR))

from provenance import firmware_build_id, sha256_file  # noqa: E402


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _git_output(*arguments: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(REPOSITORY_ROOT), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def _source_hashes() -> tuple[dict[str, str], str]:
    paths = [
        PROJECT_DIR / "platformio.ini",
        *sorted((PROJECT_DIR / "include").rglob("*.h")),
        *sorted((PROJECT_DIR / "src").rglob("*.c")),
        SCRIPT_DIR / "build_provenance.py",
        SCRIPT_DIR / "provenance.py",
    ]
    hashes: dict[str, str] = {}
    digest = hashlib.sha256()
    for path in paths:
        relative_path = path.relative_to(PROJECT_DIR).as_posix()
        content = path.read_bytes()
        hashes[relative_path] = hashlib.sha256(content).hexdigest()
        digest.update(relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content)
    return hashes, digest.hexdigest()


def _package_version(platform: Any, package_name: str) -> dict[str, str]:
    package_dir = platform.get_package_dir(package_name)
    if not package_dir:
        raise RuntimeError(f"required cached package is unavailable: {package_name}")
    package_path = Path(package_dir)
    metadata = json.loads((package_path / "package.json").read_text(encoding="utf-8"))
    return {"name": metadata["name"], "version": metadata["version"]}


def _compiler_versions(env: Any) -> dict[str, str]:
    process_environment = os.environ.copy()
    scons_environment = env.get("ENV", {})
    if scons_environment.get("PATH"):
        process_environment["PATH"] = scons_environment["PATH"]

    compiler_name = env.subst("$CC").strip('"')
    compiler_path = shutil.which(
        compiler_name, path=process_environment.get("PATH")
    )
    if compiler_path is None:
        candidate = Path(compiler_name)
        if candidate.is_file():
            compiler_path = str(candidate)
    if compiler_path is None:
        raise RuntimeError(f"configured compiler is unavailable: {compiler_name}")

    linker_path = Path(compiler_path).with_name("arm-none-eabi-ld.exe")
    versions = {}
    for name, executable in (("compiler", compiler_path), ("linker", linker_path)):
        result = subprocess.run(
            [str(executable), "--version"],
            check=True,
            capture_output=True,
            text=True,
            env=process_environment,
        )
        versions[name] = result.stdout.splitlines()[0]
    return versions


def _build_settings(env: Any) -> dict[str, Any]:
    config = configparser.ConfigParser(interpolation=None)
    config.read(PROJECT_DIR / "platformio.ini", encoding="utf-8")
    environment_name = env.subst("$PIOENV")
    section = f"env:{environment_name}"
    project_flags = [
        line.strip()
        for line in config.get(section, "build_flags", fallback="").splitlines()
        if line.strip()
    ]
    source_filter = [
        line.strip()
        for line in config.get(section, "build_src_filter", fallback="").splitlines()
        if line.strip()
    ]
    compiler_flags: dict[str, Any] = {}
    for name in ("CCFLAGS", "CFLAGS", "CPPFLAGS", "CXXFLAGS", "ASFLAGS", "LINKFLAGS"):
        value = env.get(name, [])
        compiler_flags[name] = (
            [str(item) for item in value]
            if isinstance(value, (list, tuple))
            else str(value)
        )
    return {
        "environment": environment_name,
        "build_type": env.GetBuildType(),
        "project_build_flags": project_flags,
        "source_filter": source_filter,
        "effective_flags": compiler_flags,
    }


def _protocol_version() -> int:
    header = (PROJECT_DIR / "include" / "diag_protocol.h").read_text(
        encoding="utf-8"
    )
    match = re.search(
        r"^#define\s+DIAG_PROTOCOL_VERSION\s+(\d+)U?\s*$",
        header,
        flags=re.MULTILINE,
    )
    if match is None:
        raise RuntimeError("could not determine diagnostic protocol version")
    return int(match.group(1))


def _build_directory(env: Any) -> Path:
    build_directory = Path(env.subst("$BUILD_DIR"))
    if not build_directory.is_absolute():
        build_directory = PROJECT_DIR / build_directory
    return build_directory.resolve()


def _configure_build(env: Any) -> None:
    platform = env.PioPlatform()
    platform_dir = Path(platform.get_dir())
    platform_metadata = json.loads(
        (platform_dir / "platform.json").read_text(encoding="utf-8")
    )
    package_versions = {
        name: _package_version(platform, name)
        for name in (
            "toolchain-gccarmnoneeabi",
            "framework-stm32cubeg4",
            "tool-ldscripts-ststm32",
            "tool-scons",
        )
    }

    source_hashes, source_tree_sha256 = _source_hashes()
    git_status = _git_output("status", "--porcelain=v1", "--untracked-files=all")
    git_status_lines = git_status.splitlines()
    git_commit = _git_output("rev-parse", "HEAD")
    git_branch = _git_output("rev-parse", "--abbrev-ref", "HEAD")
    build_started_utc = _utc_now()
    build_nonce = secrets.token_hex(16)

    identity_inputs = {
        "identity_format": "D1",
        "build_started_utc": build_started_utc,
        "build_nonce": build_nonce,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "git_working_tree_status": git_status_lines,
        "source_hashes": source_hashes,
        "source_tree_sha256": source_tree_sha256,
        "board": env.subst("$BOARD"),
        "mcu": env.BoardConfig().get("build.mcu", ""),
        "platform": {
            "name": platform_metadata["name"],
            "version": platform_metadata["version"],
        },
        "packages": package_versions,
        "build_settings": _build_settings(env),
        "compiler_versions": _compiler_versions(env),
        "protocol_version": _protocol_version(),
    }
    identity_bytes = json.dumps(
        identity_inputs, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    identifier = firmware_build_id(identity_bytes)

    build_dir = _build_directory(env)
    generated_dir = build_dir / "generated"
    generated_dir.mkdir(parents=True, exist_ok=True)
    header_path = generated_dir / "diag_build_id.h"
    header_contents = (
        "#ifndef DIAG_BUILD_ID_H\n"
        "#define DIAG_BUILD_ID_H\n"
        f'#define DIAG_FIRMWARE_BUILD_ID "{identifier}"\n'
        "#endif\n"
    )
    header_path.write_text(header_contents, encoding="ascii")
    env.Append(CPPPATH=[str(generated_dir)])

    prebuild_info = {
        "firmware_build_id": identifier,
        "identity_format": "D1",
        "identity_fingerprint_sha256": hashlib.sha256(identity_bytes).hexdigest(),
        "build_nonce": build_nonce,
        "build_started_utc": build_started_utc,
        "git": {
            "commit": git_commit,
            "branch": git_branch,
            "working_tree_status": "dirty" if git_status_lines else "clean",
            "status_porcelain": git_status_lines,
            "status_sha256": hashlib.sha256(git_status.encode("utf-8")).hexdigest(),
        },
        "source_hashes": source_hashes,
        "source_tree_sha256": source_tree_sha256,
        "board": {
            "platformio_board": env.subst("$BOARD"),
            "mcu": env.BoardConfig().get("build.mcu", ""),
            "platform": platform_metadata["name"],
            "platform_version": platform_metadata["version"],
            "framework": "stm32cube",
            "framework_version": package_versions["framework-stm32cubeg4"]["version"],
            "linker_scripts_version": package_versions["tool-ldscripts-ststm32"]["version"],
            "protocol_version": _protocol_version(),
        },
        "toolchain": {
            "platformio_core": __import__("platformio").__version__,
            "packages": package_versions,
            "compiler_versions": identity_inputs["compiler_versions"],
        },
        "build_settings": identity_inputs["build_settings"],
    }
    info_path = build_dir / "firmware.build-input.json"
    info_path.write_text(
        json.dumps(prebuild_info, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    def write_manifest(source: Any, target: Any, action_env: Any) -> None:
        final_build_dir = _build_directory(action_env)
        info = json.loads(info_path.read_text(encoding="utf-8"))
        program_name = action_env.subst("$PROGNAME")
        artifact_paths = {
            "elf": final_build_dir / f"{program_name}.elf",
            "bin": final_build_dir / f"{program_name}.bin",
            "map": final_build_dir / "firmware.map",
        }
        artifacts: dict[str, dict[str, str]] = {}
        for name, path in artifact_paths.items():
            if path.is_file():
                artifacts[name] = {
                    "file": path.name,
                    "sha256": sha256_file(path),
                }
            elif name in ("elf", "bin"):
                raise RuntimeError(f"required build artifact is missing: {path}")

        manifest = {
            "manifest_version": 1,
            **info,
            "manifest_generated_utc": _utc_now(),
            "artifacts": artifacts,
        }
        manifest_path = final_build_dir / "firmware.build-manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Build provenance manifest: {manifest_path}")
        print(f"Firmware build identifier: {info['firmware_build_id']}")

    env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", write_manifest)


try:
    Import("env")
except NameError:
    env = None

if env is not None:
    _configure_build(env)
