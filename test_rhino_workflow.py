import importlib.util
import os
import sys
import types
import unittest
from unittest.mock import Mock, patch


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.rs = Mock()
        self.rs.IsObject.return_value = True
        self.rs.AllObjects.return_value = []
        self.rs.MessageBox.return_value = 6
        self.doc = Mock()
        self.doc.ModelAbsoluteTolerance = 0.001
        self.doc.BeginUndoRecord.return_value = 1
        fake_modules = {"Rhino": types.SimpleNamespace(), "rhinoscriptsyntax": self.rs,
                        "scriptcontext": types.SimpleNamespace(doc=self.doc),
                        "System": types.SimpleNamespace(Guid=types.SimpleNamespace(Empty="empty"))}
        self.old_path = list(sys.path)
        self.modules = patch.dict(sys.modules, fake_modules)
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.old_path))
        spec = importlib.util.spec_from_file_location("modeler_under_test", "rhino_ai_modeler.py")
        self.modeler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.modeler)
        self.key = patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only"})
        self.key.start()
        self.addCleanup(self.key.stop)
        self.options = [{"name": "Option %s" % i, "rationale": "Interpretation", "assumptions": [],
                         "sections": [{"x": x, "points": [[0, 0], [1, 0], [0, 1]]} for x in (0, 1, 2)]}
                        for i in range(3)]
        self.reference = (0, 1, None)

    def test_select_keeps_one_removes_other_previews_and_labels(self):
        self.rs.GetString.side_effect = ["General", "notes", "Option2", "Keep"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options), \
             patch.object(self.modeler, "previews", return_value=(["solid1", "solid2", "solid3"], ["label"], 10)):
            self.modeler.main()
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertCountEqual(deleted, ["solid1", "solid3", "label"])
        self.rs.MoveObject.assert_called_once_with("solid2", -10)
        self.doc.EndUndoRecord.assert_called_once_with(1)

    def test_discarding_revisions_preserves_previously_chosen_object(self):
        self.rs.GetString.side_effect = ["General", "notes", "Option1", "Revise", "new depth", "DiscardAll"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options) as request, \
             patch.object(self.modeler, "previews", side_effect=[
                 (["kept", "old2", "old3"], ["oldlabel"], 10),
                 (["new1", "new2", "new3"], ["newlabel"], 10)]):
            self.modeler.main()
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertNotIn("kept", deleted)
        self.assertCountEqual(deleted, ["old2", "old3", "oldlabel", "new1", "new2", "new3", "newlabel"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[4], self.options[0])

    def test_failed_revision_request_preserves_chosen_object_and_prints_error(self):
        self.rs.GetString.side_effect = ["General", "notes", "Option1", "Revise", "new depth"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", side_effect=[self.options, ValueError("Rejected response")]), \
             patch.object(self.modeler, "previews", return_value=(["kept", "old2", "old3"], [], 10)), \
             patch.object(self.modeler, "progress") as progress:
            self.modeler.main()
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertNotIn("kept", deleted)
        self.assertTrue(any("Modeling stopped: Rejected response" in c.args[0] for c in progress.call_args_list))

    def test_partial_construction_failure_cleans_up_and_identifies_option(self):
        self.rs.AddTextDot.return_value = "label1"
        with patch.object(self.modeler, "build_option", side_effect=["solid1", ValueError("Cannot cap")]):
            with self.assertRaisesRegex(ValueError, "Option 2.*Cannot cap.*removed"):
                self.modeler.previews(self.options, self.reference, 0.001)
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertCountEqual(deleted, ["solid1", "label1"])

    def test_arch_builder_is_used_instead_of_general_loft(self):
        arch = {"arcs": {"front_outer": [[-5, 0], [5, 0]]}}
        options = [{"name": "A", "rear_thickness": 1, "transition": 1}] * 3
        self.rs.AddTextDot.return_value = None
        with patch.object(self.modeler, "build_arch", side_effect=["a", "b", "c"]) as build, \
             patch.object(self.modeler, "build_option") as general:
            objects, labels, _ = self.modeler.previews(options, self.reference, 0.001, arch)
        self.assertEqual(objects, ["a", "b", "c"])
        self.assertEqual(labels, [])
        self.assertEqual(build.call_count, 3)
        general.assert_not_called()

    def test_declined_larger_adjustment_removes_only_review_copies(self):
        import rhino_arch
        from test_arch_geometry import arch_fixture
        from tracing_fit import fit_tracing

        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.12
        arch = fit_tracing(arcs, feet, 0.001)
        self.rs.MessageBox.return_value = 7
        self.rs.AddPolyline.side_effect = ["copy0", "copy1"]
        self.doc.Objects.AddCurve.side_effect = ["copy2", "copy3", "copy4"]
        self.rs.AddTextDot.return_value = None
        with patch.object(rhino_arch, "rs", self.rs), patch.object(rhino_arch, "sc", types.SimpleNamespace(doc=self.doc)), \
             patch.object(rhino_arch, "_curve", return_value=Mock()), patch.object(rhino_arch, "profile_data", return_value={}):
            self.assertFalse(rhino_arch.review_tracing(arch, (0, 1, 1), (0, 1, 1)))
        self.assertCountEqual([c.args[0] for c in self.rs.DeleteObject.call_args_list], ["copy%s" % i for i in range(5)])
        self.rs.GetString.assert_not_called()

    def test_accepted_review_preserves_interpreted_curves_on_separate_layer(self):
        import rhino_arch
        from test_arch_geometry import arch_fixture
        from tracing_fit import fit_tracing

        arcs, feet = arch_fixture()
        feet[0][1][1] = 0.02
        arch = fit_tracing(arcs, feet, 0.001)
        self.rs.GetString.return_value = "Use"
        self.rs.AddPolyline.side_effect = ["copy0", "copy1"]
        self.doc.Objects.AddCurve.side_effect = ["copy2", "copy3", "copy4"]
        self.rs.AddTextDot.return_value = None
        with patch.object(rhino_arch, "rs", self.rs), patch.object(rhino_arch, "sc", types.SimpleNamespace(doc=self.doc)), \
             patch.object(rhino_arch, "_curve", return_value=Mock()), patch.object(rhino_arch, "profile_data", return_value={}):
            self.assertTrue(rhino_arch.review_tracing(arch, (0, 1, 1), (0, 1, 1)))
        self.assertTrue(arch["tracing"]["approved"])
        self.assertEqual(self.doc.Objects.AddCurve.call_count, 3)
        self.rs.AddCurve.assert_not_called()
        self.rs.DeleteObject.assert_not_called()
        self.assertEqual(self.rs.ObjectLayer.call_count, 5)
        self.assertIn("curve_set", arch)

    def test_section_uses_approved_input_layer(self):
        arch = {"curve_set": "approved123", "tracing": {"approved": True}}
        self.rs.GetObjects.side_effect = [["plan"], ["elevation"], ["section"]]
        self.rs.GetString.side_effect = ["Yes", "Section", "Oblique cut", "No"]
        self.rs.AddLayer.return_value = "AI Inputs approved123"
        sampled = [{"closed": False, "points": [[1, 0], [2, 2]]}]
        with patch.object(self.modeler, "frame", return_value=self.reference), \
             patch.object(self.modeler, "sample_curves", return_value=sampled), \
             patch.object(self.modeler, "collect_arch", return_value=arch):
            drawing, _ = self.modeler.collect_drawing(0.001, True)
        self.assertEqual(drawing["groups"][-1]["purpose"], "Section")
        self.rs.ObjectLayer.assert_called_once_with("section", "AI Inputs approved123")
        self.assertEqual(arch["curve_set"], "approved123")
        self.rs.DeleteObject.assert_not_called()

    def test_fragmented_arch_is_rejected_before_document_insertion(self):
        import rhino_arch
        fragmented = Mock()
        fragmented.Faces.Count = 2336
        with patch.object(rhino_arch, "build_smooth_arch", return_value=fragmented):
            with self.assertRaisesRegex(ValueError, "exactly six surfaces"):
                rhino_arch.build_arch({"name": "arch"}, {}, self.reference, 0, 0.001)
        self.doc.Objects.AddBrep.assert_not_called()
        self.rs.DeleteObject.assert_not_called()

    def test_missing_approved_curve_set_has_actionable_error(self):
        import rhino_arch
        with self.assertRaisesRegex(ValueError, "Approved curve-set setup is incomplete"):
            rhino_arch.input_layer({"tracing": {"approved": True}})
        self.rs.DeleteObject.assert_not_called()

    def test_historical_labels_are_separate_reference_positions(self):
        import rhino_arch

        class ScalarPoint(float):
            def DistanceTo(self, other):
                return abs(self - other)

        curve = Mock(PointAtStart=ScalarPoint(0), PointAtEnd=ScalarPoint(10),
                     Domain=types.SimpleNamespace(T0=0, T1=10))
        curve.ClosestPoint.side_effect = lambda picked: (True, float(picked))
        curve.PointAt.side_effect = ScalarPoint
        curve.GetLength.side_effect = lambda interval=None: interval[1] if interval else 10
        self.rs.coercecurve.return_value.DuplicateCurve.return_value = curve
        self.rs.GetString.return_value = "Yes"
        self.rs.GetPoint.side_effect = [ScalarPoint(i) for i in (2, 4, 6, 8)] * 3
        arch = {}
        rhino = types.SimpleNamespace(Geometry=types.SimpleNamespace(Interval=lambda a, b: (a, b)))
        with patch.object(rhino_arch, "Rhino", rhino):
            self.assertTrue(rhino_arch.collect_references(arch, {role: role for role in ("front_outer", "front_inner", "rear_inner")}, (0, 1, 1)))
        for positions in arch["historical_references"].values():
            self.assertEqual([p["label"] for p in positions], ["Beginning", "11", "12", "13", "14", "End"])
            self.assertEqual([p["fraction"] for p in positions], [0, 0.2, 0.4, 0.6, 0.8, 1])
        self.rs.DeleteObject.assert_not_called()

    def test_loading_replaces_a_cached_old_arch_helper(self):
        sys.modules["rhino_arch"] = types.SimpleNamespace(build_arch="old triangular builder")
        spec = importlib.util.spec_from_file_location("fresh_modeler_test", "rhino_ai_modeler.py")
        modeler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modeler)
        self.assertTrue(callable(modeler.build_arch))
        self.assertEqual(os.path.abspath(sys.modules["rhino_arch"].__file__), os.path.abspath("rhino_arch.py"))
        self.assertIn("smooth-reference", modeler.TOOL_VERSION)

    def test_keep_all_three_then_finish_preserves_objects_and_labels(self):
        self.rs.GetString.side_effect = ["General", "notes", "KeepAllThree", "Finish"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options), \
             patch.object(self.modeler, "previews", return_value=(["a", "b", "c"], ["la", "lb", "lc"], 10)):
            self.modeler.main()
        self.rs.DeleteObject.assert_not_called()
        self.rs.MoveObject.assert_not_called()
        self.assertEqual(self.rs.TextDotText.call_count, 3)

    def test_revising_one_keeps_other_alternatives_and_previous_version(self):
        self.rs.GetString.side_effect = ["General", "notes", "KeepAllThree", "Option2", "Revise", "new depth", "Option3", "Keep"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options) as request, \
             patch.object(self.modeler, "previews", side_effect=[
                 (["a", "b", "c"], ["la", "lb", "lc"], 10),
                 (["r1", "r2", "r3"], ["lr1", "lr2", "lr3"], 10)]) as previews:
            self.modeler.main()
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertCountEqual(deleted, ["r1", "r2", "lr1", "lr2"])
        self.assertEqual(request.call_args.args[4], self.options[1])
        self.assertEqual(previews.call_args.args[1][0], 30)
        self.rs.MoveObject.assert_not_called()
        self.rs.SetUserText.assert_any_call("r3", "AI parent object", "b")
        self.rs.SetUserText.assert_any_call("b", "AI status", "Previous version retained")

    def test_single_option_revision_retains_previous_version(self):
        self.rs.GetString.side_effect = ["General", "notes", "Option1", "Revise", "new depth", "Option2", "Keep"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options), \
             patch.object(self.modeler, "previews", side_effect=[
                 (["original", "b", "c"], [], 10), (["r1", "accepted", "r3"], [], 10)]):
            self.modeler.main()
        deleted = [call.args[0] for call in self.rs.DeleteObject.call_args_list]
        self.assertCountEqual(deleted, ["b", "c", "r1", "r3"])
        self.rs.SetUserText.assert_any_call("accepted", "AI parent object", "original")

    def test_discard_revision_batch_keeps_all_saved_alternatives(self):
        self.rs.GetString.side_effect = ["General", "notes", "KeepAllThree", "Option1", "Revise", "notes", "DiscardAll"]
        with patch.object(self.modeler, "collect_drawing", return_value=({"coordinate_limit": 20}, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options), \
             patch.object(self.modeler, "previews", side_effect=[
                 (["a", "b", "c"], ["la", "lb", "lc"], 10), (["r1", "r2", "r3"], ["lr"], 10)]):
            self.modeler.main()
        self.assertCountEqual([c.args[0] for c in self.rs.DeleteObject.call_args_list], ["r1", "r2", "r3", "lr"])

    def test_new_run_places_smooth_batch_after_existing_saved_objects(self):
        self.rs.AllObjects.return_value = ["previous"]
        self.rs.GetUserText.return_value = "2"
        self.rs.BoundingBox.return_value = [0, 40]
        self.rs.GetString.side_effect = ["General", "notes", "Option1", "Keep"]
        drawing = {"coordinate_limit": 20, "groups": [{"curves": [{"points": [[0, 0], [2, 0]]}]}]}
        with patch.object(self.modeler, "collect_drawing", return_value=(drawing, self.reference)), \
             patch.object(self.modeler, "request_options", return_value=self.options), \
             patch.object(self.modeler, "previews", return_value=(["new", "b", "c"], [], 10)) as previews:
            self.modeler.main()
        self.assertAlmostEqual(previews.call_args.args[1][0], 40.8)
        self.rs.MoveObject.assert_not_called()
        self.assertNotIn("previous", [c.args[0] for c in self.rs.DeleteObject.call_args_list])
        self.rs.SetUserText.assert_any_call("new", "AI batch", "3")


if __name__ == "__main__":
    unittest.main()
