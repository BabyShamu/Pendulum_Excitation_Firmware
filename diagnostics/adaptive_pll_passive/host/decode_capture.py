#!/usr/bin/env python3
"""Decode protocol-v2 frames from an adaptive-PLL diagnostic capture."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from provenance import (
    inspect_build_manifest,
    sha256_bytes,
    validate_capture_provenance,
)

SYNC = b"\xA5\x5A"
PROTOCOL_VERSION = 2
FRAME_HEADER_SIZE = 6
FRAME_OVERHEAD = 8
MAX_PAYLOAD = 160
FRAME_SESSION = 1
FRAME_SAMPLE = 2
FRAME_STATS = 3
FRAME_EVENT = 4
SAMPLE_SIZE = 34
SESSION_SIZE = 81
EVENT_SIZE = 22
STATS_SIZE = 118
TIMESTAMP_MISSING = (1 << 48) - 1
FLAG_ATTEMPTED = 0x08
FLAG_ZERO_VALID = 0x10
FLAG_MEASUREMENT_VALID = 0x20
FLAG_PLL_VALID = 0x40
FLAG_TIMING_ACCEPTED = 0x80

SAMPLE_TAIL = struct.Struct("<HffffBB")
SESSION_PREFIX = struct.Struct("<QQ8I H BBB H BB")
EVENT_PREFIX = struct.Struct("<BBBBII")
STATS_PREFIX = struct.Struct("<Q27IH")


@dataclass(frozen=True)
class Frame:
    offset: int
    version: int
    frame_type: int
    payload: bytes
    raw: bytes


@dataclass
class DecodedCapture:
    frames: list[Frame]
    issues: list[dict[str, Any]]
    trailing_bytes: int


class FrameStreamDecoder:
    """Incremental frame scanner; source bytes remain the caller's responsibility."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._buffer_offset = 0
        self.frames: list[Frame] = []
        self.issues: list[dict[str, Any]] = []

    @property
    def buffered_bytes(self) -> int:
        return len(self._buffer)

    def _discard(self, count: int) -> None:
        del self._buffer[:count]
        self._buffer_offset += count

    def feed(self, chunk: bytes) -> list[Frame]:
        self._buffer.extend(chunk)
        emitted: list[Frame] = []
        while True:
            sync_at = self._buffer.find(SYNC)
            if sync_at < 0:
                keep = 1 if self._buffer.endswith(SYNC[:1]) else 0
                discard_count = len(self._buffer) - keep
                if discard_count:
                    self.issues.append({
                        "offset": self._buffer_offset,
                        "kind": "unsynchronized_bytes",
                        "length": discard_count,
                    })
                    self._discard(discard_count)
                break
            if sync_at:
                self.issues.append({
                    "offset": self._buffer_offset,
                    "kind": "unsynchronized_bytes",
                    "length": sync_at,
                })
                self._discard(sync_at)
            if len(self._buffer) < FRAME_HEADER_SIZE:
                break

            version = self._buffer[2]
            payload_length = int.from_bytes(self._buffer[4:6], "little")
            if version != PROTOCOL_VERSION:
                self.issues.append({"offset": self._buffer_offset,
                                    "kind": "unsupported_version",
                                    "version": version})
                self._discard(1)
                continue
            if payload_length > MAX_PAYLOAD:
                self.issues.append({"offset": self._buffer_offset,
                                    "kind": "payload_too_large",
                                    "length": payload_length})
                self._discard(1)
                continue
            frame_length = FRAME_OVERHEAD + payload_length
            if len(self._buffer) < frame_length:
                break
            raw = bytes(self._buffer[:frame_length])
            expected_crc = int.from_bytes(raw[-2:], "little")
            actual_crc = crc16_ccitt_false(raw[2:-2])
            if expected_crc != actual_crc:
                self.issues.append({"offset": self._buffer_offset,
                                    "kind": "crc_mismatch",
                                    "expected": expected_crc,
                                    "actual": actual_crc})
                self._discard(1)
                continue

            frame = Frame(self._buffer_offset, version, raw[3],
                          raw[FRAME_HEADER_SIZE:-2], raw)
            emitted.append(frame)
            self.frames.append(frame)
            self._discard(frame_length)
        return emitted

    def finish(self) -> int:
        if self._buffer:
            self.issues.append({"offset": self._buffer_offset,
                                "kind": "truncated_frame",
                                "length": len(self._buffer)})
        return len(self._buffer)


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
    header = SYNC + bytes((PROTOCOL_VERSION, frame_type)) + len(payload).to_bytes(2, "little")
    body = header[2:] + payload
    return header + payload + crc16_ccitt_false(body).to_bytes(2, "little")


def _u48(data: bytes) -> int:
    return int.from_bytes(data, "little")


def decode_sample(payload: bytes) -> dict[str, Any]:
    if len(payload) != SAMPLE_SIZE:
        raise ValueError(f"sample payload must be {SAMPLE_SIZE} bytes")
    schedule_index, attempt_index = struct.unpack_from("<II", payload, 0)
    actual_time_offset_us = _u48(payload[8:14])
    raw_count, theta_rad, phase_rad, frequency_rad_s, amplitude_rad, flags, status = (
        SAMPLE_TAIL.unpack_from(payload, 14)
    )
    return {
        "schedule_index": schedule_index,
        "attempt_index": attempt_index,
        "actual_time_offset_us": actual_time_offset_us,
        "raw_count": raw_count,
        "theta_rad": theta_rad,
        "phase_rad": phase_rad,
        "frequency_rad_s": frequency_rad_s,
        "amplitude_rad": amplitude_rad,
        "flags_status": flags,
        "sensor_status": flags & 0x07,
        "attempted": bool(flags & FLAG_ATTEMPTED),
        "zero_valid": bool(flags & FLAG_ZERO_VALID),
        "measurement_valid": bool(flags & FLAG_MEASUREMENT_VALID),
        "pll_valid": bool(flags & FLAG_PLL_VALID),
        "timing_accepted": bool(flags & FLAG_TIMING_ACCEPTED),
        "adapter_status": status,
    }


def decode_session(payload: bytes) -> dict[str, Any]:
    if len(payload) != SESSION_SIZE:
        raise ValueError(f"session payload must be {SESSION_SIZE} bytes")
    (session_time_origin_us, schedule_time_origin_us, session_id,
     schedule_origin_index, attempt_origin_index, nominal_period_us,
     timer_resolution_ns, baud_rate, i2c_timing_register,
     timing_tolerance_us, zero_count, flags, sensor_address_7bit,
     sensor_angle_register, max_step_counts, board_id, resolution_bits) = (
        SESSION_PREFIX.unpack_from(payload)
    )
    offset = SESSION_PREFIX.size
    estimator_config_id = payload[offset:offset + 8].decode("ascii", "replace").rstrip("\0")
    build_id = payload[offset + 8:offset + 24].decode("ascii", "replace").rstrip("\0")
    return {
        "session_time_origin_us": session_time_origin_us,
        "schedule_time_origin_us": schedule_time_origin_us,
        "session_id": session_id,
        "schedule_origin_index": schedule_origin_index,
        "attempt_origin_index": attempt_origin_index,
        "nominal_period_us": nominal_period_us,
        "timer_resolution_ns": timer_resolution_ns,
        "baud_rate": baud_rate,
        "i2c_timing_register": i2c_timing_register,
        "timing_tolerance_us": timing_tolerance_us,
        "zero_count": zero_count,
        "zero_valid": bool(flags & 0x01),
        "i2c_initialized": bool(flags & 0x02),
        "sensor_address_7bit": sensor_address_7bit,
        "sensor_angle_register": sensor_angle_register,
        "max_step_counts": max_step_counts,
        "board_id": board_id,
        "resolution_bits": resolution_bits,
        "estimator_config_id": estimator_config_id,
        "firmware_id": build_id,
    }


def decode_event(payload: bytes) -> dict[str, Any]:
    if len(payload) != EVENT_SIZE:
        raise ValueError(f"event payload must be {EVENT_SIZE} bytes")
    event_type, sensor_status, adapter_status, flags, schedule_index, attempt_index = (
        EVENT_PREFIX.unpack_from(payload)
    )
    timestamp = _u48(payload[12:18])
    event_index, value = struct.unpack_from("<HH", payload, 18)
    return {
        "event_type": event_type,
        "sensor_status": sensor_status,
        "adapter_status": adapter_status,
        "flags": flags,
        "schedule_index": schedule_index,
        "attempt_index": attempt_index,
        "actual_time_offset_us": timestamp,
        "event_index": event_index,
        "value": value,
    }


def decode_stats(payload: bytes) -> dict[str, Any]:
    if len(payload) != STATS_SIZE:
        raise ValueError(f"statistics payload must be {STATS_SIZE} bytes")
    values = STATS_PREFIX.unpack(payload)
    names = (
        "report_time_offset_us", "sample_count",
        "sensor_duration_min_us", "sensor_duration_mean_us", "sensor_duration_max_us",
        "adapter_duration_min_us", "adapter_duration_mean_us", "adapter_duration_max_us",
        "total_duration_min_us", "total_duration_mean_us", "total_duration_max_us",
        "interval_min_us", "interval_mean_us", "interval_max_us",
        "jitter_mean_us", "jitter_stddev_us", "jitter_max_abs_us",
        "max_scheduling_lateness_us", "missed_slots", "sensor_failures",
        "invalid_measurements", "timing_rejections", "pll_resets",
        "uart_dropped_frames", "uart_dropped_bytes", "uart_errors",
        "event_drops", "event_suppressed", "max_tx_queue_occupancy",
    )
    decoded = dict(zip(names, values, strict=True))
    decoded["jitter_mean_us"] = struct.unpack_from("<i", payload, 8 + 13 * 4)[0]
    return decoded


def decode_capture(data: bytes) -> DecodedCapture:
    decoder = FrameStreamDecoder()
    decoder.feed(data)
    trailing = decoder.finish()
    for frame in decoder.frames:
        try:
            decoded = _decode_payload(frame)
        except ValueError as error:
            decoder.issues.append({
                "offset": frame.offset,
                "kind": "invalid_payload",
                "message": str(error),
            })
            continue
        if frame.frame_type == FRAME_SAMPLE and decoded is not None:
            if not all(math.isfinite(decoded[name]) for name in (
                "theta_rad", "phase_rad", "frequency_rad_s", "amplitude_rad"
            )):
                decoder.issues.append({
                    "offset": frame.offset,
                    "kind": "nonfinite_sample_output",
                })
    return DecodedCapture(decoder.frames, decoder.issues, trailing)


def _decode_payload(frame: Frame) -> dict[str, Any] | None:
    if frame.frame_type == FRAME_SESSION:
        return decode_session(frame.payload)
    if frame.frame_type == FRAME_SAMPLE:
        return decode_sample(frame.payload)
    if frame.frame_type == FRAME_STATS:
        return decode_stats(frame.payload)
    if frame.frame_type == FRAME_EVENT:
        return decode_event(frame.payload)
    return None


def _sequence_report(frames: list[Frame]) -> dict[str, Any]:
    previous_schedule: int | None = None
    previous_attempt: int | None = None
    schedule_discontinuities: list[int] = []
    attempt_discontinuities: list[int] = []
    for frame in frames:
        if frame.frame_type == FRAME_SESSION:
            previous_schedule = None
            previous_attempt = None
            continue
        if frame.frame_type != FRAME_SAMPLE:
            continue
        try:
            sample = decode_sample(frame.payload)
        except ValueError:
            continue
        schedule = sample["schedule_index"]
        if previous_schedule is not None and schedule != ((previous_schedule + 1) & 0xFFFFFFFF):
            schedule_discontinuities.append(frame.offset)
        previous_schedule = schedule
        if sample["attempted"]:
            attempt = sample["attempt_index"]
            if previous_attempt is not None:
                expected_attempt = (
                    0 if previous_attempt == 0xFFFFFFFE
                    else (previous_attempt + 1) & 0xFFFFFFFF
                )
                if attempt != expected_attempt:
                    attempt_discontinuities.append(frame.offset)
            previous_attempt = attempt
    return {
        "schedule_discontinuity_offsets": schedule_discontinuities,
        "attempt_discontinuity_offsets": attempt_discontinuities,
        "schedule_discontinuities": len(schedule_discontinuities),
        "attempt_discontinuities": len(attempt_discontinuities),
    }


def integrity_report(frames: list[Frame]) -> dict[str, Any]:
    sequence = _sequence_report(frames)
    stats = []
    malformed = []
    samples = 0
    for frame in frames:
        try:
            if frame.frame_type == FRAME_STATS:
                stats.append(decode_stats(frame.payload))
            elif frame.frame_type == FRAME_SAMPLE:
                sample = decode_sample(frame.payload)
                samples += 1
                if sample["attempted"] and sample["attempt_index"] == 0xFFFFFFFF:
                    malformed.append(frame.offset)
        except ValueError:
            malformed.append(frame.offset)
    counters = (
        "missed_slots", "uart_dropped_frames", "uart_dropped_bytes",
        "uart_errors", "event_drops", "event_suppressed",
    )
    reported_faults = {
        name: max((record[name] for record in stats), default=0)
        for name in counters
    }
    issues = []
    if samples == 0:
        issues.append("no_sample_frames")
    if not stats:
        issues.append("no_statistics_frames")
    if sequence["schedule_discontinuities"] or sequence["attempt_discontinuities"]:
        issues.append("sample_sequence_discontinuity")
    if malformed:
        issues.append("malformed_sample_or_statistics")
    if any(reported_faults.values()):
        issues.append("firmware_reported_loss_or_uart_error")
    if any(record["jitter_stddev_us"] == 0xFFFFFFFF for record in stats):
        issues.append("jitter_statistics_overflow")
    return {
        "status": "incomplete_or_faulted" if issues else "no_detected_loss",
        "issues": issues,
        "sequence": sequence,
        "statistics_frames": len(stats),
        "reported_cumulative_counters_max": reported_faults,
        "malformed_offsets": malformed,
        "limitation": (
            "Cumulative statistics do not cover the interval after the last "
            "statistics frame; missing trailing frames may be undetectable."
        ),
    }


def assess_capture(
    decoded: DecodedCapture,
    raw: bytes,
    metadata: dict[str, Any] | None,
    expected_id: str | None,
    manifest_info: dict[str, Any],
) -> dict[str, Any]:
    sessions: list[tuple[Frame, dict[str, Any]]] = []
    for frame in decoded.frames:
        if frame.frame_type == FRAME_SESSION:
            try:
                sessions.append((frame, decode_session(frame.payload)))
            except ValueError:
                pass
    provenance = validate_capture_provenance(
        expected_id, [session["firmware_id"] for _, session in sessions],
        manifest_info, metadata, sha256_bytes(raw),
    )
    session_offset = sessions[0][0].offset if len(sessions) == 1 else None
    if session_offset is not None and any(
        issue["offset"] >= session_offset for issue in decoded.issues
    ):
        provenance["issues"].append("session_stream_corrupt_or_incomplete")
    provenance["verified"] = not provenance["issues"]
    provenance["status"] = "verified" if provenance["verified"] else "unverified"

    whole_issues = list(decoded.issues)
    if len(sessions) != 1:
        whole_issues.append({"kind": "missing_or_multiple_sessions"})
    unknown = [frame.offset for frame in decoded.frames
               if frame.frame_type not in (FRAME_SESSION, FRAME_SAMPLE,
                                           FRAME_STATS, FRAME_EVENT)]
    whole_issues.extend({"offset": offset, "kind": "unknown_frame_type"}
                        for offset in unknown)
    whole = {
        "status": "clean" if not whole_issues else "issues_detected",
        "issues": whole_issues,
        "trailing_bytes": decoded.trailing_bytes,
    }

    issues: list[str] = []
    measurement_frames: list[Frame] = []
    zero_frame: Frame | None = None
    start = metadata.get("measurement_start_raw_offset") if metadata else None
    end = metadata.get("measurement_end_raw_offset") if metadata else None
    if not provenance["verified"]:
        issues.append("provenance_unverified")
    if not metadata or metadata.get("measurement_completed") is not True:
        issues.append("measurement_incomplete")
    if not metadata or metadata.get("capture_completion") != "boundary_complete":
        issues.append("capture_boundary_incomplete")
    if (
        not isinstance(start, int) or isinstance(start, bool)
        or not isinstance(end, int) or isinstance(end, bool)
        or session_offset is None
        or not (session_offset < start < end <= len(raw))
    ):
        issues.append("missing_or_ambiguous_measurement_boundaries")
    else:
        chunks = metadata.get("receive_chunks") if metadata else None
        cursor = 0
        chunk_ends: set[int] = set()
        chunk_error = not isinstance(chunks, list)
        if isinstance(chunks, list):
            for chunk in chunks:
                if (not isinstance(chunk, dict)
                        or chunk.get("offset") != cursor
                        or not isinstance(chunk.get("length"), int)
                        or isinstance(chunk.get("length"), bool)
                        or chunk["length"] <= 0):
                    chunk_error = True
                    break
                cursor += chunk["length"]
                chunk_ends.add(cursor)
        if chunk_error or cursor != len(raw) or start not in chunk_ends or end not in chunk_ends:
            issues.append("ambiguous_receive_chunk_boundaries")
        measurement_frames = [
            frame for frame in decoded.frames
            if frame.offset < end and frame.offset + len(frame.raw) > start
        ]
        if any(start <= issue["offset"] < end for issue in decoded.issues):
            issues.append("measurement_framing_or_crc_error")
        if metadata is not None:
            confirmation = metadata.get("zero_confirmation_raw_offset")
            command = metadata.get("zero_command_raw_offset")
            candidates = [
                frame for frame in decoded.frames
                if frame.frame_type == FRAME_SAMPLE
                and frame.offset + len(frame.raw) == confirmation
            ]
            if (
                metadata.get("zero_requested") is not True
                or metadata.get("zero_confirmation") != "confirmed"
                or confirmation != start
                or not isinstance(command, int)
                or command < session_offset + len(sessions[0][0].raw)
                or len(candidates) != 1
                or candidates[0].offset < command
            ):
                issues.append("zero_confirmation_missing_or_ambiguous")
            else:
                zero_frame = candidates[0]
                try:
                    zero = decode_sample(zero_frame.payload)
                    if not (zero["sensor_status"] == 6 and zero["attempted"]
                            and zero["zero_valid"] and zero["measurement_valid"]
                            and zero["raw_count"] < 4096 and zero["theta_rad"] == 0.0):
                        issues.append("zero_confirmation_invalid")
                except ValueError:
                    issues.append("zero_confirmation_invalid")
    relevant_frames = ([zero_frame] if zero_frame is not None else []) + measurement_frames
    integrity = integrity_report(relevant_frames)
    issues.extend(integrity["issues"])
    samples = []
    for frame in measurement_frames:
        if frame.frame_type == FRAME_SAMPLE:
            try:
                samples.append(decode_sample(frame.payload))
            except ValueError:
                pass
    invalid_samples = sum(not sample["attempted"] or not sample["zero_valid"]
                          or not sample["measurement_valid"]
                          or sample["raw_count"] >= 4096
                          or not math.isfinite(sample["theta_rad"])
                          for sample in samples)
    timing_rejections = sum(not sample["timing_accepted"] for sample in samples)
    if not samples:
        issues.append("no_measurement_samples")
    if invalid_samples:
        issues.append("invalid_sensor_measurements")
    if timing_rejections:
        issues.append("timing_rejected_samples")
    issues = list(dict.fromkeys(issues))
    measurement = {
        **integrity,
        "status": "no_detected_loss" if not issues else "incomplete_or_faulted",
        "issues": issues,
        "measurement_start_raw_offset": start,
        "measurement_end_raw_offset": end,
        "sample_count": len(samples),
        "invalid_sensor_samples": invalid_samples,
        "timing_rejected_samples": timing_rejections,
        "boundary_note": (
            "Byte offsets are host receipt boundaries, not exact MCU measurement times; "
            "frames crossing an end boundary are conservatively included."
        ),
    }
    return {
        "provenance": provenance,
        "measurement_integrity": measurement,
        "whole_capture_integrity": whole,
        "verified": provenance["verified"] and not issues and not whole_issues,
    }


def _write_csv(path: Path, frames: list[Frame]) -> None:
    rows = []
    for frame in frames:
        try:
            decoded = _decode_payload(frame)
        except ValueError:
            continue
        if decoded is not None:
            rows.append({"offset": frame.offset, "frame_type": frame.frame_type, **decoded})
    fields = sorted({key for row in rows for key in row})
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--csv", type=Path, help="write decoded frames to a new CSV file")
    parser.add_argument("--report", type=Path, help="write the JSON integrity report")
    parser.add_argument("--metadata", type=Path,
                        help="capture metadata sidecar (default: capture.bin.metadata.json)")
    parser.add_argument("--expected-id")
    parser.add_argument("--build-manifest", type=Path)
    args = parser.parse_args()

    raw = args.capture.read_bytes()
    decoded = decode_capture(raw)
    counts: dict[str, int] = {}
    for frame in decoded.frames:
        counts[str(frame.frame_type)] = counts.get(str(frame.frame_type), 0) + 1
    samples = []
    sessions = []
    for frame in decoded.frames:
        try:
            if frame.frame_type == FRAME_SAMPLE:
                samples.append(decode_sample(frame.payload))
            elif frame.frame_type == FRAME_SESSION:
                sessions.append(decode_session(frame.payload))
        except ValueError:
            continue
    metadata_path = args.metadata or args.capture.with_suffix(
        args.capture.suffix + ".metadata.json"
    )
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            metadata = None
    except (OSError, json.JSONDecodeError):
        metadata = None
    manifest_info = inspect_build_manifest(args.build_manifest)
    assessment = assess_capture(decoded, raw, metadata, args.expected_id, manifest_info)
    integrity = assessment["measurement_integrity"]
    report = {
        "capture": str(args.capture.resolve()),
        "raw_capture_sha256": hashlib.sha256(raw).hexdigest(),
        "raw_bytes": len(raw),
        "valid_frame_counts": counts,
        "issues": decoded.issues,
        "trailing_bytes": decoded.trailing_bytes,
        "session_firmware_ids": [session["firmware_id"] for session in sessions],
        "sample_count": len(samples),
        "valid_measurement_samples": sum(sample["measurement_valid"] for sample in samples),
        "valid_pll_samples": sum(sample["pll_valid"] for sample in samples),
        "timing_rejected_samples": sum(not sample["timing_accepted"] for sample in samples),
        "all_sample_outputs_finite": all(
            math.isfinite(sample[name])
            for sample in samples
            for name in ("theta_rad", "phase_rad", "frequency_rad_s", "amplitude_rad")
        ),
        "sequence_integrity": integrity["sequence"],
        "measurement_integrity": integrity,
        "provenance": assessment["provenance"],
        "whole_capture_integrity": assessment["whole_capture_integrity"],
        "verified": assessment["verified"],
    }
    if args.csv:
        _write_csv(args.csv, decoded.frames)
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.report:
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(rendered + "\n")
    print(rendered)
    return 0 if assessment["verified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())