import math
import unittest

from run_validation import EstimatorOutput, compare_outputs, wrapped_phase_difference_deg


class WrappedPhaseDifferenceTests(unittest.TestCase):
    def test_difference_crosses_zero_using_short_arc(self):
        error = wrapped_phase_difference_deg(0.01, 2.0 * math.pi - 0.01)
        self.assertAlmostEqual(error, math.degrees(0.02), places=12)


class ComparisonMetricTests(unittest.TestCase):
    def test_exact_outputs_pass_and_preserve_preacquisition_samples(self):
        outputs = [
            EstimatorOutput(False, 0.0, 0.0, 0.0, 0.0),
            EstimatorOutput(False, 0.0, 0.0, 0.0, 0.0),
            EstimatorOutput(True, 1.0, 5.5, 0.2, 0.0),
        ]
        metrics = compare_outputs(outputs, outputs, [0.0, 0.005, 0.01])
        self.assertEqual(metrics["validity_mismatches"], 0)
        self.assertEqual(metrics["reference_first_valid_sample"], 2)
        self.assertEqual(metrics["preacquisition_samples"], 2)
        self.assertTrue(metrics["preacquisition_outputs_match"])
        self.assertTrue(metrics["candidate_tolerances_pass"])

    def test_validity_mismatch_fails_candidate_gate(self):
        reference = [
            EstimatorOutput(False, 0.0, 0.0, 0.0, 0.0),
            EstimatorOutput(True, 0.2, 5.5, 0.2, 0.0),
        ]
        estimate = [
            EstimatorOutput(True, 0.0, 0.0, 0.0, 0.0),
            EstimatorOutput(True, 0.2, 5.5, 0.2, 0.0),
        ]
        metrics = compare_outputs(reference, estimate, [0.0, 0.005])
        self.assertEqual(metrics["validity_mismatches"], 1)
        self.assertFalse(metrics["candidate_tolerances_pass"])


if __name__ == "__main__":
    unittest.main()
