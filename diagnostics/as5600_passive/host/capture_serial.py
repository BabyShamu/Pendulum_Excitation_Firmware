#!/usr/bin/env python3
"""Write the diagnostic UART byte stream unchanged to a binary capture."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from provenance import inspect_build_manifest, sha256_file, valid_firmware_id

BAUD_RATE = 115200
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _source_tree_sha256() -> str:
    source_paths = [
        PROJECT_ROOT / "platformio.ini",
        *sorted((PROJECT_ROOT / "include").glob("*.h")),
        *sorted((PROJECT_ROOT / "src").glob("*.c")),
    ]
    digest = hashlib.sha256()
    for path in source_paths:
        digest.update(path.relative_to(PROJECT_ROOT).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _copy_serial_stream(
    connection: object,
    output: BinaryIO,
    seconds: float,
    zero_on_first_data: bool,
) -> tuple[int, int, int, list[dict[str, int]], bool]:
    start_ns = time.monotonic_ns()
    deadline_ns = start_ns + int(seconds * 1_000_000_000) if seconds > 0 else None
    total_bytes = 0
    first_byte_ns = 0
    last_byte_ns = 0
    chunks: list[dict[str, int]] = []
    zero_command_sent = False

    try:
        while deadline_ns is None or time.monotonic_ns() < deadline_ns:
            waiting = connection.in_waiting
            chunk = connection.read(waiting if waiting > 0 else 1)
            if not chunk:
                continue
            received_ns = time.monotonic_ns()
            if first_byte_ns == 0:
                first_byte_ns = received_ns
            last_byte_ns = received_ns
            output.write(chunk)
            chunks.append({
                "offset": total_bytes,
                "length": len(chunk),
                "host_rx_monotonic_ns": received_ns,
            })
            total_bytes += len(chunk)
            if zero_on_first_data and not zero_command_sent:
                written = connection.write(b"ZERO")
                if written != len(b"ZERO"):
                    raise OSError("short write while sending the diagnostic ZERO command")
                zero_command_sent = True
    except KeyboardInterrupt:
        pass

    output.flush()
    return total_bytes, first_byte_ns, last_byte_ns, chunks, zero_command_sent


def capture(
    port: str,
    output_path: Path,
    seconds: float,
    zero_on_connect: bool,
    expected_firmware_id: str | None = None,
    build_manifest_path: Path | None = None,
) -> int:
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError(
            "pyserial is required for live capture; do not install it without approval"
        ) from exc

    manifest_info = inspect_build_manifest(build_manifest_path)
    if expected_firmware_id is None and valid_firmware_id(
        manifest_info.get("firmware_build_id")
    ):
        expected_firmware_id = manifest_info["firmware_build_id"]
        expected_id_source = "build_manifest"
    elif expected_firmware_id is not None:
        expected_id_source = "command_line"
    else:
        expected_id_source = "missing"

    started_utc = datetime.now(timezone.utc).isoformat()
    started_monotonic_ns = time.monotonic_ns()
    zero_command_sent = False
    byte_count = 0
    first_byte_ns = 0
    last_byte_ns = 0
    receive_chunks: list[dict[str, int]] = []

    with serial.Serial(port, BAUD_RATE, timeout=0.1, write_timeout=1.0) as connection:
        with output_path.open("wb") as output:
            (byte_count, first_byte_ns, last_byte_ns, receive_chunks,
             zero_command_sent) = _copy_serial_stream(
                connection, output, seconds, zero_on_connect
            )

    finished_monotonic_ns = time.monotonic_ns()
    associated_manifest_path = (
        manifest_info["path"] if build_manifest_path is not None else None
    )
    metadata = {
        "capture_metadata_version": 2,
        "port": port,
        "baud_rate": BAUD_RATE,
        "duration_limit_s": seconds,
        "started_at_utc": started_utc,
        "started_monotonic_ns": started_monotonic_ns,
        "finished_monotonic_ns": finished_monotonic_ns,
        "first_byte_monotonic_ns": first_byte_ns or None,
        "last_byte_monotonic_ns": last_byte_ns or None,
        "bytes_written": byte_count,
        "zero_command_sent": zero_command_sent,
        "raw_capture": output_path.name,
        "raw_capture_sha256": sha256_file(output_path),
        "receive_chunks": receive_chunks,
        "diagnostic_source_tree_sha256": _source_tree_sha256(),
        "expected_firmware_id": expected_firmware_id,
        "expected_firmware_id_source": expected_id_source,
        "observed_session_firmware_id": None,
        "observed_session_firmware_ids": [],
        "build_manifest_path": associated_manifest_path,
        "build_manifest_sha256": manifest_info.get("sha256"),
        "build_manifest_firmware_id": manifest_info.get("firmware_build_id"),
        "build_manifest_valid_at_capture": manifest_info.get("valid", False),
        "build_manifest_issues_at_capture": manifest_info.get("issues", []),
        "provenance_status": "pending_decode",
        "provenance_verified": False,
        "pyserial_version": serial.__version__,
    }
    output_path.with_suffix(output_path.suffix + ".capture.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"bytes_written={byte_count} raw_capture={output_path} "
        f"raw_capture_sha256={metadata['raw_capture_sha256']} "
        f"expected_firmware_id={expected_firmware_id or 'missing'} "
        "provenance_status=pending_decode"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="Serial port, for example COM5")
    parser.add_argument("output", type=Path, help="New .bin file; existing files are refused")
    parser.add_argument(
        "--seconds",
        type=float,
        default=0.0,
        help="Capture duration; zero captures until Ctrl+C",
    )
    parser.add_argument(
        "--zero-on-connect",
        action="store_true",
        help="Send the sensor-only ZERO reference-capture command",
    )
    parser.add_argument(
        "--expected-firmware-id",
        help="Expected 16-character session ID; defaults to the build manifest ID",
    )
    parser.add_argument(
        "--build-manifest",
        type=Path,
        help="Post-link firmware build manifest associated with this capture",
    )
    args = parser.parse_args()

    if args.seconds < 0:
        parser.error("--seconds must be nonnegative")
    if not math.isfinite(args.seconds):
        parser.error("--seconds must be finite")
    if (
        args.expected_firmware_id is not None
        and not valid_firmware_id(args.expected_firmware_id)
    ):
        parser.error("expected firmware ID must be exactly 16 printable ASCII characters")
    sidecar_path = args.output.with_suffix(args.output.suffix + ".capture.json")
    if args.output.exists() or sidecar_path.exists():
        parser.error("output or sidecar already exists; choose a new path to preserve prior captures")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    return capture(
        args.port,
        args.output,
        args.seconds,
        args.zero_on_connect,
        args.expected_firmware_id,
        args.build_manifest,
    )


if __name__ == "__main__":
    raise SystemExit(main())
