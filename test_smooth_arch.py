import importlib.util
import math
import sys
import types
import unittest
from unittest.mock import Mock, patch

from arch_geometry import arch_grid, prepare_arch
from test_arch_geometry import arch_fixture, options_fixture


class Point:
    def __init__(self, x, y, z):
        self.values = (x, y, z)

    def __add__(self, other):
        return Point(*(a + b for a, b in zip(self.values, other.values)))

    def __mul__(self, value):
        return Point(*(a * value for a in self.values))

    def DistanceTo(self, other):
        return math.dist(self.values, other.values)


class SmoothTests(unittest.TestCase):
    def setUp(self):
        self.geometry = types.SimpleNamespace(
            Vector3d=types.SimpleNamespace(CrossProduct=lambda u, v: Point(0, 0, 1)),
            Brep=Mock(), BrepSolidOrientation=types.SimpleNamespace(Inward="inward"),
            LoftType=types.SimpleNamespace(Normal="normal", Straight="straight"),
            Point3d=types.SimpleNamespace(Unset=None))
        with patch.dict(sys.modules, {"Rhino": types.SimpleNamespace(Geometry=self.geometry)}):
            spec = importlib.util.spec_from_file_location("smooth_under_test", "smooth_arch.py")
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        self.arch = prepare_arch(*arch_fixture(), 0.001)
        self.option = options_fixture()["options"][1]
        self.reference = (Point(0, 0, 0), Point(1, 0, 0), Point(0, 1, 0))

    def test_builds_six_surfaces_and_joins_without_mesh_conversion(self):
        solid = Mock(IsValid=True, IsSolid=True, SolidOrientation="outward")
        solid.Faces.Count = 6
        self.geometry.Brep.JoinBreps.return_value = [solid]
        patches = [Mock() for _ in range(6)]
        with patch.object(self.module, "_curve", return_value=Mock()) as curve, \
             patch.object(self.module, "_loft", side_effect=patches) as loft, \
             patch.object(self.module, "_edge", return_value=Mock()) as edge:
            result = self.module.build_smooth_arch(self.option, self.arch, self.reference, 10, 0.001)
        self.assertIs(result, solid)
        self.assertEqual(curve.call_count, 18)
        self.assertEqual(loft.call_count, 6)
        self.assertEqual(edge.call_count, 8)
        self.assertTrue(all(call.kwargs.get("straight") for call in loft.call_args_list[2:]))
        self.geometry.Brep.JoinBreps.assert_called_once_with(patches, 0.001)
        self.geometry.Brep.CreateFromMesh.assert_not_called()
        solid.Flip.assert_not_called()

    def test_join_failure_reports_failure_without_triangular_substitute(self):
        self.geometry.Brep.JoinBreps.return_value = []
        with patch.object(self.module, "_curve", return_value=Mock()), \
             patch.object(self.module, "_loft", return_value=Mock()), \
             patch.object(self.module, "_edge", return_value=Mock()):
            with self.assertRaisesRegex(ValueError, "No triangular substitute"):
                self.module.build_smooth_arch(self.option, self.arch, self.reference, 0, 0.001)
        self.geometry.Brep.CreateFromMesh.assert_not_called()

    def test_reversed_surface_edge_is_reoriented_for_matching(self):
        start, end = Point(0, 0, 0), Point(1, 0, 0)
        edge = Mock(PointAtStart=end, PointAtEnd=start)
        brep = types.SimpleNamespace(Edges=[edge])
        result = self.module._edge(brep, start, end, 0.001)
        self.assertIs(result, edge.DuplicateCurve.return_value)
        result.Reverse.assert_called_once()

    def test_missing_surface_boundary_rejected(self):
        with self.assertRaisesRegex(ValueError, "boundary did not match"):
            self.module._edge(types.SimpleNamespace(Edges=[]), Point(0, 0, 0), Point(1, 0, 0), 0.001)

    def test_multiface_loft_rejected_instead_of_fragmented_geometry(self):
        patch_brep = Mock(IsValid=True)
        patch_brep.Faces.Count = 2
        self.geometry.Brep.CreateFromLoft.return_value = [patch_brep]
        with self.assertRaisesRegex(ValueError, "single clean arch surface"):
            self.module._loft([Mock(), Mock()])

    def test_original_control_structure_preserved_when_approved_samples_match(self):
        points = [Point(0, 0, 0), Point(1, 0, 0)]
        preferred = Mock(PointAtStart=points[0], PointAtEnd=points[1])
        preferred.ClosestPoint.side_effect = [(True, 0), (True, 1)]
        preferred.PointAt.side_effect = lambda parameter: points[parameter]
        self.assertIs(self.module._curve(points, 0.001, preferred), preferred)
        preferred.Reverse.assert_not_called()
        preferred.Rebuild.assert_not_called()

    def test_six_point_smooth_fit_is_used_when_within_tolerance(self):
        p = Point(0, 0, 0)
        curve = Mock(IsValid=True)
        rebuilt = Mock(IsValid=True)
        curve.Rebuild.return_value = rebuilt
        curve.PointAtNormalizedLength.return_value = p
        rebuilt.ClosestPoint.return_value = (True, 0)
        rebuilt.PointAt.return_value = p
        self.geometry.Arc = Mock(return_value=types.SimpleNamespace(IsValid=False))
        self.geometry.Curve = types.SimpleNamespace(CreateInterpolatedCurve=Mock(return_value=curve))
        self.geometry.CurveKnotStyle = types.SimpleNamespace(Uniform="uniform")
        with patch.object(self.module, "_matches", return_value=True):
            result = self.module._curve([p] * 4, 0.001)
        self.assertIs(result, rebuilt)
        curve.Rebuild.assert_called_once_with(6, 3, True)

    def test_inferred_height_remains_flexible(self):
        heights = []
        for option in options_fixture()["options"]:
            vertices, _ = arch_grid(self.arch, option, 0.001)
            self.assertAlmostEqual(vertices[16][2], 5)
            heights.append(vertices[8 * 66 + 16][2])
        self.assertEqual(len(set(heights)), 3)


if __name__ == "__main__":
    unittest.main()
