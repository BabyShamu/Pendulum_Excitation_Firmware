#!/usr/bin/env python3
"""Session-aware, raw-preserving serial capture for diagnostic protocol v2."""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from decode_capture import (
    FLAG_ATTEMPTED,
    FLAG_MEASUREMENT_VALID,
    FLAG_ZERO_VALID,
    FRAME_SAMPLE,
    FRAME_SESSION,
    Frame,
    FrameStreamDecoder,
    assess_capture,
    decode_capture,
    decode_sample,
    decode_session,
)
from provenance import inspect_build_manifest, sha256_file, valid_firmware_id

BAUD_RATE = 115200


class SerialConnection(Protocol):
    @property
    def in_waiting(self) -> int: ...

    def read(self, size: int) -> bytes: ...

    def write(self, data: bytes) -> int: ...


@dataclass
class CaptureCoordinator:
    expected_firmware_id: str
    manifest_info: dict[str, Any]
    measurement_seconds: float
    zero_on_connect: bool
    zero_timeout_seconds: float
    state: str = "session"
    observed_firmware_ids: list[str] = field(default_factory=list)
    session_info: dict[str, Any] | None = None
    measurement_start_ns: int | None = None
    measurement_start_offset: int | None = None
    zero_command_ns: int | None = None
    zero_command_offset: int | None = None
    zero_confirmation_ns: int | None = None
    zero_confirmation_offset: int | None = None
    failure: str | None = None
    transitions: list[dict[str, Any]] = field(default_factory=list)

    def _fail(self, reason: str, now_ns: int, frame_offset: int | None) -> None:
        self.failure = reason
        self.state = "failed"
        self.transitions.append({
            "state": self.state,
            "reason": reason,
            "host_monotonic_ns": now_ns,
            "frame_offset": frame_offset,
        })

    def _start_measurement(self, now_ns: int, byte_offset: int) -> None:
        self.state = "measurement"
        self.measurement_start_ns = now_ns
        self.measurement_start_offset = byte_offset
        self.transitions.append({
            "state": self.state,
            "host_monotonic_ns": now_ns,
            "raw_offset": byte_offset,
        })

    def process_frame(self, frame: Frame, now_ns: int) -> str | None:
        frame_end = frame.offset + len(frame.raw)
        if frame.frame_type == FRAME_SESSION:
            try:
                session = decode_session(frame.payload)
            except ValueError:
                self._fail("invalid_session_metadata", now_ns, frame.offset)
                return None
            observed = session["firmware_id"]
            self.observed_firmware_ids.append(observed)
            if self.state != "session":
                self._fail("unexpected_session_restart", now_ns, frame.offset)
                return None
            if not valid_firmware_id(self.expected_firmware_id):
                self._fail("missing_or_invalid_expected_firmware_id", now_ns,
                           frame.offset)
                return None
            if observed != self.expected_firmware_id:
                self._fail("firmware_id_mismatch", now_ns, frame.offset)
                return None
            if not self.manifest_info.get("valid"):
                self._fail("invalid_or_missing_build_manifest", now_ns,
                           frame.offset)
                return None
            if self.manifest_info.get("firmware_build_id") != observed:
                self._fail("manifest_firmware_id_mismatch", now_ns, frame.offset)
                return None
            self.session_info = session
            self.transitions.append({
                "state": "session_acquired",
                "host_monotonic_ns": now_ns,
                "frame_offset": frame.offset,
                "firmware_id": observed,
            })
            if self.zero_on_connect:
                self.state = "zero"
                return "send_zero"
            self._start_measurement(now_ns, frame_end)
            return None

        if self.state == "zero" and frame.frame_type == FRAME_SAMPLE:
            if self.zero_command_offset is None or frame.offset < self.zero_command_offset:
                return None
            try:
                sample = decode_sample(frame.payload)
            except ValueError:
                return None
            required_flags = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID
            if (
                sample["sensor_status"] == 6
                and sample["flags_status"] & required_flags == required_flags
                and sample["raw_count"] < 4096
                and sample["theta_rad"] == 0.0
            ):
                self.zero_confirmation_ns = now_ns
                self.zero_confirmation_offset = frame_end
                self.transitions.append({
                    "state": "zero_confirmed",
                    "host_monotonic_ns": now_ns,
                    "frame_offset": frame.offset,
                    "raw_count": sample["raw_count"],
                })
                self._start_measurement(now_ns, frame_end)
        return None

    def mark_zero_sent(self, now_ns: int, byte_offset: int) -> None:
        if self.state != "zero":
            self._fail("zero_sent_without_matching_session", now_ns, None)
            return
        self.zero_command_ns = now_ns
        self.zero_command_offset = byte_offset
        self.transitions.append({
            "state": "zero_command_sent",
            "host_monotonic_ns": now_ns,
            "raw_offset": byte_offset,
        })

    def check_timeout(self, now_ns: int, opened_ns: int,
                      session_timeout_ns: int) -> None:
        if self.state == "session" and now_ns - opened_ns >= session_timeout_ns:
            self._fail("session_timeout_manual_reset_required", now_ns, None)
        elif (
            self.state == "zero"
            and self.zero_command_ns is not None
            and now_ns - self.zero_command_ns >= int(self.zero_timeout_seconds * 1e9)
        ):
            self._fail("zero_confirmation_timeout", now_ns, None)


def capture(
    connection: SerialConnection,
    output_path: Path,
    expected_firmware_id: str,
    manifest_path: Path,
    seconds: float,
    zero_on_connect: bool = True,
    session_timeout: float = 10.0,
    zero_timeout: float = 5.0,
    completion_timeout: float = 0.25,
    clock_ns: Any = time.monotonic_ns,
) -> dict[str, Any]:
    if seconds <= 0 or session_timeout <= 0 or zero_timeout <= 0 or completion_timeout < 0:
        raise ValueError("capture durations must be positive (completion may be zero)")
    manifest = inspect_build_manifest(manifest_path)
    coordinator = CaptureCoordinator(
        expected_firmware_id=expected_firmware_id,
        manifest_info=manifest,
        measurement_seconds=seconds,
        zero_on_connect=zero_on_connect,
        zero_timeout_seconds=zero_timeout,
    )
    decoder = FrameStreamDecoder()
    opened_ns = clock_ns()
    started_utc = datetime.now(timezone.utc).isoformat()
    bytes_written = 0
    measurement_end_ns: int | None = None
    measurement_end_offset: int | None = None
    completion_deadline_ns: int | None = None
    completion_status = "not_started"
    frames_at_completion = 0
    chunk_records: list[dict[str, int]] = []
    measurement_message_shown = False
    print(
        "Waiting for a valid firmware session. If none arrives, manually reset the STM32.",
        flush=True,
    )
    with output_path.open("xb") as stream:
        while True:
            now_ns = clock_ns()
            coordinator.check_timeout(now_ns, opened_ns,
                                      int(session_timeout * 1e9))
            if coordinator.failure:
                break
            if (
                coordinator.state == "measurement"
                and coordinator.measurement_start_ns is not None
                and now_ns - coordinator.measurement_start_ns >= int(seconds * 1e9)
            ):
                coordinator.state = "completion"
                measurement_end_ns = now_ns
                measurement_end_offset = bytes_written
                completion_status = "waiting_for_frame_boundary"
                completion_deadline_ns = now_ns + int(completion_timeout * 1e9)
                frames_at_completion = len(decoder.frames)
            elif (
                completion_deadline_ns is not None
                and now_ns >= completion_deadline_ns
            ):
                boundary_complete = (
                    len(decoder.frames) > frames_at_completion
                    and not decoder.buffered_bytes
                )
                completion_status = (
                    "boundary_complete" if boundary_complete
                    else "bounded_timeout_partial_or_idle"
                )
                coordinator.state = (
                    "complete" if boundary_complete else "incomplete"
                )
                break

            waiting = connection.in_waiting
            chunk = connection.read(min(waiting, 4096) if waiting else 1)
            now_ns = clock_ns()
            if not chunk:
                if (
                    completion_deadline_ns is not None
                    and len(decoder.frames) > frames_at_completion
                    and not decoder.buffered_bytes
                ):
                    completion_status = "boundary_complete"
                    coordinator.state = "complete"
                    break
                continue
            raw_offset = bytes_written
            stream.write(chunk)
            stream.flush()
            bytes_written += len(chunk)
            chunk_records.append({
                "offset": raw_offset,
                "length": len(chunk),
                "host_rx_monotonic_ns": now_ns,
            })
            for frame in decoder.feed(chunk):
                action = coordinator.process_frame(frame, now_ns)
                if action == "send_zero":
                    written = connection.write(b"ZERO")
                    if written != 4:
                        coordinator._fail("zero_command_short_write", now_ns,
                                          frame.offset)
                        break
                    coordinator.mark_zero_sent(clock_ns(), bytes_written)
                    print("Matching session acquired; ZERO sent.", flush=True)
                if (
                    coordinator.state == "measurement"
                    and not measurement_message_shown
                ):
                    print("Measurement started after session/zero confirmation.",
                          flush=True)
                    measurement_message_shown = True
                if coordinator.failure:
                    break
            if coordinator.failure:
                break
            if (
                completion_deadline_ns is not None
                and len(decoder.frames) > frames_at_completion
                and not decoder.buffered_bytes
            ):
                completion_status = "boundary_complete"
                coordinator.state = "complete"
                break
        trailing_bytes = decoder.finish()
        stream.flush()

    completed_ns = clock_ns()
    raw_hash = sha256_file(output_path)
    actual_duration = (
        None if coordinator.measurement_start_ns is None or measurement_end_ns is None
        else (measurement_end_ns - coordinator.measurement_start_ns) / 1e9
    )
    metadata = {
        "capture_version": 1,
        "started_utc": started_utc,
        "port_opened_monotonic_ns": opened_ns,
        "capture_completed_monotonic_ns": completed_ns,
        "expected_firmware_id": expected_firmware_id,
        "observed_session_firmware_ids": coordinator.observed_firmware_ids,
        "session_acquisition": (
            "matched" if coordinator.session_info else
            coordinator.failure or "not_acquired"
        ),
        "zero_requested": zero_on_connect,
        "zero_command_monotonic_ns": coordinator.zero_command_ns,
        "zero_command_raw_offset": coordinator.zero_command_offset,
        "zero_confirmation": (
            "confirmed" if coordinator.zero_confirmation_ns is not None
            else "not_requested" if not zero_on_connect
            else "failed" if coordinator.failure else "not_confirmed"
        ),
        "zero_confirmation_monotonic_ns": coordinator.zero_confirmation_ns,
        "zero_confirmation_raw_offset": coordinator.zero_confirmation_offset,
        "requested_measurement_seconds": seconds,
        "measurement_start_monotonic_ns": coordinator.measurement_start_ns,
        "measurement_start_raw_offset": coordinator.measurement_start_offset,
        "measurement_end_monotonic_ns": measurement_end_ns,
        "measurement_end_raw_offset": measurement_end_offset,
        "actual_measurement_seconds": actual_duration,
        "capture_completion": completion_status,
        "failure": coordinator.failure,
        "verified": False,
        "provenance_verified": False,
        "measurement_completed": (
            measurement_end_ns is not None
            and actual_duration is not None
            and actual_duration >= seconds
            and completion_status == "boundary_complete"
        ),
        "verification_note": (
            "Firmware session IDs are self-reported and do not cryptographically "
            "attest the running image."
        ),
        "build_manifest": manifest,
        "raw_capture_file": output_path.name,
        "raw_capture_bytes": bytes_written,
        "raw_capture_sha256": raw_hash,
        "decoder_issues": decoder.issues,
        "trailing_bytes": trailing_bytes,
        "receive_chunks": chunk_records,
        "state_transitions": coordinator.transitions,
    }
    raw = output_path.read_bytes()
    assessment = assess_capture(decode_capture(raw), raw, metadata,
                                expected_firmware_id, manifest)
    metadata["verified"] = assessment["verified"]
    metadata["provenance_verified"] = assessment["provenance"]["verified"]
    metadata["measurement_integrity"] = assessment["measurement_integrity"]
    metadata["whole_capture_integrity"] = assessment["whole_capture_integrity"]
    metadata_path = output_path.with_suffix(output_path.suffix + ".metadata.json")
    with metadata_path.open("x", encoding="utf-8") as metadata_stream:
        metadata_stream.write(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "capture": str(output_path.resolve()),
        "metadata": str(metadata_path.resolve()),
        "verified": metadata["verified"],
        "failure": coordinator.failure,
        "raw_capture_sha256": raw_hash,
    }, indent=2), flush=True)
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-id", required=True)
    parser.add_argument("--build-manifest", type=Path, required=True)
    parser.add_argument("--session-timeout", type=float, default=10.0)
    parser.add_argument("--zero-timeout", type=float, default=5.0)
    parser.add_argument("--completion-timeout", type=float, default=0.25)
    parser.add_argument("--no-zero", action="store_true")
    args = parser.parse_args()
    try:
        import serial
    except ImportError as exc:
        parser.error(f"pyserial is required to capture from a port: {exc}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with serial.Serial(args.port, BAUD_RATE, timeout=0.05) as connection:
            result = capture(
                connection,
                args.output,
                args.expected_id,
                args.build_manifest,
                args.seconds,
                zero_on_connect=not args.no_zero,
                session_timeout=args.session_timeout,
                zero_timeout=args.zero_timeout,
                completion_timeout=args.completion_timeout,
            )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0 if result["verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
