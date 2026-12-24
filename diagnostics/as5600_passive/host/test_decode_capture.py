import struct
import io
import hashlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from capture_serial import _capture_stream, capture
from decode_capture import (
    ANGLE_MISSING,
    CLASSIFICATIONS,
    FRAME_SAMPLE,
    FRAME_SESSION,
    FRAME_STATS,
    FLAG_ATTEMPTED,
    FLAG_MEASUREMENT_VALID,
    FLAG_ZERO_VALID,
    RAW_MISSING,
    SAMPLE,
    SESSION,
    STATS,
    decode_bytes,
    decode_file,
    encode_frame,
)
from provenance import firmware_build_id, sha256_file


def identity_for(seed):
    identity = {"identity_format": "D1", "test_seed": seed}
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return identity, firmware_build_id(canonical), hashlib.sha256(canonical).hexdigest()


EXPECTED_BUILD_ID = identity_for("expected")[1]
OTHER_BUILD_ID = identity_for("other")[1]

def sample_frame(schedule, attempt, scheduled, start, end, tx_enqueue, flags, kind=0):
    payload = SAMPLE.pack(
        schedule,
        attempt,
        scheduled,
        start,
        end,
        tx_enqueue,
        1200 if flags & FLAG_ATTEMPTED else RAW_MISSING,
        1000 if flags & FLAG_ZERO_VALID else 0,
        flags,
        kind,
        17_578_125 if flags & FLAG_MEASUREMENT_VALID else ANGLE_MISSING,
    )
    return encode_frame(FRAME_SAMPLE, payload)


def session_frame(build_id=EXPECTED_BUILD_ID):
    payload = SESSION.pack(
        5000, 1000, 115200, 0x00303D5B, 1000, 1, 0x36,
        build_id.encode("ascii"),
    )
    return encode_frame(FRAME_SESSION, payload)


def zero_frame(index=1):
    return encode_frame(FRAME_SAMPLE, SAMPLE.pack(
        index, index, 5000 * index, 5000 * index + 1, 5000 * index + 2,
        5000 * index + 3, 1000, 1000,
        FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID, 6, 0,
    ))


class FakeSerial:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.now = 0
        self.sent = []

    def clock(self):
        return self.now

    @property
    def in_waiting(self):
        return len(self.chunks[0][1]) if self.chunks and self.chunks[0][0] <= self.now else 0

    def read(self, size):
        self.now += 1_000_000
        if self.chunks and self.chunks[0][0] <= self.now:
            return self.chunks.pop(0)[1]
        return b""

    def write(self, data):
        self.sent.append((self.now, data))
        return len(data)

    def open(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def run_capture(chunks, *, zero=True, seconds=0.01, session_timeout=0.02,
                zero_timeout=0.02, completion_timeout=0.005, manifest=None):
    connection = FakeSerial([(int(t * 1e9), data) for t, data in chunks])
    output = io.BytesIO()
    result = _capture_stream(
        connection, output, seconds, EXPECTED_BUILD_ID,
        manifest or {"valid": True, "firmware_build_id": EXPECTED_BUILD_ID},
        zero, session_timeout, zero_timeout, completion_timeout, connection.clock,
    )
    return result, output.getvalue(), connection


def write_test_manifest(directory, identity_seed="expected"):
    elf_path = directory / "test.elf"
    bin_path = directory / "test.bin"
    elf_path.write_bytes(b"synthetic elf")
    bin_path.write_bytes(b"synthetic bin")
    manifest_path = directory / "firmware.build-manifest.json"
    identity, build_id, fingerprint = identity_for(identity_seed)
    manifest = {
        "manifest_version": 1,
        "firmware_build_id": build_id,
        "build_identity_inputs": identity,
        "identity_fingerprint_sha256": fingerprint,
        "artifacts": {
            "elf": {"file": elf_path.name, "sha256": sha256_file(elf_path)},
            "bin": {"file": bin_path.name, "sha256": sha256_file(bin_path)},
        },
    }
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )
    return manifest_path, bin_path


def write_capture_sidecar(raw_path, raw_bytes, manifest_path=None, expected_id=EXPECTED_BUILD_ID):
    metadata = {
        "expected_firmware_id": expected_id,
        "raw_capture_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "build_manifest_path": (
            str(manifest_path.resolve()) if manifest_path is not None else None
        ),
        "build_manifest_sha256": (
            sha256_file(manifest_path) if manifest_path is not None else None
        ),
        "build_manifest_firmware_id": (
            EXPECTED_BUILD_ID if manifest_path is not None else None
        ),
        "build_manifest_valid_at_capture": manifest_path is not None,
    }
    raw_path.with_suffix(raw_path.suffix + ".capture.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )


class SessionCaptureTests(unittest.TestCase):
    def test_capture_writes_sidecar_and_raw_on_success_and_timeout(self):
        for success in (True, False):
            with self.subTest(success=success), tempfile.TemporaryDirectory() as temp_dir:
                directory = Path(temp_dir)
                manifest_path, _ = write_test_manifest(directory)
                chunks = [(1_000_000, session_frame()), (3_000_000, zero_frame())] if success else [(1_000_000, b"unframed")]
                fake = FakeSerial(chunks)
                module = types.SimpleNamespace(Serial=lambda **kwargs: fake, __version__="fake")
                output = directory / "capture.bin"
                with patch.dict(sys.modules, {"serial": module}), patch(
                    "capture_serial._capture_stream",
                    side_effect=lambda *args: _capture_stream(*args, clock=fake.clock),
                ):
                    status = capture("FAKE", output, 0.01, True, EXPECTED_BUILD_ID,
                                     manifest_path, 0.02, 0.02, 0.005)
                raw = output.read_bytes()
                sidecar = json.loads(output.with_suffix(".bin.capture.json").read_text(encoding="utf-8"))
                self.assertEqual(raw, b"".join(chunk for _, chunk in chunks))
                self.assertEqual(sidecar["raw_capture_sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(sidecar["capture_metadata_version"], 3)
                self.assertEqual(status, 0 if success else 2)
                self.assertEqual(sidecar["provenance_status"], "pending_decode" if success else "unverified")
                self.assertFalse(fake.dtr)
                self.assertFalse(fake.rts)
                report = decode_file(output, directory / "derived.csv", directory / "report.json")
                self.assertEqual(report["provenance"]["verified"], success)

    def test_split_session_pre_samples_and_confirmed_zero(self):
        pre = sample_frame(0, 0, 0, 1, 2, 3, FLAG_ATTEMPTED, kind=4)
        session = session_frame()
        zero = zero_frame()
        measurement = sample_frame(2, 2, 10000, 10001, 10002, 10003,
                                   FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        chunks = [(0.001, pre + session[:9]), (0.002, session[9:]),
                  (0.004, zero), (0.006, measurement)]
        result, raw, connection = run_capture(chunks)
        self.assertEqual(raw, b"".join(chunk for _, chunk in chunks))
        self.assertEqual(result["session_acquisition"], "matched")
        self.assertEqual(result["zero_confirmation"], "confirmed")
        self.assertEqual(connection.sent[0][1], b"ZERO")
        self.assertEqual(result["measurement_start_offset"], len(pre + session + zero))
        self.assertEqual(raw[result["measurement_start_offset"]:result["measurement_end_offset"]], measurement)
        self.assertGreaterEqual(result["measurement_start_monotonic_ns"],
                                result["zero_confirmation_monotonic_ns"])
        self.assertGreaterEqual(result["actual_measurement_duration_s"], 0.01)
        self.assertEqual(result["boundary_completion"], "frame_boundary")

    def test_bad_crc_and_timeout_never_send_zero(self):
        corrupt = bytearray(session_frame())
        corrupt[-1] ^= 1
        result, raw, connection = run_capture([(0.001, bytes(corrupt))])
        self.assertEqual(raw, bytes(corrupt))
        self.assertEqual(result["session_acquisition"], "session_timeout")
        self.assertEqual(result["measurement_status"], "not_started")
        self.assertEqual(connection.sent, [])

    def test_mismatch_and_invalid_manifest_do_not_send_zero(self):
        for frame, manifest in [
            (session_frame(OTHER_BUILD_ID), {"valid": True, "firmware_build_id": EXPECTED_BUILD_ID}),
            (session_frame(), {"valid": False, "firmware_build_id": EXPECTED_BUILD_ID}),
        ]:
            with self.subTest(frame=frame, manifest=manifest):
                result, raw, connection = run_capture([(0.001, frame)], manifest=manifest)
                self.assertEqual(raw, frame)
                self.assertEqual(result["session_acquisition"], "session_identity_or_manifest_mismatch")
                self.assertEqual(connection.sent, [])

    def test_zero_timeout_and_stale_zero_cannot_start_measurement(self):
        data = session_frame() + zero_frame()
        result, raw, connection = run_capture([(0.001, data)])
        self.assertEqual(raw, data)
        self.assertEqual(connection.sent[0][1], b"ZERO")
        self.assertEqual(result["zero_confirmation"], "zero_timeout")
        self.assertIsNone(result["measurement_start_offset"])

    def test_invalid_zero_confirmation_is_rejected(self):
        invalid = sample_frame(1, 1, 5000, 5001, 5002, 5003,
                               FLAG_ATTEMPTED | FLAG_ZERO_VALID, kind=6)
        result, _, _ = run_capture([(0.001, session_frame()), (0.003, invalid)])
        self.assertEqual(result["zero_confirmation"], "zero_timeout")

    def test_unexpected_session_restart_interrupts_measurement(self):
        chunks = [(0.001, session_frame()), (0.003, zero_frame()),
                  (0.005, session_frame())]
        result, raw, _ = run_capture(chunks)
        self.assertEqual(raw, b"".join(chunk for _, chunk in chunks))
        self.assertEqual(result["measurement_status"], "interrupted")
        self.assertEqual(result["failure_reason"], "unexpected_session_restart")
        self.assertEqual(len(result["session_events"]), 2)
        self.assertEqual(result["measurement_end_offset"],
                         result["session_events"][1]["frame_offset"])

    def test_bounded_frame_completion_and_partial_boundary(self):
        frame = sample_frame(2, 2, 10000, 10001, 10002, 10003,
                             FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        prefix = [(0.001, session_frame()), (0.003, zero_frame())]
        chunks = prefix + [(0.012, frame[:13]), (0.015, frame[13:])]
        result, raw, _ = run_capture(chunks)
        self.assertEqual(raw, b"".join(chunk for _, chunk in chunks))
        self.assertEqual(result["boundary_completion"], "frame_boundary")
        self.assertEqual(result["measurement_end_offset"], len(raw))
        result, raw, _ = run_capture(prefix + [(0.012, frame[:13])])
        self.assertEqual(result["boundary_completion"], "partial_frame_timeout")
        self.assertEqual(raw[result["measurement_end_offset"]:], frame[:13])

    def test_no_zero_mode_starts_after_session(self):
        session = session_frame()
        result, _, connection = run_capture([(0.001, session)], zero=False)
        self.assertEqual(result["measurement_start_offset"], len(session))
        self.assertEqual(result["zero_confirmation"], "not_requested")
        self.assertEqual(connection.sent, [])

    def test_measurement_starts_after_entire_confirmation_chunk(self):
        extra = sample_frame(2, 2, 10000, 10001, 10002, 10003,
                             FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        chunks = [(0.001, session_frame()), (0.003, zero_frame() + extra[:10]),
                  (0.004, extra[10:])]
        result, raw, _ = run_capture(chunks)
        self.assertEqual(result["measurement_start_offset"], len(raw))
        self.assertEqual(result["measurement_start_monotonic_ns"], 4_000_000)

    def test_capture_metadata_v3_report_and_reset_verification(self):
        for restart in (False, True):
            with self.subTest(restart=restart), tempfile.TemporaryDirectory() as temp_dir:
                directory = Path(temp_dir)
                manifest_path, _ = write_test_manifest(directory)
                sample = sample_frame(2, 2, 10000, 10001, 10002, 10003,
                                      FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
                chunks = [(0.001, session_frame()), (0.003, zero_frame()),
                          (0.005, sample)]
                if restart:
                    chunks.append((0.006, session_frame()))
                result, raw, _ = run_capture(chunks)
                raw_path = directory / "capture.bin"
                raw_path.write_bytes(raw)
                write_capture_sidecar(raw_path, raw, manifest_path)
                sidecar = raw_path.with_suffix(".bin.capture.json")
                metadata = json.loads(sidecar.read_text(encoding="utf-8"))
                metadata.update(result)
                metadata["capture_metadata_version"] = 3
                sidecar.write_text(json.dumps(metadata), encoding="utf-8")
                report = decode_file(raw_path, directory / "derived.csv", directory / "report.json")
                self.assertEqual(report["provenance"]["verified"], not restart)
                self.assertEqual(report["measurement_integrity"]["sample_records"], 1)
                if restart:
                    self.assertIn("capture_failed_or_session_transition", report["provenance"]["issues"])
                    self.assertEqual(report["measurement_integrity"]["status"], "capture_interrupted")
                self.assertEqual(raw_path.read_bytes(), raw)
                self.assertIn("capture_phase", (directory / "derived.csv").read_text(encoding="utf-8"))

    def test_partial_tail_is_outside_measurement_integrity(self):
        sample = sample_frame(2, 2, 10000, 10001, 10002, 10003,
                              FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        result, raw, _ = run_capture([(0.001, session_frame()), (0.003, zero_frame()),
                                      (0.012, sample[:13])])
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            manifest_path, _ = write_test_manifest(directory)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw)
            write_capture_sidecar(raw_path, raw, manifest_path)
            sidecar = raw_path.with_suffix(".bin.capture.json")
            metadata = json.loads(sidecar.read_text(encoding="utf-8"))
            metadata.update(result)
            metadata["capture_metadata_version"] = 3
            sidecar.write_text(json.dumps(metadata), encoding="utf-8")
            report = decode_file(raw_path, directory / "derived.csv", directory / "report.json")
            self.assertEqual(report["measurement_integrity"]["issues"], [])
            self.assertEqual(report["measurement_integrity"]["boundary_bytes"], 13)
            self.assertIn("truncated_frame", [issue["kind"] for issue in report["issues"]])


class DecodeCaptureTests(unittest.TestCase):
    def test_build_identifier_is_versioned_and_repeatable(self):
        first = firmware_build_id(b"canonical build identity")
        second = firmware_build_id(b"canonical build identity")
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)
        self.assertTrue(first.startswith("D1"))

    def test_valid_frame_and_timestamp_rollover(self):
        data = b"".join([
            sample_frame(0xFFFFFFFE, 0xFFFFFFFE, 0xFFFFFF00,
                        0xFFFFFF10, 0xFFFFFF20, 0xFFFFFF22,
                        FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
            sample_frame(0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFF0,
                        0xFFFFFFF5, 0xFFFFFFFA, 0xFFFFFFFC,
                        FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
            sample_frame(0, 0, 0x00001378, 0x00001380, 0x00001390, 0x00001392,
                        FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
        ])
        rows, report = decode_bytes(data)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2]["scheduled_time_us_unwrapped"], 0x100001378)
        self.assertEqual(report["schedule_sequence_gaps"], 0)
        self.assertEqual(report["issues"], [])

    def test_host_receipt_clock_is_attached_separately(self):
        capture = sample_frame(
            0, 0, 0, 2, 3, 4,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID,
        )
        chunks = [
            {"offset": 0, "length": 10, "host_rx_monotonic_ns": 1000},
            {"offset": 10, "length": len(capture) - 10,
             "host_rx_monotonic_ns": 2000},
        ]
        rows, report = decode_bytes(capture, chunks)
        self.assertEqual(rows[0]["host_rx_monotonic_ns"], 2000)
        self.assertEqual(rows[0]["read_start_time_us_unwrapped"], 2)
        self.assertIn("host monotonic", report["host_receive_timestamps"])

    def test_missing_duplicate_and_out_of_order_sequences_are_reported(self):
        data = b"".join([
            sample_frame(10, 20, 50000, 50001, 50002, 50003,
                         FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
            sample_frame(12, 22, 60000, 60001, 60002, 60003,
                         FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
            sample_frame(12, 22, 60000, 60001, 60002, 60003,
                         FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
            sample_frame(11, 21, 55000, 55001, 55002, 55003,
                         FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID),
        ])
        rows, report = decode_bytes(data)
        self.assertEqual(report["schedule_sequence_gaps"], 1)
        self.assertEqual(report["attempt_sequence_gaps"], 1)
        self.assertEqual(report["duplicate_sequences"], 1)
        self.assertEqual(report["out_of_order_sequences"], 1)
        self.assertIn("schedule_duplicate", rows[2]["sequence_status"])
        self.assertIn("schedule_out_of_order", rows[3]["sequence_status"])

    def test_corrupt_and_truncated_frames_are_preserved_as_issues(self):
        valid = sample_frame(1, 1, 5000, 5001, 5002, 5003,
                             FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID)
        corrupt = bytearray(valid)
        corrupt[10] ^= 0x01
        rows, report = decode_bytes(bytes(corrupt) + valid[:-3])
        self.assertEqual(rows, [])
        self.assertEqual([issue["kind"] for issue in report["issues"]],
                         ["crc_error", "resynchronized", "truncated_frame"])

    def test_invalid_measurement_and_missed_slot_are_not_filled(self):
        data = sample_frame(3, 0xFFFFFFFF, 15000, 0, 0, 15010,
                            FLAG_ZERO_VALID, kind=5)
        rows, report = decode_bytes(data)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["measurement_valid"])
        self.assertEqual(rows[0]["raw_count"], "")
        self.assertEqual(rows[0]["angle_deg"], "")
        self.assertEqual(rows[0]["classification"], CLASSIFICATIONS[5])
        self.assertEqual(report["issues"], [])

    def test_frame_encoder_crc_is_stable(self):
        payload = struct.pack("<I", 0x12345678)
        frame = encode_frame(0x7F, payload)
        self.assertEqual(frame[:6], b"\xA5\x5A\x01\x7F\x04\x00")
        self.assertEqual(len(frame), 12)

    def test_c_compatible_sample_frame_known_vector(self):
        frame = bytes.fromhex(
            "a55a010222000100000002000000881300008c13000090130000"
            "92130000d204b004070087d6120042f1"
        )
        rows, report = decode_bytes(frame)
        self.assertEqual(report["issues"], [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schedule_index"], 1)
        self.assertEqual(rows[0]["attempt_index"], 2)
        self.assertEqual(rows[0]["raw_count"], 1234)
        self.assertEqual(rows[0]["zero_raw_count"], 1200)
        self.assertEqual(rows[0]["angle_microdegrees"], 1234567)

    def test_session_and_stats_metadata_decode_repeatably(self):
        session_payload = SESSION.pack(
            5000, 1000, 115200, 0x00303D5B, 1000, 1, 0x36,
            b"AS5600-1D2B-DEV1",
        )
        stats_payload = STATS.pack(200, 199, 1, 2, 3, 114, 0, 500, 7600)
        capture = (encode_frame(FRAME_SESSION, session_payload) +
                   encode_frame(FRAME_STATS, stats_payload))
        first = decode_bytes(capture)
        second = decode_bytes(capture)
        self.assertEqual(first, second)
        self.assertEqual(first[1]["session_records"][0]["zero_valid"], True)
        self.assertEqual(first[1]["session_records"][0]["baud_rate"], 115200)
        self.assertEqual(first[1]["stats_records"][0]["uart_dropped_bytes"], 114)
        self.assertEqual(first[1]["stats_records"][0]["uart_errors"], 0)
        self.assertEqual(first[1]["stats_records"][0]["tx_completed_bytes"], 7600)

    def test_session_frame_resets_sequence_and_timestamp_tracking(self):
        session_payload = SESSION.pack(
            5000, 1000, 115200, 0x00303D5B, 0, 0, 0x36,
            b"AS5600-1D2B-DEV1",
        )
        session = encode_frame(FRAME_SESSION, session_payload)
        sample = sample_frame(
            0, 0, 5000, 5001, 5002, 5003,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID,
        )
        rows, report = decode_bytes(session + sample + session + sample)
        self.assertEqual([row["session_index"] for row in rows], [0, 1])
        self.assertEqual(
            [row["sequence_status"] for row in rows],
            ["schedule_first;attempt_first", "schedule_first;attempt_first"],
        )
        self.assertEqual(len(report["session_records"]), 2)

    def test_decode_writes_derived_files_without_changing_raw_capture(self):
        session_payload = SESSION.pack(
            5000, 1000, 115200, 0x00303D5B, 0, 0, 0x36,
            b"AS5600-1D2B-DEV1",
        )
        sample = sample_frame(
            0, 0, 5000, 5002, 5004, 5005,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID,
        )
        raw_bytes = encode_frame(FRAME_SESSION, session_payload) + sample
        with tempfile.TemporaryDirectory() as temp_dir:
            raw_path = Path(temp_dir) / "capture.bin"
            csv_path = Path(temp_dir) / "derived.csv"
            report_path = Path(temp_dir) / "report.json"
            raw_path.write_bytes(raw_bytes)
            report = decode_file(raw_path, csv_path, report_path)
            self.assertEqual(raw_path.read_bytes(), raw_bytes)
            self.assertTrue(csv_path.exists())
            self.assertEqual(
                json.loads(report_path.read_text(encoding="utf-8")), report
            )
            self.assertEqual(report["issues"], [])

    def test_matching_capture_firmware_and_manifest_is_verified(self):
        raw_bytes = session_frame() + sample_frame(
            0, 0, 5000, 5001, 5002, 5003,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertTrue(report["provenance"]["verified"])
            self.assertEqual(
                report["provenance"]["expected_firmware_id"], EXPECTED_BUILD_ID
            )
            self.assertEqual(
                report["provenance"]["observed_session_firmware_id"],
                EXPECTED_BUILD_ID,
            )
            self.assertEqual(
                report["provenance"]["raw_capture_sha256"],
                hashlib.sha256(raw_bytes).hexdigest(),
            )

    def test_mismatched_session_firmware_id_is_unverified(self):
        raw_bytes = session_frame(OTHER_BUILD_ID)
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertFalse(report["provenance"]["verified"])
            self.assertIn(
                "session_firmware_id_mismatch",
                report["provenance"]["issues"],
            )

    def test_missing_session_metadata_is_unverified(self):
        raw_bytes = sample_frame(
            0, 0, 5000, 5001, 5002, 5003,
            FLAG_ATTEMPTED | FLAG_ZERO_VALID | FLAG_MEASUREMENT_VALID,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertIn(
                "missing_session_metadata", report["provenance"]["issues"]
            )
            self.assertFalse(report["provenance"]["verified"])

    def test_missing_and_inconsistent_manifests_are_unverified(self):
        raw_bytes = session_frame()
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            write_capture_sidecar(raw_path, raw_bytes)
            report = decode_file(
                raw_path, directory / "missing.csv", directory / "missing.json"
            )
            self.assertIn(
                "missing_build_manifest", report["provenance"]["issues"]
            )
            self.assertFalse(report["provenance"]["verified"])

        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, bin_path = write_test_manifest(directory)
            bin_path.write_bytes(b"modified after manifest")
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertIn(
                "manifest_bin_sha256_mismatch",
                report["provenance"]["issues"],
            )
            self.assertFalse(report["provenance"]["verified"])

    def test_inconsistent_build_identity_is_unverified(self):
        raw_bytes = session_frame()
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["identity_fingerprint_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertIn(
                "manifest_identity_fingerprint_mismatch",
                report["provenance"]["issues"],
            )
            self.assertFalse(report["provenance"]["verified"])

        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["firmware_build_id"] = OTHER_BUILD_ID
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertIn(
                "manifest_firmware_id_identity_mismatch",
                report["provenance"]["issues"],
            )
            self.assertFalse(report["provenance"]["verified"])

    def test_raw_capture_hash_mismatch_preserves_raw_bytes(self):
        raw_bytes = session_frame()
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            raw_path = directory / "capture.bin"
            raw_path.write_bytes(raw_bytes)
            manifest_path, _ = write_test_manifest(directory)
            write_capture_sidecar(raw_path, raw_bytes, manifest_path)
            sidecar_path = raw_path.with_suffix(".bin.capture.json")
            metadata = json.loads(sidecar_path.read_text(encoding="utf-8"))
            metadata["raw_capture_sha256"] = "0" * 64
            sidecar_path.write_text(json.dumps(metadata), encoding="utf-8")

            report = decode_file(
                raw_path, directory / "derived.csv", directory / "report.json"
            )
            self.assertIn(
                "raw_capture_sha256_mismatch", report["provenance"]["issues"]
            )
            self.assertFalse(report["provenance"]["verified"])
            self.assertEqual(raw_path.read_bytes(), raw_bytes)


if __name__ == "__main__":
    unittest.main()
