import copy
import io
import json
import math
import unittest
import urllib.error
from unittest.mock import patch

from deepseek_bridge import request_options, validate_options


def fixture():
    options = []
    for radius in (1, 1.2, 1.4):
        polygon = [[radius * math.cos(i * math.pi / 4), radius * math.sin(i * math.pi / 4)] for i in range(8)]
        options.append({"name": "Option", "rationale": "Drawing interpretation", "assumptions": ["Assumed depth"],
                        "sections": [{"x": x, "points": copy.deepcopy(polygon)} for x in (0, 1, 2)]})
    return {"options": options}


class ValidationTests(unittest.TestCase):
    def test_accepts_three_valid_distinct_options(self):
        self.assertEqual(len(validate_options(fixture(), 20, 0.001)), 3)

    def test_rejects_missing_options(self):
        with self.assertRaises(ValueError):
            validate_options({"options": []}, 20, 0.001)

    def test_rejects_duplicate_options(self):
        data = fixture()
        data["options"][1] = copy.deepcopy(data["options"][0])
        with self.assertRaises(ValueError):
            validate_options(data, 20, 0.001)

    def test_rejects_bad_coordinates(self):
        for value in (True, float("nan"), float("inf"), 999, "code"):
            data = fixture()
            data["options"][0]["sections"][0]["points"][0][0] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_options(data, 20, 0.001)

    def test_accepts_simple_sections_and_preserves_corners(self):
        data = fixture()
        square = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
        triangle = [[-1, -1], [1, -1], [0, 1]]
        data["options"][0]["sections"][0]["points"] = square
        data["options"][0]["sections"][1]["points"] = triangle
        result = validate_options(data, 20, 0.001)[0]
        self.assertEqual({len(s["points"]) for s in result["sections"]}, {8})
        for p in square:
            self.assertIn(p, result["sections"][0]["points"])
        for p in triangle:
            self.assertIn(p, result["sections"][1]["points"])

    def test_reports_option_section_and_actual_count(self):
        data = fixture()
        data["options"][1]["sections"][2]["points"] = [[0, 0], [1, 1]]
        with self.assertRaisesRegex(ValueError, "Option 2, section 3.*received 2"):
            validate_options(data, 20, 0.001)

    def test_rejects_repeated_x(self):
        data = fixture()
        data["options"][0]["sections"][1]["x"] = 0
        with self.assertRaises(ValueError):
            validate_options(data, 20, 0.001)

    def test_rejects_self_crossing_section(self):
        data = fixture()
        points = data["options"][0]["sections"][0]["points"]
        points[1], points[4] = points[4], points[1]
        with self.assertRaises(ValueError):
            validate_options(data, 20, 0.001)

    def test_rejects_reversed_winding(self):
        data = fixture()
        data["options"][0]["sections"][0]["points"].reverse()
        with self.assertRaises(ValueError):
            validate_options(data, 20, 0.001)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_api_request_and_revision_context(self, urlopen):
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(fixture())}}]}).encode())
        selected = fixture()["options"][0]
        self.assertEqual(len(request_options("test-secret", {"coordinate_limit": 20}, "revise depth", 0.001, selected)), 3)
        request = urlopen.call_args.args[0]
        body = json.loads(request.data)
        evidence = json.loads(body["messages"][1]["content"])
        self.assertEqual(evidence["selected_option"], selected)
        self.assertNotIn("test-secret", request.data.decode())

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_truncated_response(self, urlopen):
        urlopen.return_value = io.BytesIO(b'{"choices":[{"finish_reason":"length"}]}')
        with self.assertRaisesRegex(ValueError, "did not finish"):
            request_options("key", {"coordinate_limit": 20}, "notes", 0.001)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_auth_error_is_understandable(self, urlopen):
        urlopen.side_effect = urllib.error.HTTPError("api", 401, "Unauthorized", {}, None)
        with self.assertRaisesRegex(RuntimeError, "rejected the API key"):
            request_options("key", {"coordinate_limit": 20}, "notes", 0.001)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_one_consented_correction(self, urlopen):
        def envelope(payload):
            return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps(payload)}}]}).encode())
        urlopen.side_effect = [envelope({"options": []}), envelope(fixture())]
        confirm, progress = unittest.mock.Mock(return_value=True), unittest.mock.Mock()
        result = request_options("key", {"coordinate_limit": 20}, "notes", 0.001,
                                 confirm_correction=confirm, progress=progress)
        self.assertEqual(len(result), 3)
        self.assertEqual(urlopen.call_count, 2)
        confirm.assert_called_once()
        self.assertGreaterEqual(progress.call_count, 4)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_declining_correction_does_not_charge_again(self, urlopen):
        urlopen.return_value = io.BytesIO(b'{"choices":[{"finish_reason":"length"}]}')
        with self.assertRaises(ValueError):
            request_options("key", {"coordinate_limit": 20}, "notes", 0.001,
                            confirm_correction=lambda error: False)
        self.assertEqual(urlopen.call_count, 1)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_corrections_stop_after_one_attempt(self, urlopen):
        urlopen.side_effect = [io.BytesIO(b'{"choices":[{"finish_reason":"length"}]}') for _ in range(2)]
        with self.assertRaises(ValueError):
            request_options("key", {"coordinate_limit": 20}, "notes", 0.001,
                            confirm_correction=lambda error: True)
        self.assertEqual(urlopen.call_count, 2)


if __name__ == "__main__":
    unittest.main()
