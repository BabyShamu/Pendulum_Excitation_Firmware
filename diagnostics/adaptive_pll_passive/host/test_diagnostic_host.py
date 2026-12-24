from __future__ import annotations

import hashlib
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

from capture_serial import CaptureCoordinator, capture
from decode_capture import (
    FLAG_ATTEMPTED,
    FLAG_MEASUREMENT_VALID,
    FLAG_ZERO_VALID,
    FRAME_SAMPLE,
    FRAME_SESSION,
    FRAME_STATS,
    Frame,
    FrameStreamDecoder,
    SESSION_PREFIX,
    assess_capture,
    decode_capture,
    decode_event,
    decode_sample,
    decode_session,
    encode_frame,
    integrity_report,
)
from provenance import (
    firmware_build_id,
    inspect_build_manifest,
    sha256_bytes,
    sha256_file,
)
from replay_capture import replay


TEST_IDENTITY = {"identity_format": "D2", "test": "fixture"}
source_hashes = {
    "diagnostics/adaptive_pll_passive/src/main.c": "a" * 64,
    "diagnostics/adaptive_pll_passive/include/diag_protocol.h": "b" * 64,
    "lib/adaptive_pll/src/adaptive_pll.c": "c" * 64,
    "lib/adaptive_pll/src/adaptive_pll.h": "d" * 64,
}
TEST_FIRMWARE_ID = firmware_build_id(
    json.dumps(TEST_IDENTITY, sort_keys=True, separators=(",", ":")).encode()
)


def make_session(firmware_id: str) -> bytes:
    prefix = SESSION_PREFIX.pack(
        1000, 6000, 7, 0, 0, 5000, 1000, 115200, 0x00303D5B, 60,
        0, 0x02, 0x36, 0x0C, 512, 1, 12,
    )
    return encode_frame(FRAME_SESSION, prefix + b"PLL1C001" + firmware_id.encode("ascii"))


def make_sample(classification: int, flags: int, raw_count: int = 2048) -> bytes:
    payload = (
        struct.pack("<II", 1, 1)
        + (5000).to_bytes(6, "little")
        + struct.pack("<HffffBB", raw_count, 0.0, 0.0, 0.0, 0.0,
                      flags | classification, 0)
    )
    return encode_frame(FRAME_SAMPLE, payload)


def make_manifest(directory: Path, firmware_id: str) -> Path:
    elf = directory / "firmware.elf"
    binary = directory / "firmware.bin"
    elf.write_bytes(b"synthetic-elf")
    binary.write_bytes(b"synthetic-bin")
    manifest = {
        "manifest_version": 1,
        "firmware_build_id": firmware_id,
        "protocol_version": 2,
        "identity_inputs": TEST_IDENTITY,
        "identity_sha256": sha256_bytes(
            json.dumps(TEST_IDENTITY, sort_keys=True,
                       separators=(",", ":")).encode()
        ),
        "source_hashes": source_hashes,
        "artifacts": {
            "elf": {"file": elf.name, "sha256": sha256_file(elf)},
            "bin": {"file": binary.name, "sha256": sha256_file(binary)},
        },
    }
    path = directory / "firmware.build-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


class FakeSerial:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = list(chunks)
        self.writes: list[bytes] = []

    @property
    def in_waiting(self) -> int:
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, size: int) -> bytes:
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) <= size:
            return chunk
        self.chunks.insert(0, chunk[size:])
        return chunk[:size]

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        return len(data)


class IncrementingClock:
    def __init__(self) -> None:
        self.value = 1_000_000_000

    def __call__(self) -> int:
        self.value += 100_000_000
        return self.value


class DiagnosticHostTests(unittest.TestCase):
    def test_stream_decoder_handles_fragmentation_and_crc_failure(self) -> None:
        firmware_id = TEST_FIRMWARE_ID
        frame = make_session(firmware_id)
        decoder = FrameStreamDecoder()
        self.assertEqual(decoder.feed(b"noise" + frame[:3]), [])
        parsed = decoder.feed(frame[3:])
        self.assertEqual(len(parsed), 1)
        self.assertEqual(decode_session(parsed[0].payload)["firmware_id"], firmware_id)
        corrupt = bytearray(frame)
        corrupt[-1] ^= 0x80
        decoded = decode_capture(bytes(corrupt))
        self.assertEqual(decoded.frames, [])
        self.assertTrue(any(issue["kind"] == "crc_mismatch" for issue in decoded.issues))

    def test_sample_and_event_payload_shapes(self) -> None:
        sample_frame = Frame(0, 2, FRAME_SAMPLE,
                             make_sample(6, FLAG_ATTEMPTED | FLAG_ZERO_VALID |
                                         FLAG_MEASUREMENT_VALID)[6:-2],
                             b"")
        sample = decode_sample(sample_frame.payload)
        self.assertTrue(sample["attempted"])
        self.assertTrue(sample["zero_valid"])
        self.assertEqual(sample["sensor_status"], 6)
        event_payload = struct.pack("<BBBBII", 1, 0, 0, 0, 2, 3)
        event_payload += (5000).to_bytes(6, "little") + struct.pack("<HH", 4, 5)
        self.assertEqual(decode_event(event_payload)["event_index"], 4)

    def test_attempt_counter_reserved_value_rollover_is_not_a_gap(self) -> None:
        session = make_session(TEST_FIRMWARE_ID)
        flags = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID

        def sample_frame(schedule: int, attempt: int, time_offset: int) -> bytes:
            payload = (
                struct.pack("<II", schedule, attempt)
                + time_offset.to_bytes(6, "little")
                + struct.pack("<HffffBB", 2048, 0.0, 0.0, 0.0, 0.0, flags, 0)
            )
            return encode_frame(FRAME_SAMPLE, payload)

        capture_data = (
            session
            + sample_frame(0, 0xFFFFFFFE, 0)
            + sample_frame(1, 0, 5000)
        )
        report = decode_capture(capture_data)
        from decode_capture import _sequence_report

        self.assertEqual(_sequence_report(report.frames)["attempt_discontinuities"], 0)

    def test_capture_coordinator_requires_matching_identity_and_zero_sample(self) -> None:
        firmware_id = TEST_FIRMWARE_ID
        manifest = {"valid": True, "firmware_build_id": firmware_id}
        coordinator = CaptureCoordinator(firmware_id, manifest, 1.0, True, 2.0)
        session_raw = make_session(firmware_id)
        session = Frame(0, 2, FRAME_SESSION, session_raw[6:-2], session_raw)
        self.assertEqual(coordinator.process_frame(session, 10), "send_zero")
        coordinator.mark_zero_sent(11, len(session_raw))
        zero_raw = make_sample(6, FLAG_ATTEMPTED | FLAG_ZERO_VALID |
                               FLAG_MEASUREMENT_VALID)
        zero = Frame(len(session_raw), 2, FRAME_SAMPLE,
                     zero_raw[6:-2], zero_raw)
        coordinator.process_frame(zero, 20)
        self.assertEqual(coordinator.state, "measurement")
        self.assertEqual(coordinator.zero_confirmation_offset,
                         len(session_raw) + len(zero_raw))

    def test_zero_sample_received_before_command_is_not_confirmation(self) -> None:
        coordinator = CaptureCoordinator(
            TEST_FIRMWARE_ID,
            {"valid": True, "firmware_build_id": TEST_FIRMWARE_ID},
            1.0, True, 2.0,
        )
        session = make_session(TEST_FIRMWARE_ID)
        coordinator.process_frame(Frame(0, 2, FRAME_SESSION, session[6:-2], session), 10)
        zero = make_sample(6, FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        coordinator.mark_zero_sent(11, len(session) + len(zero))
        coordinator.process_frame(
            Frame(len(session), 2, FRAME_SAMPLE, zero[6:-2], zero), 12
        )
        self.assertEqual(coordinator.state, "zero")

    def test_integrity_requires_stats_and_reports_gaps_and_firmware_loss(self) -> None:
        sample = make_sample(0, FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        decoded = decode_capture(make_session(TEST_FIRMWARE_ID) + sample)
        self.assertIn("no_statistics_frames", integrity_report(decoded.frames)["issues"])
        stats = [0] * 27
        stats[22] = 1
        payload = struct.pack("<Q27IH", 0, *stats, 0)
        decoded = decode_capture(make_session(TEST_FIRMWARE_ID) + sample + sample +
                                 encode_frame(FRAME_STATS, payload))
        issues = integrity_report(decoded.frames)["issues"]
        self.assertIn("sample_sequence_discontinuity", issues)
        self.assertIn("firmware_reported_loss_or_uart_error", issues)

    def test_replay_unwraps_schedule_rollover(self) -> None:
        flags = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID | 0x80
        frames = [make_session(TEST_FIRMWARE_ID)]
        for schedule, attempt, timestamp in ((0xFFFFFFFF, 0, 5000), (0, 1, 10000)):
            payload = (struct.pack("<II", schedule, attempt)
                       + timestamp.to_bytes(6, "little")
                       + struct.pack("<HffffBB", 2048, 0.0, 0.0, 0.0, 0.0, flags, 0))
            frames.append(encode_frame(FRAME_SAMPLE, payload))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rollover.bin"
            path.write_bytes(b"".join(frames))
            report = replay(path)
        self.assertEqual(report["status_mismatches"], 0)

    def test_session_timeout_requests_manual_reset_without_auto_reset(self) -> None:
        coordinator = CaptureCoordinator(
            TEST_FIRMWARE_ID,
            {"valid": True, "firmware_build_id": TEST_FIRMWARE_ID},
            1.0,
            True,
            2.0,
        )
        coordinator.process_frame(
            Frame(0, 2, FRAME_SAMPLE, b"", b""), 10
        )
        coordinator.check_timeout(1_000_000_010, 10, 1_000_000_000)
        self.assertEqual(
            coordinator.failure, "session_timeout_manual_reset_required"
        )
        self.assertEqual(coordinator.state, "failed")

    def test_second_session_is_reported_as_restart(self) -> None:
        coordinator = CaptureCoordinator(
            TEST_FIRMWARE_ID,
            {"valid": True, "firmware_build_id": TEST_FIRMWARE_ID},
            1.0,
            False,
            2.0,
        )
        raw = make_session(TEST_FIRMWARE_ID)
        frame = Frame(0, 2, FRAME_SESSION, raw[6:-2], raw)
        coordinator.process_frame(frame, 10)
        restarted = Frame(len(raw), 2, FRAME_SESSION, raw[6:-2], raw)
        coordinator.process_frame(restarted, 20)
        self.assertEqual(coordinator.failure, "unexpected_session_restart")

    def test_zero_confirmation_timeout_is_distinct(self) -> None:
        coordinator = CaptureCoordinator(
            TEST_FIRMWARE_ID,
            {"valid": True, "firmware_build_id": TEST_FIRMWARE_ID},
            1.0,
            True,
            0.5,
        )
        raw = make_session(TEST_FIRMWARE_ID)
        coordinator.process_frame(
            Frame(0, 2, FRAME_SESSION, raw[6:-2], raw), 10
        )
        coordinator.mark_zero_sent(20, len(raw))
        coordinator.check_timeout(500_000_020, 10, 1_000_000_000)
        self.assertEqual(coordinator.failure, "zero_confirmation_timeout")

    def test_capture_preserves_unverified_mismatched_session_bytes(self) -> None:
        expected = TEST_FIRMWARE_ID
        observed = "D2QRSTUVWXYZABCD"
        clock = IncrementingClock()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            manifest = make_manifest(directory, expected)
            raw = b"\x99" + make_session(observed)
            serial = FakeSerial([raw])
            output = directory / "capture.bin"
            metadata = capture(serial, output, expected, manifest, 1.0,
                               zero_on_connect=True, session_timeout=1.0,
                               clock_ns=clock)
            self.assertEqual(output.read_bytes(), raw)
            self.assertEqual(metadata["failure"], "firmware_id_mismatch")
            self.assertFalse(metadata["verified"])
            self.assertEqual(serial.writes, [])
            self.assertEqual(metadata["raw_capture_sha256"],
                             hashlib.sha256(raw).hexdigest())

    def test_fake_serial_success_requires_zero_and_intact_measurement(self) -> None:
        flags = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID | 0x80
        session = make_session(TEST_FIRMWARE_ID)
        zero = make_sample(6, flags)
        sample = encode_frame(
            FRAME_SAMPLE,
            struct.pack("<II", 2, 2) + (10000).to_bytes(6, "little")
            + struct.pack("<HffffBB", 2048, 0.0, 0.0, 0.0, 0.0, flags, 0),
        )
        stats = encode_frame(FRAME_STATS, struct.pack("<Q27IH", 10000, *([0] * 27), 0))
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            manifest = make_manifest(directory, TEST_FIRMWARE_ID)
            completion = encode_frame(
                FRAME_SAMPLE,
                struct.pack("<II", 3, 3) + (15000).to_bytes(6, "little")
                + struct.pack("<HffffBB", 2048, 0.0, 0.0, 0.0, 0.0, flags, 0),
            )
            serial = FakeSerial([session, zero, sample + stats, completion])
            output = directory / "capture.bin"
            metadata = capture(serial, output, TEST_FIRMWARE_ID, manifest, 0.2,
                               clock_ns=IncrementingClock())
            self.assertEqual(output.read_bytes(), session + zero + sample + stats + completion)
            self.assertEqual(serial.writes, [b"ZERO"])
            self.assertEqual(metadata["zero_confirmation"], "confirmed")
            self.assertTrue(metadata["verified"])
            self.assertEqual(metadata["measurement_integrity"]["status"], "no_detected_loss")

    def test_independent_capture_classifications(self) -> None:
        flags = FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID | 0x80
        session = make_session(TEST_FIRMWARE_ID)
        zero = make_sample(6, flags)
        def indexed_sample(index: int, sample_flags: int = flags) -> bytes:
            return encode_frame(
                FRAME_SAMPLE,
                struct.pack("<II", index, index) + (index * 5000).to_bytes(6, "little")
                + struct.pack("<HffffBB", 2048, 0.0, 0.0, 0.0, 0.0,
                              sample_flags, 0),
            )

        sample = indexed_sample(2)
        stats = encode_frame(FRAME_STATS, struct.pack("<Q27IH", 10000, *([0] * 27), 0))
        tail = indexed_sample(3)
        with tempfile.TemporaryDirectory() as temp:
            manifest = inspect_build_manifest(make_manifest(Path(temp), TEST_FIRMWARE_ID))

            def assess(prefix: bytes = b"", measured: bytes = sample + stats,
                       suffix: bytes = tail, changes: dict | None = None,
                       info: dict | None = None,
                       session_bytes: bytes = session) -> dict:
                raw = prefix + session_bytes + zero + measured + suffix
                start = len(prefix + session_bytes + zero)
                metadata = {
                    "expected_firmware_id": TEST_FIRMWARE_ID,
                    "observed_session_firmware_ids": [TEST_FIRMWARE_ID],
                    "session_acquisition": "matched",
                    "raw_capture_sha256": sha256_bytes(raw),
                    "build_manifest": manifest,
                    "zero_requested": True,
                    "zero_command_raw_offset": len(prefix + session_bytes),
                    "zero_confirmation": "confirmed",
                    "zero_confirmation_raw_offset": start,
                    "measurement_start_raw_offset": start,
                    "measurement_end_raw_offset": start + len(measured),
                    "measurement_completed": True,
                    "capture_completion": "boundary_complete",
                    "receive_chunks": [
                        {"offset": 0, "length": len(prefix + session_bytes)},
                        {"offset": len(prefix + session_bytes), "length": len(zero)},
                        {"offset": start, "length": len(measured)},
                        {"offset": start + len(measured), "length": len(suffix)},
                    ],
                    "verified": False,
                }
                metadata.update(changes or {})
                return assess_capture(decode_capture(raw), raw, metadata,
                                      TEST_FIRMWARE_ID, info or manifest)

            clean = assess()
            self.assertTrue(clean["verified"])
            self.assertTrue(clean["provenance"]["verified"])
            partial = b"\xa5\x5a\x02\x02\x22\x00" + b"\x10" * 5
            corrupt = bytearray(make_sample(0, flags))
            corrupt[-1] ^= 1
            for prefix in (partial, bytes(corrupt)):
                with self.subTest(prefix=prefix):
                    result = assess(prefix=prefix)
                    self.assertTrue(result["provenance"]["verified"])
                    self.assertEqual(result["measurement_integrity"]["status"],
                                     "no_detected_loss")
                    self.assertEqual(result["whole_capture_integrity"]["status"],
                                     "issues_detected")
                    self.assertFalse(result["verified"])
            for measured, expected in (
                (bytes(corrupt) + sample + stats, "measurement_framing_or_crc_error"),
                (sample, "no_statistics_frames"),
                (indexed_sample(4) + stats, "sample_sequence_discontinuity"),
                (indexed_sample(2, flags & ~0x80) + stats, "timing_rejected_samples"),
                (indexed_sample(2, flags & ~FLAG_MEASUREMENT_VALID) + stats,
                 "invalid_sensor_measurements"),
            ):
                with self.subTest(expected=expected):
                    result = assess(measured=measured)
                    self.assertIn(expected, result["measurement_integrity"]["issues"])
                    self.assertFalse(result["verified"])
            for changes, expected in (
                ({"zero_confirmation": "failed"}, "zero_confirmation_missing_or_ambiguous"),
                ({"measurement_completed": False}, "measurement_incomplete"),
                ({"measurement_start_raw_offset": None},
                 "missing_or_ambiguous_measurement_boundaries"),
                ({"measurement_end_raw_offset": 0},
                 "missing_or_ambiguous_measurement_boundaries"),
                ({"receive_chunks": []}, "ambiguous_receive_chunk_boundaries"),
            ):
                with self.subTest(expected=expected):
                    result = assess(changes=changes)
                    self.assertIn(expected, result["measurement_integrity"]["issues"])
            for changes, info, suffix in (
                ({"expected_firmware_id": "D2QRSTUVWXYZABCD"}, None, tail),
                ({"raw_capture_sha256": "0" * 64}, None, tail),
                ({}, {**manifest, "valid": False, "issues": ["invalid_build_manifest"]}, tail),
                ({}, None, tail + session),
            ):
                with self.subTest(changes=changes, suffix=len(suffix)):
                    result = assess(changes=changes, info=info, suffix=suffix)
                    self.assertFalse(result["provenance"]["verified"])
                    self.assertFalse(result["verified"])
            self.assertFalse(assess(suffix=tail + bytes(corrupt))["provenance"]["verified"])
            self.assertEqual(assess(suffix=tail + b"\xa5")["whole_capture_integrity"]["status"],
                             "issues_detected")
            wrong_session = assess(session_bytes=make_session("D2QRSTUVWXYZABCD"))
            self.assertIn("session_firmware_id_mismatch", wrong_session["provenance"]["issues"])
            shared_chunk = [{"offset": 0, "length": len(session + zero + sample + stats + tail)}]
            ambiguous = assess(changes={"receive_chunks": shared_chunk})
            self.assertIn("ambiguous_receive_chunk_boundaries",
                          ambiguous["measurement_integrity"]["issues"])

    def test_offline_replay_matches_synthetic_startup_sample(self) -> None:
        firmware_id = TEST_FIRMWARE_ID
        session = make_session(firmware_id)
        sample = make_sample(
            0,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID | 0x80,
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "replay.bin"
            path.write_bytes(session + sample)
            report = replay(path)
        self.assertEqual(report["sample_count"], 1)
        self.assertEqual(report["status_mismatches"], 0)
        self.assertEqual(report["validity_mismatches"], 0)
        self.assertEqual(report["maximum_frequency_error_rad_s"], 0.0)

    def test_offline_replay_acquires_on_analytic_fixed_step_signal(self) -> None:
        frames = [make_session(TEST_FIRMWARE_ID)]
        flags = (
            FLAG_ATTEMPTED
            | FLAG_ZERO_VALID
            | FLAG_MEASUREMENT_VALID
            | 0x80
        )
        for index in range(300):
            theta = math.radians(20.0) * math.cos(5.5 * index * 0.005)
            payload = (
                struct.pack("<II", index, index)
                + (index * 5000).to_bytes(6, "little")
                + struct.pack("<HffffBB", 2048, theta, 0.0, 0.0, 0.0,
                              flags, 0)
            )
            frames.append(encode_frame(FRAME_SAMPLE, payload))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "analytic_replay.bin"
            path.write_bytes(b"".join(frames))
            report = replay(path)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["first_acquisition_sample"], 172)
        self.assertEqual(report["status_mismatches"], 0)
        self.assertGreater(report["validity_mismatches"], 0)

    def test_manifest_integrity_detects_binary_modification(self) -> None:
        firmware_id = TEST_FIRMWARE_ID
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = make_manifest(directory, firmware_id)
            self.assertTrue(inspect_build_manifest(path)["valid"])
            (directory / "firmware.bin").write_bytes(b"modified")
            info = inspect_build_manifest(path)
            self.assertFalse(info["valid"])
            self.assertIn("manifest_bin_sha256_mismatch", info["issues"])


if __name__ == "__main__":
    unittest.main()
