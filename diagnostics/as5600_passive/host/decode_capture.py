#!/usr/bin/env python3
"""Decode AS5600 passive diagnostic frames without changing the raw capture."""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from provenance import (
    inspect_build_manifest,
    validate_capture_provenance,
    valid_firmware_id,
)

SYNC = b"\xA5\x5A"
VERSION = 1
HEADER = struct.Struct("<2sBBH")
SAMPLE = struct.Struct("<IIIIIIHHBBi")
SESSION = struct.Struct("<IIIIHBB16s")
STATS = struct.Struct("<IIIIIIIII")
FRAME_OVERHEAD = HEADER.size + 2
MAX_PAYLOAD = 64
U32_MASK = 0xFFFFFFFF
U32_HALF = 0x80000000

FRAME_SESSION = 1
FRAME_SAMPLE = 2
FRAME_STATS = 3

FLAG_ATTEMPTED = 0x01
FLAG_ZERO_VALID = 0x02
FLAG_MEASUREMENT_VALID = 0x04
RAW_MISSING = 0xFFFF
ANGLE_MISSING = -(1 << 31)

CLASSIFICATIONS = {
    0: "ok",
    1: "i2c_error",
    2: "i2c_timeout",
    3: "plausibility_rejected",
    4: "zero_invalid",
    5: "missed_slot",
    6: "zero_captured",
    7: "raw_invalid",
}


@dataclass(frozen=True)
class Frame:
    offset: int
    version: int
    frame_type: int
    payload: bytes
    encoded: bytes


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode_frame(frame_type: int, payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload exceeds protocol maximum")
    header = HEADER.pack(SYNC, VERSION, frame_type, len(payload))
    body = header[2:] + payload
    return header + payload + struct.pack("<H", crc16_ccitt_false(body))


def iter_frames(data: bytes) -> tuple[list[Frame], list[dict[str, Any]]]:
    frames: list[Frame] = []
    issues: list[dict[str, Any]] = []
    offset = 0

    while offset < len(data):
        sync_offset = data.find(SYNC, offset)
        if sync_offset < 0:
            if offset < len(data):
                issues.append({"kind": "trailing_unframed_bytes", "offset": offset,
                               "count": len(data) - offset})
            break
        if sync_offset > offset:
            issues.append({"kind": "resynchronized", "offset": offset,
                           "count": sync_offset - offset})
        offset = sync_offset

        if len(data) - offset < HEADER.size:
            issues.append({"kind": "truncated_header", "offset": offset,
                           "count": len(data) - offset})
            break

        _, version, frame_type, payload_length = HEADER.unpack_from(data, offset)
        if payload_length > MAX_PAYLOAD:
            issues.append({"kind": "invalid_length", "offset": offset,
                           "length": payload_length})
            offset += 1
            continue

        frame_length = FRAME_OVERHEAD + payload_length
        if len(data) - offset < frame_length:
            issues.append({"kind": "truncated_frame", "offset": offset,
                           "expected_bytes": frame_length,
                           "available_bytes": len(data) - offset})
            break

        encoded = data[offset:offset + frame_length]
        expected_crc = struct.unpack_from("<H", encoded, frame_length - 2)[0]
        actual_crc = crc16_ccitt_false(encoded[2:-2])
        if expected_crc != actual_crc:
            issues.append({"kind": "crc_error", "offset": offset,
                           "expected": expected_crc, "actual": actual_crc})
            offset += 1
            continue
        if version != VERSION:
            issues.append({"kind": "unsupported_version", "offset": offset,
                           "version": version})
            offset += frame_length
            continue

        frames.append(Frame(offset, version, frame_type,
                            encoded[HEADER.size:-2], encoded))
        offset += frame_length

    return frames, issues


def _sequence_status(previous: int | None, current: int) -> tuple[str, bool]:
    if previous is None:
        return "first", False
    delta = (current - previous) & U32_MASK
    if delta == 0:
        return "duplicate", False
    if delta >= U32_HALF:
        return "out_of_order", False
    return ("gap" if delta > 1 else "ok"), True


def _signed_u32_delta(value: int, origin: int) -> int:
    delta = (value - origin) & U32_MASK
    return delta if delta < U32_HALF else delta - (1 << 32)


def _host_receive_for_frame(
    frame_end_offset: int,
    receive_chunks: list[dict[str, Any]],
    chunk_ends: list[int],
) -> tuple[int | None, int | None]:
    index = bisect.bisect_left(chunk_ends, frame_end_offset)
    if index < len(receive_chunks):
        chunk = receive_chunks[index]
        chunk_start = chunk["offset"]
        chunk_end = chunk_start + chunk["length"]
        if chunk_start < frame_end_offset <= chunk_end:
            return index, chunk["host_rx_monotonic_ns"]
    return None, None


def decode_bytes(
    data: bytes,
    receive_chunks: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if receive_chunks is None:
        receive_chunks = []
    chunk_ends = [
        chunk["offset"] + chunk["length"] for chunk in receive_chunks
    ]
    frames, issues = iter_frames(data)
    samples: list[dict[str, Any]] = []
    sessions: list[dict[str, Any]] = []
    stats: list[dict[str, int]] = []
    previous_schedule: int | None = None
    previous_attempt: int | None = None
    previous_scheduled_raw: int | None = None
    scheduled_unwrapped: int | None = None
    schedule_gaps = 0
    attempt_gaps = 0
    duplicate_sequences = 0
    out_of_order_sequences = 0
    session_index = -1

    for frame_index, frame in enumerate(frames):
        if frame.frame_type == FRAME_SESSION:
            if len(frame.payload) != SESSION.size:
                issues.append({"kind": "bad_session_payload", "offset": frame.offset,
                               "length": len(frame.payload)})
                continue
            period, resolution, baud, i2c_timing, zero, flags, address, build_id = \
                SESSION.unpack(frame.payload)
            session_index += 1
            previous_schedule = None
            previous_attempt = None
            previous_scheduled_raw = None
            scheduled_unwrapped = None
            session_rx_index, session_rx_ns = _host_receive_for_frame(
                frame.offset + len(frame.encoded), receive_chunks, chunk_ends
            )
            sessions.append({
                "session_index": session_index,
                "frame_offset": frame.offset,
                "nominal_period_us": period,
                "timer_resolution_ns": resolution,
                "baud_rate": baud,
                "i2c_timing_register": i2c_timing,
                "zero_raw_count": zero,
                "zero_valid": bool(flags & 1),
                "sensor_address_7bit": address,
                "build_id": build_id.decode("ascii", errors="replace").rstrip("\x00"),
                "host_rx_chunk_index": session_rx_index
                if session_rx_index is not None else "",
                "host_rx_monotonic_ns": session_rx_ns
                if session_rx_ns is not None else "",
            })
            continue

        if frame.frame_type == FRAME_STATS:
            if len(frame.payload) != STATS.size:
                issues.append({"kind": "bad_stats_payload", "offset": frame.offset,
                               "length": len(frame.payload)})
                continue
            (slots, attempts, missed, failures, drops, dropped_bytes, uart_errors,
             last_tx_complete_us, completed_bytes) = \
                STATS.unpack(frame.payload)
            stats.append({
                "session_index": session_index,
                "frame_offset": frame.offset,
                "schedule_slots": slots,
                "read_attempts": attempts,
                "missed_slots": missed,
                "sensor_failures": failures,
                "uart_dropped_frames": drops,
                "uart_dropped_bytes": dropped_bytes,
                "uart_errors": uart_errors,
                "last_tx_complete_time_us_raw": last_tx_complete_us,
                "tx_completed_bytes": completed_bytes,
            })
            continue

        if frame.frame_type != FRAME_SAMPLE:
            issues.append({"kind": "unknown_frame_type", "offset": frame.offset,
                           "frame_type": frame.frame_type})
            continue
        if len(frame.payload) != SAMPLE.size:
            issues.append({"kind": "bad_sample_payload", "offset": frame.offset,
                           "length": len(frame.payload)})
            continue

        (schedule_index, attempt_index, scheduled_raw, read_start_raw,
         read_end_raw, tx_enqueue_raw, raw_count, zero_count, flags, classification,
         angle_microdegrees) = SAMPLE.unpack(frame.payload)

        schedule_status, advances = _sequence_status(previous_schedule, schedule_index)
        if schedule_status == "gap":
            schedule_gaps += ((schedule_index - previous_schedule) & U32_MASK) - 1

        if schedule_status == "first":
            scheduled_unwrapped = scheduled_raw
        elif advances and scheduled_unwrapped is not None and previous_scheduled_raw is not None:
            scheduled_unwrapped += (scheduled_raw - previous_scheduled_raw) & U32_MASK

        if schedule_status != "duplicate" and schedule_status != "out_of_order":
            previous_schedule = schedule_index
            previous_scheduled_raw = scheduled_raw

        attempted = bool(flags & FLAG_ATTEMPTED)
        attempt_status = "not_attempted"
        if attempted:
            attempt_status, _ = _sequence_status(previous_attempt, attempt_index)
            if attempt_status == "gap":
                attempt_gaps += ((attempt_index - previous_attempt) & U32_MASK) - 1
            if attempt_status not in ("duplicate", "out_of_order"):
                previous_attempt = attempt_index
        if "duplicate" in (schedule_status, attempt_status):
            duplicate_sequences += 1
        if "out_of_order" in (schedule_status, attempt_status):
            out_of_order_sequences += 1
        sequence_status = f"schedule_{schedule_status};attempt_{attempt_status}"

        actual_start = None
        actual_end = None
        sample_time_is_ordered = schedule_status not in ("duplicate", "out_of_order")
        if attempted and scheduled_unwrapped is not None and sample_time_is_ordered:
            actual_start = scheduled_unwrapped + _signed_u32_delta(
                read_start_raw, scheduled_raw
            )
            actual_end = scheduled_unwrapped + _signed_u32_delta(
                read_end_raw, scheduled_raw
            )

        valid_measurement = bool(flags & FLAG_MEASUREMENT_VALID)
        receive_chunk_index, host_rx_monotonic_ns = _host_receive_for_frame(
            frame.offset + len(frame.encoded), receive_chunks, chunk_ends
        )
        samples.append({
            "frame_index": frame_index,
            "session_index": session_index,
            "frame_offset": frame.offset,
            "schedule_index": schedule_index,
            "attempt_index": attempt_index if attempted else "",
            "scheduled_time_us_raw": scheduled_raw,
            "scheduled_time_us_unwrapped": scheduled_unwrapped
            if sample_time_is_ordered else "",
            "read_start_time_us_raw": read_start_raw if attempted else "",
            "read_end_time_us_raw": read_end_raw if attempted else "",
            "tx_enqueue_time_us_raw": tx_enqueue_raw,
            "read_start_time_us_unwrapped": actual_start
            if attempted and sample_time_is_ordered else "",
            "read_end_time_us_unwrapped": actual_end
            if attempted and sample_time_is_ordered else "",
            "tx_enqueue_time_us_unwrapped": scheduled_unwrapped
            + _signed_u32_delta(tx_enqueue_raw, scheduled_raw)
            if scheduled_unwrapped is not None and sample_time_is_ordered else "",
            "raw_count": "" if raw_count == RAW_MISSING else raw_count,
            "zero_raw_count": zero_count if flags & FLAG_ZERO_VALID else "",
            "zero_valid": bool(flags & FLAG_ZERO_VALID),
            "measurement_valid": valid_measurement,
            "angle_microdegrees": angle_microdegrees
            if valid_measurement and angle_microdegrees != ANGLE_MISSING else "",
            "angle_deg": angle_microdegrees / 1_000_000.0
            if valid_measurement and angle_microdegrees != ANGLE_MISSING else "",
            "classification": CLASSIFICATIONS.get(classification,
                                                   f"unknown_{classification}"),
            "sequence_status": sequence_status,
            "host_rx_chunk_index": receive_chunk_index
            if receive_chunk_index is not None else "",
            "host_rx_monotonic_ns": host_rx_monotonic_ns
            if host_rx_monotonic_ns is not None else "",
        })

    report = {
        "protocol_version": VERSION,
        "input_bytes": len(data),
        "valid_frames": len(frames),
        "sample_records": len(samples),
        "session_records": sessions,
        "stats_records": stats,
        "schedule_sequence_gaps": schedule_gaps,
        "attempt_sequence_gaps": attempt_gaps,
        "duplicate_sequences": duplicate_sequences,
        "out_of_order_sequences": out_of_order_sequences,
        "issues": issues,
        "host_receive_timestamps": "chunk-level host monotonic read completion"
        if receive_chunks else None,
    }
    return samples, report


def decode_file(
    input_path: Path,
    csv_path: Path,
    report_path: Path,
    expected_firmware_id: str | None = None,
    build_manifest_path: Path | None = None,
) -> dict[str, Any]:
    raw = input_path.read_bytes()
    capture_metadata_path = input_path.with_suffix(
        input_path.suffix + ".capture.json"
    )
    capture_metadata: dict[str, Any] = {}
    capture_metadata_issue: str | None = None
    if capture_metadata_path.exists():
        try:
            parsed_metadata = json.loads(
                capture_metadata_path.read_text(encoding="utf-8")
            )
            if isinstance(parsed_metadata, dict):
                capture_metadata = parsed_metadata
            else:
                capture_metadata_issue = "capture_metadata_invalid_shape"
        except (json.JSONDecodeError, UnicodeDecodeError):
            capture_metadata_issue = "capture_metadata_invalid_json"
    samples, report = decode_bytes(
        raw, capture_metadata.get("receive_chunks", [])
    )
    raw_sha256 = hashlib.sha256(raw).hexdigest()
    report["input_sha256"] = raw_sha256
    report["raw_capture_sha256"] = raw_sha256
    if not report["session_records"]:
        report["issues"].append({"kind": "missing_session_metadata"})

    manifest_path = build_manifest_path
    if manifest_path is None:
        sidecar_manifest_path = capture_metadata.get("build_manifest_path")
        if isinstance(sidecar_manifest_path, str) and sidecar_manifest_path:
            manifest_path = Path(sidecar_manifest_path)
    manifest_info = inspect_build_manifest(manifest_path)

    sidecar_expected_id = capture_metadata.get("expected_firmware_id")
    if expected_firmware_id is not None:
        expected_id_source = "command_line"
    elif valid_firmware_id(sidecar_expected_id):
        expected_firmware_id = sidecar_expected_id
        expected_id_source = "capture_metadata"
    elif valid_firmware_id(manifest_info.get("firmware_build_id")):
        expected_firmware_id = manifest_info["firmware_build_id"]
        expected_id_source = "build_manifest"
    else:
        expected_id_source = "missing"

    observed_ids = [
        session.get("build_id", "")
        for session in report["session_records"]
    ]
    report["provenance"] = validate_capture_provenance(
        expected_firmware_id,
        observed_ids,
        manifest_info,
        capture_metadata if capture_metadata_path.exists() else None,
        raw_sha256,
        expected_id_source,
    )
    if capture_metadata_issue is not None:
        report["provenance"]["issues"].append(capture_metadata_issue)
        report["provenance"]["verified"] = False
        report["provenance"]["status"] = "unverified"
    if capture_metadata.get("capture_metadata_version") == 3:
        start = capture_metadata.get("measurement_start_offset")
        end = capture_metadata.get("measurement_end_offset")
        valid_bounds = (
            isinstance(start, int) and not isinstance(start, bool)
            and isinstance(end, int) and not isinstance(end, bool)
            and 0 <= start <= end <= len(raw)
        )
        acquisition_issues = []
        if capture_metadata.get("session_acquisition") != "matched":
            acquisition_issues.append("session_acquisition_failed")
        if capture_metadata.get("zero_confirmation") not in ("confirmed", "not_requested"):
            acquisition_issues.append("zero_confirmation_failed")
        if capture_metadata.get("measurement_status") != "complete" or not valid_bounds:
            acquisition_issues.append("measurement_incomplete")
        if capture_metadata.get("failure_reason") or len(capture_metadata.get("session_events", [])) != 1:
            acquisition_issues.append("capture_failed_or_session_transition")
        if acquisition_issues:
            report["provenance"]["issues"].extend(acquisition_issues)
            report["provenance"]["verified"] = False
            report["provenance"]["status"] = "unverified"
        if valid_bounds:
            for sample in samples:
                offset = sample["frame_offset"]
                sample["capture_phase"] = (
                    "pre_measurement" if offset < start
                    else "measurement" if offset < end else "post_measurement"
                )
            measurement_samples, measurement_report = decode_bytes(raw[start:end])
            for issue in measurement_report["issues"]:
                if "offset" in issue:
                    issue["offset"] += start
            report["measurement_integrity"] = {
                key: measurement_report[key] for key in (
                    "sample_records", "schedule_sequence_gaps",
                    "attempt_sequence_gaps", "duplicate_sequences",
                    "out_of_order_sequences", "issues",
                )
            }
            report["measurement_integrity"]["boundary_completion"] = (
                capture_metadata.get("boundary_completion")
            )
            report["measurement_integrity"]["boundary_bytes"] = len(raw) - end
            invalid_measurements = sum(
                not sample["measurement_valid"] for sample in measurement_samples
            )
            report["measurement_integrity"]["invalid_measurements"] = invalid_measurements
            has_issues = bool(measurement_report["issues"]) or any(
                measurement_report[key] for key in (
                    "schedule_sequence_gaps", "attempt_sequence_gaps",
                    "duplicate_sequences", "out_of_order_sequences",
                )
            ) or invalid_measurements > 0
            report["measurement_integrity"]["status"] = (
                "issues_detected" if has_issues
                else "capture_interrupted" if capture_metadata.get("measurement_status") != "complete"
                else "boundary_incomplete" if capture_metadata.get("boundary_completion") == "partial_frame_timeout"
                else "no_samples" if not measurement_samples
                else "no_detected_framing_or_sequence_issues"
            )
            report["measurement_integrity"]["note"] = (
                "Boundaries use host chunk receipt and frame offsets; a partial "
                "terminal frame may have started before the host deadline."
            )
        else:
            report["measurement_integrity"] = None
    if capture_metadata_path.exists():
        report["capture_metadata_file"] = capture_metadata_path.name
        report["capture_metadata"] = {
            key: value for key, value in capture_metadata.items()
            if key != "receive_chunks"
        }

    fieldnames = list(samples[0]) if samples else [
        "frame_index", "frame_offset", "schedule_index", "attempt_index",
        "scheduled_time_us_raw", "scheduled_time_us_unwrapped",
        "read_start_time_us_raw", "read_end_time_us_raw",
        "tx_enqueue_time_us_raw",
        "read_start_time_us_unwrapped", "read_end_time_us_unwrapped",
        "tx_enqueue_time_us_unwrapped",
        "raw_count", "zero_raw_count", "zero_valid", "measurement_valid",
        "angle_microdegrees", "angle_deg", "classification", "sequence_status",
        "host_rx_chunk_index", "host_rx_monotonic_ns",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(samples)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Original binary capture; never modified")
    parser.add_argument("--csv", type=Path, help="Derived CSV path")
    parser.add_argument("--report", type=Path, help="Derived JSON integrity report path")
    parser.add_argument(
        "--expected-firmware-id",
        help="Expected 16-character session ID; otherwise use capture metadata or manifest",
    )
    parser.add_argument(
        "--build-manifest",
        type=Path,
        help="Post-link manifest; otherwise use the path recorded at capture time",
    )
    args = parser.parse_args()

    if (
        args.expected_firmware_id is not None
        and not valid_firmware_id(args.expected_firmware_id)
    ):
        parser.error("expected firmware ID must be exactly 16 printable ASCII characters")

    csv_path = args.csv or args.capture.with_suffix(".csv")
    report_path = args.report or args.capture.with_suffix(".report.json")
    resolved_capture = args.capture.resolve()
    resolved_csv = csv_path.resolve()
    resolved_report = report_path.resolve()
    if resolved_capture in (resolved_csv, resolved_report) or resolved_csv == resolved_report:
        parser.error("input and derived output paths must be distinct")
    if csv_path.exists() or report_path.exists():
        parser.error("derived output already exists; choose new paths to preserve prior data")
    report = decode_file(
        args.capture,
        csv_path,
        report_path,
        args.expected_firmware_id,
        args.build_manifest,
    )
    print(
        f"frames={report['valid_frames']} samples={report['sample_records']} "
        f"issues={len(report['issues'])} schedule_gaps={report['schedule_sequence_gaps']} "
        f"attempt_gaps={report['attempt_sequence_gaps']} "
        f"provenance={report['provenance']['status']} "
        f"expected_id={report['provenance']['expected_firmware_id'] or 'missing'} "
        f"observed_ids={report['provenance']['observed_session_firmware_ids']} "
        f"provenance_issues={report['provenance']['issues']}"
    )
    return 0 if report["provenance"]["verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
