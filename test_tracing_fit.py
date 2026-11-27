import copy
import io
import json
import unittest
from unittest.mock import patch

from arch_geometry import arch_grid
from deepseek_bridge import request_options
from test_arch_geometry import arch_fixture, options_fixture
from tracing_fit import fit_tracing


class TracingTests(unittest.TestCase):
    def test_small_edge_tilt_is_fitted_and_originals_preserved(self):
        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.02
        feet[0][2][1] = 4.02
        original = copy.deepcopy((arcs, feet))
        result = fit_tracing(arcs, feet, 0.001)
        self.assertEqual((arcs, feet), original)
        self.assertFalse(result["tracing"]["requires_approval"])
        self.assertTrue(result["tracing"]["changes"])
        for outline in result["tracing"]["adjusted_feet"]:
            self.assertAlmostEqual(outline[0][1], outline[1][1])
            self.assertAlmostEqual(outline[2][1], outline[3][1])
        self.assertEqual(result["feet"][0]["front"][:2], [-5, -3])
        self.assertEqual(result["feet"][0]["rear"][:2], [-5, -1])
        arch_grid(result, {"rear_thickness": 1, "transition": 1}, 0.001)

    def test_larger_changes_require_approval(self):
        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.12
        result = fit_tracing(arcs, feet, 0.001)
        self.assertTrue(result["tracing"]["requires_approval"])

    def test_adjustable_limits(self):
        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.12
        result = fit_tracing(arcs, feet, 0.001, percent=3, angle_degrees=5)
        self.assertFalse(result["tracing"]["requires_approval"])

    def test_small_arc_endpoint_mismatch_registered(self):
        arcs, feet = arch_fixture()
        arcs["rear_inner"][0][0] += 0.03
        original = copy.deepcopy(arcs)
        result = fit_tracing(arcs, feet, 0.001)
        self.assertAlmostEqual(result["arcs"]["rear_inner"][0][0], -1)
        self.assertEqual(arcs, original)
        self.assertFalse(result["tracing"]["requires_approval"])

    def test_gross_registration_error_rejected(self):
        arcs, feet = arch_fixture()
        arcs["rear_inner"][0][0] += 2
        with self.assertRaisesRegex(ValueError, "more than 10%"):
            fit_tracing(arcs, feet, 0.001)

    def test_crossed_outline_rejected(self):
        arcs, feet = arch_fixture()
        feet[0] = [feet[0][0], feet[0][2], feet[0][1], feet[0][3], feet[0][0]]
        with self.assertRaisesRegex(ValueError, "crosses itself"):
            fit_tracing(arcs, feet, 0.001)

    def test_stepped_outline_rejected(self):
        arcs, feet = arch_fixture()
        feet[0].insert(2, [-4, 2])
        with self.assertRaisesRegex(ValueError, "four corners"):
            fit_tracing(arcs, feet, 0.001)

    def test_unchanged_inputs_need_no_adjustment(self):
        result = fit_tracing(*arch_fixture(), 0.001)
        self.assertEqual(result["tracing"]["changes"], [])

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_ai_receives_originals_and_assesses_correction(self, urlopen):
        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.02
        arch = fit_tracing(arcs, feet, 0.001)
        response = options_fixture()
        response["adjustment_review"] = {"decision": "accept", "explanation": "Slight tilt corrected; slanted side retained."}
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(response)}}]}).encode())
        self.assertEqual(len(request_options("key", {"arch": arch}, "keep the skew", 0.001)), 3)
        body = json.loads(urlopen.call_args.args[0].data)
        evidence = json.loads(body["messages"][1]["content"])
        self.assertEqual(evidence["drawing"]["arch"]["tracing"]["originals"]["feet"], feet)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_ai_rejection_is_visible_and_not_retried(self, urlopen):
        response = {"adjustment_review": {"decision": "reject", "explanation": "Notes require a tilted rear edge."}}
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(response)}}]}).encode())
        with self.assertRaisesRegex(RuntimeError, "Notes require"):
            request_options("key", {"arch": fit_tracing(*arch_fixture(), 0.001)}, "notes", 0.001,
                            confirm_correction=lambda error: True)
        self.assertEqual(urlopen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
