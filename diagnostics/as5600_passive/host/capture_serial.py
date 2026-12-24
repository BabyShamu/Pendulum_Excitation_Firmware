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
from typing import Any, BinaryIO, Callable, Protocol

from decode_capture import (
    FLAG_ATTEMPTED, FLAG_MEASUREMENT_VALID, FLAG_ZERO_VALID, FRAME_SAMPLE,
    FRAME_SESSION, SAMPLE, SESSION, SYNC, iter_frames,
)
from provenance import inspect_build_manifest, sha256_file, valid_firmware_id

BAUD_RATE = 115200
PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SerialConnection(Protocol):
    @property
    def in_waiting(self) -> int: ...

    def read(self, size: int) -> bytes: ...

    def write(self, data: bytes) -> int: ...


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


def _capture_stream(
    connection: SerialConnection,
    output: BinaryIO,
    seconds: float,
    expected_id: str | None,
    manifest_info: dict[str, Any],
    zero_on_connect: bool,
    session_timeout: float,
    zero_timeout: float,
    completion_timeout: float,
    clock: Callable[[], int] = time.monotonic_ns,
) -> dict[str, Any]:
    """Capture bytes first, then inspect complete frames for state transitions."""
    opened = clock()
    state = "session"
    deadline = opened + int(session_timeout * 1e9)
    completion_deadline = None
    pending = b""
    pending_offset = 0
    zero_response_min_offset = None
    chunks: list[dict[str, int]] = []
    events: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "serial_opened_monotonic_ns": opened,
        "session_acquisition": "pending",
        "zero_confirmation": "pending" if zero_on_connect else "not_requested",
        "measurement_status": "not_started",
        "measurement_start_monotonic_ns": None,
        "measurement_end_monotonic_ns": None,
        "measurement_start_offset": None,
        "measurement_end_offset": None,
        "zero_command_sent": False,
        "zero_command_monotonic_ns": None,
        "zero_confirmation_monotonic_ns": None,
        "session_acquired_monotonic_ns": None,
        "observed_session_firmware_ids": [],
        "session_events": events,
        "receive_chunks": chunks,
        "bytes_written": 0,
        "boundary_completion": "not_started",
        "failure_reason": None,
    }

    def fail(reason: str) -> None:
        result["failure_reason"] = reason
        if state == "session":
            result["session_acquisition"] = reason
        elif state == "zero":
            result["zero_confirmation"] = reason
        if result["measurement_status"] == "in_progress":
            result["measurement_status"] = "interrupted"
        print(f"Capture unverified: {reason}", flush=True)

    def start_measurement(now: int, offset: int) -> None:
        nonlocal state, deadline
        state = "measurement"
        result["measurement_status"] = "in_progress"
        result["measurement_start_monotonic_ns"] = now
        result["measurement_start_offset"] = offset
        deadline = now + int(seconds * 1e9) if seconds else None
        print("Measurement started.", flush=True)

    print("Waiting for session frame. If none arrives, manually press the STM32 reset button.", flush=True)
    try:
        while True:
            now = clock()
            if state in ("session", "zero", "arming") and deadline is not None and now >= deadline:
                reason = {"session": "session_timeout", "zero": "zero_timeout",
                          "arming": "measurement_start_timeout"}[state]
                fail(reason)
                break
            if state == "measurement" and deadline is not None and now >= deadline:
                state = "completion"
                completion_deadline = now + int(completion_timeout * 1e9)
                if not pending:
                    result["boundary_completion"] = "frame_boundary"
                    break
            if state == "completion" and completion_deadline is not None and now >= completion_deadline:
                result["boundary_completion"] = "partial_frame_timeout"
                break

            waiting = connection.in_waiting
            chunk = connection.read(waiting if waiting > 0 else 1)
            now = clock()
            if not chunk:
                continue
            offset = result["bytes_written"]
            output.write(chunk)
            result["bytes_written"] += len(chunk)
            chunks.append({"offset": offset, "length": len(chunk),
                           "host_rx_monotonic_ns": now})
            if state in ("session", "zero", "arming") and deadline is not None and now >= deadline:
                reason = {"session": "session_timeout", "zero": "zero_timeout",
                          "arming": "measurement_start_timeout"}[state]
                fail(reason)
                break
            pending += chunk
            frames, issues = iter_frames(pending)
            for frame in frames:
                frame_offset = pending_offset + frame.offset
                if frame.frame_type == FRAME_SESSION and len(frame.payload) == SESSION.size:
                    observed = SESSION.unpack(frame.payload)[-1].decode(
                        "ascii", errors="replace"
                    ).rstrip("\x00")
                    result["observed_session_firmware_ids"].append(observed)
                    events.append({"frame_offset": frame_offset,
                                   "host_rx_monotonic_ns": now,
                                   "firmware_id": observed,
                                   "state": state})
                    if state != "session":
                        if result["measurement_status"] == "in_progress":
                            result["measurement_end_offset"] = frame_offset
                            result["measurement_end_monotonic_ns"] = now
                        fail("unexpected_session_restart")
                        break
                    if (not valid_firmware_id(expected_id)
                            or not manifest_info.get("valid")
                            or manifest_info.get("firmware_build_id") != expected_id
                            or observed != expected_id):
                        fail("session_identity_or_manifest_mismatch")
                        break
                    result["session_acquisition"] = "matched"
                    result["session_acquired_monotonic_ns"] = now
                    print(f"Session acquired: firmware ID {observed} matches manifest.", flush=True)
                    if zero_on_connect:
                        state = "zero"
                        written = connection.write(b"ZERO")
                        if written != 4:
                            fail("zero_command_short_write")
                            break
                        result["zero_command_sent"] = True
                        result["zero_command_monotonic_ns"] = clock()
                        zero_response_min_offset = offset + len(chunk)
                        deadline = result["zero_command_monotonic_ns"] + int(zero_timeout * 1e9)
                        print("ZERO sent; waiting for zero_captured confirmation.", flush=True)
                    else:
                        state = "arming"
                        deadline = now + int(zero_timeout * 1e9)
                elif (state == "zero" and frame.frame_type == FRAME_SAMPLE
                      and len(frame.payload) == SAMPLE.size
                      and zero_response_min_offset is not None
                      and frame_offset >= zero_response_min_offset):
                    fields = SAMPLE.unpack(frame.payload)
                    raw, zero, flags, classification, angle = fields[6:]
                    required = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID
                    if (classification == 6 and flags & required == required
                            and raw == zero and raw < 4096 and angle == 0):
                        result["zero_confirmation"] = "confirmed"
                        result["zero_confirmation_monotonic_ns"] = now
                        print("Zero calibration confirmed (zero_captured).", flush=True)
                        state = "arming"
                        deadline = now + int(zero_timeout * 1e9)
            if result["failure_reason"]:
                break

            incomplete = next((issue for issue in issues
                               if issue["kind"] in ("truncated_header", "truncated_frame")), None)
            if incomplete is not None:
                consumed = incomplete["offset"]
            elif pending.endswith(SYNC[:1]):
                consumed = len(pending) - 1
            else:
                consumed = len(pending)
            pending = pending[consumed:]
            pending_offset += consumed
            if state == "arming" and not pending:
                start_measurement(clock(), result["bytes_written"])
            if state == "completion" and not pending:
                result["boundary_completion"] = "frame_boundary"
                break
    except KeyboardInterrupt:
        fail("operator_interrupted")
    except OSError as exc:
        fail(f"serial_error: {exc}")

    finished = clock()
    if result["measurement_status"] == "in_progress":
        result["measurement_end_monotonic_ns"] = finished
        result["measurement_end_offset"] = (
            pending_offset if result["boundary_completion"] == "partial_frame_timeout"
            else result["bytes_written"]
        )
        result["measurement_status"] = "complete"
    elif result["measurement_status"] == "interrupted":
        if result["measurement_end_monotonic_ns"] is None:
            result["measurement_end_monotonic_ns"] = finished
        if result["measurement_end_offset"] is None:
            result["measurement_end_offset"] = result["bytes_written"]
    start = result["measurement_start_monotonic_ns"]
    end = result["measurement_end_monotonic_ns"]
    result["actual_measurement_duration_s"] = (end - start) / 1e9 if start is not None and end is not None else None
    result["capture_completed_monotonic_ns"] = finished
    output.flush()
    return result


def capture(
    port: str, output_path: Path, seconds: float, zero_on_connect: bool,
    expected_firmware_id: str | None = None, build_manifest_path: Path | None = None,
    session_timeout: float = 30.0, zero_timeout: float = 5.0,
    completion_timeout: float = 0.1,
) -> int:
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError(
            "pyserial is required for live capture; do not install it without approval"
        ) from exc

    manifest_info = inspect_build_manifest(build_manifest_path)
    if expected_firmware_id is None and valid_firmware_id(manifest_info.get("firmware_build_id")):
        expected_firmware_id = manifest_info["firmware_build_id"]
        expected_id_source = "build_manifest"
    else:
        expected_id_source = "command_line" if expected_firmware_id is not None else "missing"

    started_utc = datetime.now(timezone.utc).isoformat()
    started_ns = time.monotonic_ns()
    # Construct closed and request inactive control lines before opening; drivers
    # may still pulse them, so physical isolation remains mandatory.
    connection = serial.Serial(port=None, baudrate=BAUD_RATE, timeout=0.02, write_timeout=1.0)
    connection.dtr = False
    connection.rts = False
    connection.port = port
    result = None
    with output_path.open("xb") as output:
        try:
            connection.open()
            with connection:
                result = _capture_stream(connection, output, seconds, expected_firmware_id,
                                         manifest_info, zero_on_connect, session_timeout,
                                         zero_timeout, completion_timeout)
        except OSError as exc:
            if result is None:
                result = {"session_acquisition": "serial_open_error",
                          "zero_confirmation": "not_started", "measurement_status": "not_started",
                          "failure_reason": f"serial_open_error: {exc}",
                          "bytes_written": 0, "receive_chunks": [], "session_events": [],
                          "observed_session_firmware_ids": [],
                          "capture_completed_monotonic_ns": time.monotonic_ns()}
            else:
                result["failure_reason"] = f"serial_close_error: {exc}"
                result["measurement_status"] = "interrupted"
            print(f"Capture unverified: {result['failure_reason']}", flush=True)
    result["capture_completed_monotonic_ns"] = time.monotonic_ns()

    metadata = {
        "capture_metadata_version": 3,
        "port": port, "baud_rate": BAUD_RATE, "duration_limit_s": seconds,
        "requested_measurement_duration_s": seconds,
        "session_timeout_s": session_timeout, "zero_timeout_s": zero_timeout,
        "completion_timeout_s": completion_timeout,
        "started_at_utc": started_utc, "started_monotonic_ns": started_ns,
        "raw_capture": output_path.name, "raw_capture_sha256": sha256_file(output_path),
        "diagnostic_source_tree_sha256": _source_tree_sha256(),
        "expected_firmware_id": expected_firmware_id,
        "expected_firmware_id_source": expected_id_source,
        "build_manifest_path": manifest_info["path"],
        "build_manifest_sha256": manifest_info.get("sha256"),
        "build_manifest_firmware_id": manifest_info.get("firmware_build_id"),
        "build_manifest_valid_at_capture": manifest_info.get("valid", False),
        "build_manifest_issues_at_capture": manifest_info.get("issues", []),
        "provenance_status": "pending_decode" if not result["failure_reason"] else "unverified",
        "provenance_verified": False, "pyserial_version": serial.__version__,
        **result,
    }
    sidecar = output_path.with_suffix(output_path.suffix + ".capture.json")
    with sidecar.open("x", encoding="utf-8") as stream:
        json.dump(metadata, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(f"bytes_written={result['bytes_written']} raw_capture={output_path} "
          f"raw_capture_sha256={metadata['raw_capture_sha256']} "
          f"capture_status={result['measurement_status']}", flush=True)
    return 0 if result["measurement_status"] == "complete" and not result["failure_reason"] else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="Serial port, for example COM6")
    parser.add_argument("output", type=Path, help="New .bin file; existing files are refused")
    parser.add_argument("--seconds", type=float, default=0.0,
                        help="Measurement duration; zero captures until interrupted")
    parser.add_argument("--zero-on-connect", action="store_true",
                        help="Request and confirm sensor-only ZERO before measurement")
    parser.add_argument("--session-timeout", type=float, default=30.0, help="Session acquisition timeout in seconds")
    parser.add_argument("--zero-timeout", type=float, default=5.0, help="Zero confirmation timeout in seconds")
    parser.add_argument("--completion-timeout", type=float, default=0.1, help="Maximum frame completion wait in seconds")
    parser.add_argument("--expected-firmware-id", help="Expected 16-character session ID; defaults to manifest ID")
    parser.add_argument("--build-manifest", type=Path, help="Post-link firmware build manifest")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 0:
        parser.error("--seconds must be finite and nonnegative")
    for name in ("session_timeout", "zero_timeout", "completion_timeout"):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            parser.error(f"--{name.replace('_', '-')} must be finite and positive")
    if args.expected_firmware_id is not None and not valid_firmware_id(args.expected_firmware_id):
        parser.error("expected firmware ID must be exactly 16 printable ASCII characters")
    sidecar_path = args.output.with_suffix(args.output.suffix + ".capture.json")
    if args.output.exists() or sidecar_path.exists():
        parser.error("output or sidecar already exists; choose a new path to preserve prior captures")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    return capture(args.port, args.output, args.seconds, args.zero_on_connect,
                   args.expected_firmware_id, args.build_manifest, args.session_timeout,
                   args.zero_timeout, args.completion_timeout)


if __name__ == "__main__":
    raise SystemExit(main())
