import math
import tempfile
import unittest
from pathlib import Path

from harness import (
    AdaptivePLL,
    MAX_AMPLITUDE_RAD,
    SAMPLE_TIME_S,
    validate_time_grid,
    wrapped_phase_difference_deg,
)


def sine_samples(amplitude_rad: float, omega_rad_s: float, count: int) -> list[float]:
    return [
        amplitude_rad * math.cos(omega_rad_s * index * SAMPLE_TIME_S)
        for index in range(count)
    ]


class AdaptivePLLReferenceTests(unittest.TestCase):
    def test_reset_repeats_the_same_state_sequence(self) -> None:
        samples = sine_samples(math.radians(20.0), 5.5, 900)
        pll = AdaptivePLL()
        first = [pll.step(sample) for sample in samples]
        pll.reset()
        second = [pll.step(sample) for sample in samples]
        self.assertEqual(first, second)

    def test_low_amplitude_never_acquires_and_outputs_zero(self) -> None:
        pll = AdaptivePLL()
        estimates = [
            pll.step(sample)
            for sample in sine_samples(math.radians(0.5), 5.5, 1200)
        ]
        self.assertFalse(any(estimate.valid for estimate in estimates))
        self.assertTrue(
            all(
                estimate.phi_rad == 0.0
                and estimate.omega_rad_s == 0.0
                and estimate.amplitude_rad == 0.0
                and estimate.acquisition_elapsed_s == 0.0
                for estimate in estimates
            )
        )

    def test_out_of_range_frequencies_do_not_acquire(self) -> None:
        for omega in (1.0, 13.0):
            with self.subTest(omega_rad_s=omega):
                pll = AdaptivePLL()
                estimates = [
                    pll.step(sample)
                    for sample in sine_samples(math.radians(20.0), omega, 2400)
                ]
                self.assertFalse(any(estimate.valid for estimate in estimates))

    def test_amplitude_is_limited_to_pi_radians(self) -> None:
        pll = AdaptivePLL()
        estimates = [
            pll.step(sample)
            for sample in sine_samples(4.0, 5.5, 600)
        ]
        acquired = next(estimate for estimate in estimates if estimate.valid)
        self.assertEqual(acquired.amplitude_rad, MAX_AMPLITUDE_RAD)
        self.assertTrue(
            all(estimate.amplitude_rad <= MAX_AMPLITUDE_RAD for estimate in estimates)
        )

    def test_frequency_output_remains_within_configured_bounds(self) -> None:
        pll = AdaptivePLL()
        estimates = [
            pll.step(sample)
            for sample in sine_samples(math.radians(20.0), 5.5, 1200)
        ]
        valid = [estimate for estimate in estimates if estimate.valid]
        self.assertTrue(valid)
        self.assertTrue(all(2.0 <= estimate.omega_rad_s <= 12.0 for estimate in valid))

    def test_wrapped_phase_difference_uses_shortest_arc(self) -> None:
        difference = wrapped_phase_difference_deg(
            math.radians(-179.0), math.radians(179.0)
        )
        self.assertAlmostEqual(difference, 2.0, places=12)

    def test_nonfinite_input_is_rejected_before_state_advances(self) -> None:
        pll = AdaptivePLL()
        pll.step(0.1)
        count_before = pll.sample_count
        with self.assertRaisesRegex(ValueError, "chart defines no such policy"):
            pll.step(math.nan)
        self.assertEqual(pll.sample_count, count_before)

    def test_missing_sample_or_stale_timestamp_is_rejected_by_harness(self) -> None:
        with self.assertRaisesRegex(ValueError, "off the fixed 5 ms grid"):
            validate_time_grid((0.0, SAMPLE_TIME_S, 3.0 * SAMPLE_TIME_S))

    def test_time_grid_accepts_recorded_uniform_samples(self) -> None:
        validate_time_grid(tuple(index * SAMPLE_TIME_S for index in range(4)))

    def test_missing_csv_columns_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.csv"
            path.write_text("Time_s,Theta_rad\n0,0.1\n", encoding="utf-8")
            from harness import load_samples

            with self.assertRaisesRegex(ValueError, "missing required columns"):
                load_samples(path)


if __name__ == "__main__":
    unittest.main()
