"""Build-manifest validation for the isolated adaptive-PLL diagnostic."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

FIRMWARE_ID_PREFIX = "D2"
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
    return (
        isinstance(identifier, str)
        and len(identifier) == FIRMWARE_ID_LENGTH
        and identifier.startswith(FIRMWARE_ID_PREFIX)
        and all(" " <= character <= "~" for character in identifier)
    )


def inspect_build_manifest(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"path": None, "sha256": None, "firmware_build_id": None,
                "valid": False, "issues": ["missing_build_manifest"]}
    resolved = path.resolve()
    try:
        raw = resolved.read_bytes()
    except OSError:
        return {"path": str(resolved), "sha256": None,
                "firmware_build_id": None, "valid": False,
                "issues": ["build_manifest_unreadable"]}
    digest = sha256_bytes(raw)
    try:
        manifest = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"path": str(resolved), "sha256": digest,
                "firmware_build_id": None, "valid": False,
                "issues": ["build_manifest_invalid_json"]}
    if not isinstance(manifest, dict):
        return {"path": str(resolved), "sha256": digest,
                "firmware_build_id": None, "valid": False,
                "issues": ["build_manifest_invalid_shape"]}

    issues: list[str] = []
    if manifest.get("manifest_version") != 1:
        issues.append("unsupported_build_manifest_version")
    firmware_id = manifest.get("firmware_build_id")
    if not valid_firmware_id(firmware_id):
        issues.append("missing_or_invalid_manifest_firmware_id")
    if manifest.get("protocol_version") != 2:
        issues.append("manifest_protocol_version_mismatch")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        issues.append("missing_manifest_artifacts")
        artifacts = {}
    for artifact_name in ("elf", "bin"):
        artifact = artifacts.get(artifact_name)
        if not isinstance(artifact, dict):
            issues.append(f"missing_manifest_{artifact_name}")
            continue
        name = artifact.get("file")
        expected_hash = artifact.get("sha256")
        if not isinstance(name, str) or Path(name).name != name:
            issues.append(f"invalid_manifest_{artifact_name}_path")
            continue
        if not isinstance(expected_hash, str) or len(expected_hash) != 64:
            issues.append(f"invalid_manifest_{artifact_name}_sha256")
            continue
        try:
            actual_hash = sha256_file(resolved.parent / name)
        except OSError:
            issues.append(f"missing_manifest_{artifact_name}_artifact")
            continue
        if actual_hash != expected_hash:
            issues.append(f"manifest_{artifact_name}_sha256_mismatch")
    identity = manifest.get("identity_inputs")
    if not isinstance(identity, dict):
        issues.append("missing_manifest_identity_inputs")
    elif valid_firmware_id(firmware_id):
        encoded = json.dumps(identity, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
        if identity.get("identity_format") != FIRMWARE_ID_PREFIX:
            issues.append("manifest_identity_format_mismatch")
        if manifest.get("identity_sha256") != sha256_bytes(encoded):
            issues.append("manifest_identity_sha256_mismatch")
        if firmware_build_id(encoded) != firmware_id:
            issues.append("manifest_firmware_id_identity_mismatch")
    source_hashes = manifest.get("source_hashes")
    required_sources = {
        "diagnostics/adaptive_pll_passive/src/main.c",
        "diagnostics/adaptive_pll_passive/include/diag_protocol.h",
        "lib/adaptive_pll/src/adaptive_pll.c",
        "lib/adaptive_pll/src/adaptive_pll.h",
    }
    if not isinstance(source_hashes, dict):
        issues.append("missing_manifest_source_hashes")
    elif not required_sources.issubset(source_hashes):
        issues.append("manifest_missing_diagnostic_or_pll_source_hash")
    return {
        "path": str(resolved),
        "sha256": digest,
        "firmware_build_id": firmware_id if isinstance(firmware_id, str) else None,
        "manifest_version": manifest.get("manifest_version"),
        "valid": not issues,
        "issues": issues,
    }


def validate_capture_provenance(
    expected_firmware_id: str | None,
    observed_firmware_ids: list[str],
    manifest_info: dict[str, Any],
    metadata: dict[str, Any] | None,
    raw_capture_sha256: str,
) -> dict[str, Any]:
    issues: list[str] = []
    if not valid_firmware_id(expected_firmware_id):
        issues.append("missing_or_invalid_expected_firmware_id")
    if not observed_firmware_ids:
        issues.append("missing_session_metadata")
    elif len(observed_firmware_ids) != 1:
        issues.append("unexpected_session_transition")
    if any(not valid_firmware_id(item) for item in observed_firmware_ids):
        issues.append("missing_or_invalid_observed_firmware_id")
    if valid_firmware_id(expected_firmware_id) and any(
        item != expected_firmware_id for item in observed_firmware_ids
    ):
        issues.append("session_firmware_id_mismatch")
    manifest_id = manifest_info.get("firmware_build_id")
    if not manifest_info.get("valid"):
        issues.extend(manifest_info.get("issues", ["invalid_build_manifest"]))
    if valid_firmware_id(expected_firmware_id) and manifest_id != expected_firmware_id:
        issues.append("manifest_firmware_id_mismatch")
    if observed_firmware_ids and any(item != manifest_id for item in observed_firmware_ids):
        issues.append("session_manifest_firmware_id_mismatch")
    if metadata is None:
        issues.append("missing_capture_metadata")
    else:
        if metadata.get("expected_firmware_id") != expected_firmware_id:
            issues.append("capture_expected_firmware_id_mismatch")
        if metadata.get("raw_capture_sha256") != raw_capture_sha256:
            issues.append("raw_capture_sha256_mismatch")
        recorded_manifest = metadata.get("build_manifest", {})
        if (
            not isinstance(recorded_manifest, dict)
            or recorded_manifest.get("sha256") != manifest_info.get("sha256")
        ):
            issues.append("capture_build_manifest_changed_or_missing")
        if metadata.get("session_acquisition") != "matched":
            issues.append("session_acquisition_not_confirmed")
        if metadata.get("observed_session_firmware_ids") != observed_firmware_ids:
            issues.append("capture_observed_session_mismatch")
        if metadata.get("failure") == "unexpected_session_restart":
            issues.append("unexpected_session_transition")
    unique_issues = list(dict.fromkeys(issues))
    return {
        "status": "verified" if not unique_issues else "unverified",
        "verified": not unique_issues,
        "expected_firmware_id": expected_firmware_id,
        "observed_session_firmware_ids": list(dict.fromkeys(observed_firmware_ids)),
        "build_manifest": manifest_info,
        "raw_capture_sha256": raw_capture_sha256,
        "issues": unique_issues,
        "attestation_note": (
            "Firmware-reported identifiers are self-reported metadata, not "
            "cryptographic attestation of the executing image."
        ),
    }
