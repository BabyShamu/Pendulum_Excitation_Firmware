import struct
import io
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from capture_serial import _copy_serial_stream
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

EXPECTED_BUILD_ID = "D1ABCDEFGHIJKLMN"
OTHER_BUILD_ID = "D1QRSTUVWXYZABCD"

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


def write_test_manifest(directory, build_id=EXPECTED_BUILD_ID):
    elf_path = directory / "test.elf"
    bin_path = directory / "test.bin"
    elf_path.write_bytes(b"synthetic elf")
    bin_path.write_bytes(b"synthetic bin")
    manifest_path = directory / "firmware.build-manifest.json"
    manifest = {
        "manifest_version": 1,
        "firmware_build_id": build_id,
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


class DecodeCaptureTests(unittest.TestCase):
    def test_build_identifier_is_versioned_and_repeatable(self):
        first = firmware_build_id(b"canonical build identity")
        second = firmware_build_id(b"canonical build identity")
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)
        self.assertTrue(first.startswith("D1"))

    def test_capture_copy_preserves_bytes_and_records_host_chunks(self):
        class FakeSerial:
            def __init__(self):
                self.pending = [b"\xA5\x5A\x01", b"\x02\x00"]

            @property
            def in_waiting(self):
                return len(self.pending[0]) if self.pending else 0

            def read(self, size):
                return self.pending.pop(0) if self.pending else b""

            def write(self, data):
                self.sent = data
                return len(data)

        output = io.BytesIO()
        connection = FakeSerial()
        count, first_ns, last_ns, chunks, zero_sent = _copy_serial_stream(
            connection, output, 0.002, True
        )
        self.assertEqual(output.getvalue(), b"\xA5\x5A\x01\x02\x00")
        self.assertEqual(count, 5)
        self.assertGreater(first_ns, 0)
        self.assertGreaterEqual(last_ns, first_ns)
        self.assertEqual([chunk["offset"] for chunk in chunks], [0, 3])
        self.assertTrue(zero_sent)
        self.assertEqual(connection.sent, b"ZERO")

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
