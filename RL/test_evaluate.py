"""Regression tests for the fixed-loop evaluator's start-line accounting."""

import unittest
from unittest.mock import Mock

from evaluate import LAP_M, measure_episode


def telemetry(progress_m, reason=None):
    return {
        "progress_m": progress_m,
        "fwd_speed_kmh": 0.0,
        "lateral_offset_m": 0.0,
        "is_off_track": reason == "off track",
        "termination_reason": reason,
        "collision_count": None,
    }


class LapMeasurementTests(unittest.TestCase):
    def measure(self, readings):
        env = Mock(mode="sim")
        env.reset.return_value = (None, telemetry(0.0))
        env.step.side_effect = [(None, 0.0, False, False, reading) for reading in readings]
        agent = Mock()
        agent.select_action.return_value = ([0.0, 0.0, 0.0], None, None)
        return measure_episode(env, agent, use_demo_governor=False)

    def test_rolling_back_across_start_is_not_a_lap(self):
        result = self.measure([telemetry(LAP_M - 1.0), telemetry(LAP_M - 1.0, "stuck")])
        self.assertEqual(result["outcome"], "stuck")
        self.assertEqual(result["distance_m"], -1.0)

    def test_forward_crossing_completes_the_lap(self):
        result = self.measure([telemetry(LAP_M / 3), telemetry(LAP_M * 2 / 3), telemetry(0.1)])
        self.assertEqual(result["outcome"], "lap complete")
        self.assertGreaterEqual(result["distance_m"], LAP_M)

    def test_lane_departure_at_finish_does_not_count_as_completion(self):
        result = self.measure([telemetry(LAP_M / 3), telemetry(LAP_M * 2 / 3), telemetry(0.1, "off track")])
        self.assertEqual(result["outcome"], "off track")
        self.assertEqual(result["lane_departures"], 1)


if __name__ == "__main__":
    unittest.main()
