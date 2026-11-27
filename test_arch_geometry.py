import copy
import io
import json
import math
import unittest
from collections import Counter
from unittest.mock import patch

from arch_geometry import arch_grid, prepare_arch, validate_arch_options
from deepseek_bridge import request_options


def arch_fixture():
    def arc(radius, center=0):
        return [[center - radius * math.cos(i * math.pi / 32), radius * math.sin(i * math.pi / 32)] for i in range(33)]
    arcs = {"front_outer": arc(5), "front_inner": arc(3), "rear_inner": arc(2, 1)}
    feet = [[[-5, 0], [-3, 0], [-1, 4], [-5, 4], [-5, 0]],
            [[3, 0], [5, 0], [5, 4], [3, 4], [3, 0]]]
    return arcs, feet


def options_fixture():
    return {"options": [{"name": "Interpretation", "rationale": "Preserves the traced boundaries",
                          "assumptions": ["Hidden rear exterior inferred"],
                          "rear_thickness": value, "transition": value} for value in (0.8, 1, 1.2)]}


class ArchTests(unittest.TestCase):
    def setUp(self):
        self.arcs, self.feet = arch_fixture()
        self.arch = prepare_arch(self.arcs, self.feet, 0.001)
        self.options = validate_arch_options(options_fixture())

    def test_preserves_front_band_and_rear_opening(self):
        for option in self.options:
            vertices, faces = arch_grid(self.arch, option, 0.001)
            n, width = 33, 66
            self.assertEqual(len(vertices), 9 * width)
            self.assertTrue(faces)
            for i in range(n):
                self.assertAlmostEqual(vertices[i][0], self.arcs["front_outer"][i][0])
                self.assertAlmostEqual(vertices[i][2], self.arcs["front_outer"][i][1])
                front_inner = vertices[width - 1 - i]
                rear_inner = vertices[8 * width + width - 1 - i]
                self.assertAlmostEqual(front_inner[0], self.arcs["front_inner"][i][0])
                self.assertAlmostEqual(front_inner[2], self.arcs["front_inner"][i][1])
                self.assertAlmostEqual(rear_inner[0], self.arcs["rear_inner"][i][0])
                self.assertAlmostEqual(rear_inner[2], self.arcs["rear_inner"][i][1])

    def test_unequal_foot_sides_remain_straight_for_all_alternatives(self):
        for option in self.options:
            vertices, _ = arch_grid(self.arch, option, 0.001)
            for row in range(9):
                base, depth = row * 66, row / 8
                self.assertAlmostEqual(vertices[base][0], -5)
                self.assertAlmostEqual(vertices[base + 65][0], -3 + 2 * depth)
                self.assertAlmostEqual(vertices[base + 32][0], 5)
                self.assertAlmostEqual(vertices[base + 33][0], 3)
                self.assertAlmostEqual(vertices[base][1], 4 * depth)

    def test_closed_manifold_shell_with_consistent_face_orientation(self):
        for option in self.options:
            vertices, faces = arch_grid(self.arch, option, 0.001)
            edges, directions = Counter(), Counter()
            for face in faces:
                for a, b in zip(face, face[1:] + face[:1]):
                    edges[tuple(sorted((a, b)))] += 1
                    directions[(a, b)] += 1
            self.assertEqual(set(edges.values()), {2})
            for a, b in directions:
                self.assertEqual(directions[(a, b)], directions[(b, a)])
            volume = 0
            for face in faces:
                a, b, c = [vertices[i] for i in face]
                cross = [b[1] * c[2] - b[2] * c[1], b[2] * c[0] - b[0] * c[2], b[0] * c[1] - b[1] * c[0]]
                volume += sum(a[k] * cross[k] for k in range(3)) / 6
            self.assertGreater(abs(volume), 1)

    def test_three_distinct_geometries(self):
        grids = [arch_grid(self.arch, option, 0.001)[0] for option in self.options]
        self.assertNotEqual(grids[0], grids[1])
        self.assertNotEqual(grids[1], grids[2])

    def test_reversed_arcs_are_oriented_consistently(self):
        reversed_arcs = {name: list(reversed(p)) for name, p in self.arcs.items()}
        self.assertEqual(prepare_arch(reversed_arcs, list(reversed(self.feet)), 0.001), self.arch)

    def test_mismatched_plan_scale_or_origin_rejected(self):
        feet = copy.deepcopy(self.feet)
        feet[0] = [[x + 1, y] for x, y in feet[0]]
        with self.assertRaisesRegex(ValueError, "endpoints do not match"):
            prepare_arch(self.arcs, feet, 0.001)

    def test_stepped_foot_plan_not_silently_approximated(self):
        feet = copy.deepcopy(self.feet)
        feet[0].insert(2, [-4, 2])
        with self.assertRaisesRegex(ValueError, "four-sided"):
            prepare_arch(self.arcs, feet, 0.001)

    def test_invalid_parameters_rejected(self):
        for value in (0.1, 2, True, float("nan"), "python"):
            data = options_fixture()
            data["options"][0]["rear_thickness"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_arch_options(data)

    def test_duplicate_arch_alternatives_rejected(self):
        data = options_fixture()
        data["options"][1] = copy.deepcopy(data["options"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_arch_options(data)

    def test_crossed_band_rejected_before_rhino(self):
        arch = copy.deepcopy(self.arch)
        arch["arcs"]["front_inner"][16][1] = 8
        with self.assertRaisesRegex(ValueError, "crosses itself"):
            arch_grid(arch, self.options[1], 0.001)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_arch_api_uses_fixed_boundaries_and_parameter_schema(self, urlopen):
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(options_fixture())}}]}).encode())
        result = request_options("key", {"arch": self.arch, "coordinate_limit": 20}, "preserve opening", 0.001)
        self.assertEqual(len(result), 3)
        body = json.loads(urlopen.call_args.args[0].data)
        self.assertIn("front_inner", body["messages"][0]["content"])
        self.assertIn("rear_thickness", body["messages"][0]["content"])
        evidence = json.loads(body["messages"][1]["content"])
        self.assertEqual(evidence["drawing"]["arch"], self.arch)

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_classified_guide_comparison_preserved_in_option(self, urlopen):
        response = options_fixture()
        for option in response["options"]:
            option["guide_assessment"] = "The curved edge is qualitative evidence; the section orientation is not established."
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(response)}}]}).encode())
        guide = {"view": "unknown", "purpose": "Unknown", "relationship": "Detached historical figure", "curves": []}
        result = request_options("key", {"arch": self.arch, "groups": [guide]}, "do not force a straight edge", 0.001)
        self.assertIn("qualitative", result[0]["guide_assessment"])
        request = json.loads(urlopen.call_args.args[0].data)
        self.assertIn("oblique", request["messages"][0]["content"])

    @patch("deepseek_bridge.urllib.request.urlopen")
    def test_missing_guide_assessment_rejected(self, urlopen):
        urlopen.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(options_fixture())}}]}).encode())
        with self.assertRaisesRegex(ValueError, "comparison with the supplied guide"):
            request_options("key", {"arch": self.arch, "groups": [{"purpose": "Section"}]}, "notes", 0.001)


if __name__ == "__main__":
    unittest.main()
