from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

MANIFEST_VERSION = 1
FIRMWARE_ID_PREFIX = "D1"
FIRMWARE_ID_LENGTH = 16


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def firmware_build_id(identity_bytes: bytes) -> str:
    digest = hashlib.sha256(identity_bytes).digest()
    encoded = base64.b32encode(digest[:9]).decode("ascii").rstrip("=")[:14]
    identifier = FIRMWARE_ID_PREFIX + encoded
    if len(identifier) != FIRMWARE_ID_LENGTH:
        raise ValueError("generated firmware identifier has an invalid length")
    return identifier


def valid_firmware_id(identifier: object) -> bool:
    if not isinstance(identifier, str) or len(identifier) != FIRMWARE_ID_LENGTH:
        return False
    return all(" " <= character <= "~" for character in identifier)


def inspect_build_manifest(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {
            "path": None,
            "sha256": None,
            "firmware_build_id": None,
            "valid": False,
            "issues": ["missing_build_manifest"],
        }

    resolved_path = path.resolve()
    try:
        raw = resolved_path.read_bytes()
    except OSError:
        return {
            "path": str(resolved_path),
            "sha256": None,
            "firmware_build_id": None,
            "valid": False,
            "issues": ["build_manifest_unreadable"],
        }

    manifest_sha256 = sha256_bytes(raw)
    try:
        manifest = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {
            "path": str(resolved_path),
            "sha256": manifest_sha256,
            "firmware_build_id": None,
            "valid": False,
            "issues": ["build_manifest_invalid_json"],
        }

    issues: list[str] = []
    if not isinstance(manifest, dict):
        return {
            "path": str(resolved_path),
            "sha256": manifest_sha256,
            "firmware_build_id": None,
            "valid": False,
            "issues": ["build_manifest_invalid_shape"],
        }

    if manifest.get("manifest_version") != MANIFEST_VERSION:
        issues.append("unsupported_build_manifest_version")

    identifier = manifest.get("firmware_build_id")
    if not valid_firmware_id(identifier):
        issues.append("missing_or_invalid_manifest_firmware_id")

    identity_inputs = manifest.get("build_identity_inputs")
    if not isinstance(identity_inputs, dict):
        issues.append("missing_or_invalid_manifest_build_identity_inputs")
    else:
        try:
            identity_bytes = json.dumps(
                identity_inputs, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError):
            issues.append("unserializable_manifest_build_identity_inputs")
        else:
            recorded_fingerprint = manifest.get("identity_fingerprint_sha256")
            if recorded_fingerprint != sha256_bytes(identity_bytes):
                issues.append("manifest_identity_fingerprint_mismatch")
            if valid_firmware_id(identifier):
                if (
                    identity_inputs.get("identity_format") != FIRMWARE_ID_PREFIX
                    or not identifier.startswith(FIRMWARE_ID_PREFIX)
                    or firmware_build_id(identity_bytes) != identifier
                ):
                    issues.append("manifest_firmware_id_identity_mismatch")

    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        issues.append("missing_manifest_artifacts")
        artifacts = {}

    for artifact_name in ("elf", "bin"):
        artifact = artifacts.get(artifact_name)
        if not isinstance(artifact, dict):
            issues.append(f"missing_manifest_{artifact_name}")
            continue

        filename = artifact.get("file")
        expected_hash = artifact.get("sha256")
        if (
            not isinstance(filename, str)
            or not filename
            or Path(filename).name != filename
            or "/" in filename
            or "\\" in filename
        ):
            issues.append(f"invalid_manifest_{artifact_name}_path")
            continue
        if (
            not isinstance(expected_hash, str)
            or len(expected_hash) != 64
            or any(character not in "0123456789abcdef" for character in expected_hash)
        ):
            issues.append(f"invalid_manifest_{artifact_name}_sha256")
            continue

        artifact_path = resolved_path.parent / filename
        try:
            actual_hash = sha256_file(artifact_path)
        except OSError:
            issues.append(f"missing_manifest_{artifact_name}_artifact")
            continue
        if actual_hash != expected_hash:
            issues.append(f"manifest_{artifact_name}_sha256_mismatch")

    return {
        "path": str(resolved_path),
        "sha256": manifest_sha256,
        "firmware_build_id": identifier if isinstance(identifier, str) else None,
        "valid": not issues,
        "issues": issues,
    }


def validate_capture_provenance(
    expected_firmware_id: str | None,
    observed_firmware_ids: list[str],
    manifest_info: dict[str, Any],
    capture_metadata: dict[str, Any] | None,
    raw_capture_sha256: str,
    expected_id_source: str,
) -> dict[str, Any]:
    issues: list[str] = []
    if not valid_firmware_id(expected_firmware_id):
        issues.append("missing_or_invalid_expected_firmware_id")

    sidecar_expected_id = (
        capture_metadata.get("expected_firmware_id")
        if capture_metadata is not None else None
    )
    if (
        expected_id_source == "command_line"
        and sidecar_expected_id
        and sidecar_expected_id != expected_firmware_id
    ):
        issues.append("expected_firmware_id_conflicts_with_capture_metadata")

    if not observed_firmware_ids:
        issues.append("missing_session_metadata")
    if any(not valid_firmware_id(identifier) for identifier in observed_firmware_ids):
        issues.append("missing_or_invalid_observed_firmware_id")
    if (
        valid_firmware_id(expected_firmware_id)
        and any(identifier != expected_firmware_id
                for identifier in observed_firmware_ids)
    ):
        issues.append("session_firmware_id_mismatch")

    manifest_id = manifest_info.get("firmware_build_id")
    if not manifest_info.get("valid"):
        issues.extend(manifest_info.get("issues", ["invalid_build_manifest"]))
    if not valid_firmware_id(manifest_id):
        issues.append("missing_or_invalid_manifest_firmware_id")
    elif valid_firmware_id(expected_firmware_id) and manifest_id != expected_firmware_id:
        issues.append("manifest_firmware_id_mismatch")
    if observed_firmware_ids and valid_firmware_id(manifest_id):
        if any(identifier != manifest_id for identifier in observed_firmware_ids):
            issues.append("session_manifest_firmware_id_mismatch")

    if capture_metadata is not None:
        if capture_metadata.get("build_manifest_valid_at_capture") is False:
            issues.append("build_manifest_invalid_at_capture")

        recorded_raw_hash = capture_metadata.get("raw_capture_sha256")
        if not isinstance(recorded_raw_hash, str):
            issues.append("missing_capture_raw_sha256")
        elif recorded_raw_hash != raw_capture_sha256:
            issues.append("raw_capture_sha256_mismatch")

        recorded_manifest_hash = capture_metadata.get("build_manifest_sha256")
        current_manifest_hash = manifest_info.get("sha256")
        if recorded_manifest_hash and recorded_manifest_hash != current_manifest_hash:
            issues.append("build_manifest_sha256_changed_since_capture")
        recorded_manifest_id = capture_metadata.get("build_manifest_firmware_id")
        if (
            recorded_manifest_id
            and recorded_manifest_id != manifest_id
        ):
            issues.append("build_manifest_firmware_id_changed_since_capture")

    unique_issues = list(dict.fromkeys(issues))
    verified = not unique_issues
    unique_observed_ids = list(dict.fromkeys(observed_firmware_ids))
    return {
        "status": "verified" if verified else "unverified",
        "verified": verified,
        "expected_firmware_id": expected_firmware_id,
        "expected_firmware_id_source": expected_id_source,
        "observed_session_firmware_id": (
            unique_observed_ids[0] if len(unique_observed_ids) == 1 else None
        ),
        "observed_session_firmware_ids": unique_observed_ids,
        "build_manifest": manifest_info,
        "raw_capture_sha256": raw_capture_sha256,
        "issues": unique_issues,
        "attestation_note": (
            "The session identifier is self-reported by firmware and is not "
            "cryptographic attestation of the running image."
        ),
    }
