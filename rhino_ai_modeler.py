#! python 3
import json
import os
import sys

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc

import importlib.util

TOOL_VERSION = "2026.11.27-smooth-reference-3"
TOOL_FOLDER = os.path.dirname(os.path.abspath(__file__))
for module_name in ("deepseek_bridge", "arch_geometry", "tracing_fit", "smooth_arch", "rhino_arch"):
    module_path = os.path.join(TOOL_FOLDER, module_name + ".py")
    if not os.path.isfile(module_path):
        raise RuntimeError("Missing tool file: " + module_name + ".py. Keep all six runtime files together.")
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
from deepseek_bridge import request_options
from rhino_arch import build_arch, collect_arch, input_layer


class Cancelled(Exception):
    pass


def point(prompt):
    value = rs.GetPoint(prompt)
    if value is None:
        raise Cancelled()
    return value


def frame(label):
    origin = point(label + ": pick the shared reference origin")
    horizontal = point(label + ": click RIGHT along the drawing's width, in its flat plane")
    direction = "BACK along plan depth Y" if label in ("Plan", "Guide Plan") else "UP along drawn height Z"
    vertical = point(label + ": click " + direction + " in the drawing plane, NOT Rhino world Z")
    u = horizontal - origin
    v = vertical - origin
    if not u.Unitize():
        raise ValueError("The horizontal reference must differ from the origin.")
    v = v - u * (v * u)
    if not v.Unitize():
        raise ValueError("Reference directions must not be parallel.")
    return origin, u, v


def sample_curves(ids, reference, tolerance):
    origin, u, v = reference
    normal = Rhino.Geometry.Vector3d.CrossProduct(u, v)
    curves = []
    for object_id in ids:
        points = rs.DivideCurve(object_id, 32, create_points=False)
        if not points:
            raise ValueError("A selected curve could not be sampled.")
        if any(abs((p - origin) * normal) > tolerance * 10 for p in points):
            raise ValueError("Selected view curves are not planar in their reference frame.")
        curves.append({"closed": bool(rs.IsCurveClosed(object_id)),
                       "points": [[round((p - origin) * u, 6), round((p - origin) * v, 6)] for p in points]})
    return curves


def collect_drawing(tolerance, arch_mode=False):
    groups, plan_frame, used = [], None, set()
    view_ids, view_frames = {}, {}
    for label in ("Plan", "Elevation"):
        ids = rs.GetObjects("Select traced " + label.lower() + " curves", rs.filter.curve, preselect=False)
        if not ids:
            raise Cancelled()
        if used.intersection(ids):
            raise ValueError("Use separate curve selections for plan and elevation.")
        used.update(ids)
        reference = frame(label)
        view_ids[label], view_frames[label] = ids, reference
        if label == "Plan":
            plan_frame = reference
        groups.append({"view": label.lower(), "curves": sample_curves(ids, reference, tolerance)})
    arch = None
    if arch_mode:
        progress("Identify the three elevation arcs and two foot plans. Existing curves will not be moved.")
        arch = collect_arch(view_ids["Plan"], view_ids["Elevation"],
                            view_frames["Plan"], view_frames["Elevation"], tolerance)
        if arch is None:
            raise Cancelled()
        input_layer(arch)
    while True:
        add = rs.GetString("Add an additional guide group?", "No", ["Yes", "No"])
        if add is None:
            raise Cancelled()
        if add == "No":
            break
        ids = rs.GetObjects("Select additional traced guidelines", rs.filter.curve, preselect=False)
        if not ids:
            raise Cancelled()
        if used.intersection(ids):
            raise ValueError("A curve was already assigned to a view.")
        used.update(ids)
        kind = rs.GetString("What does this guide represent?", "Unknown",
                            ["Plan", "Elevation", "Section", "DevelopedFace", "OtherView", "Unknown"])
        if kind is None:
            raise Cancelled()
        relationship = rs.GetString("Describe guide location/orientation, or leave Unknown (e.g. detached historical figure)", "Unknown")
        if relationship is None:
            raise Cancelled()
        reference = frame("Guide " + kind)
        groups.append({"view": kind.lower(), "purpose": kind, "relationship": relationship,
                       "comparison": "Qualitative evidence until projection/cut mapping is established",
                       "curves": sample_curves(ids, reference, tolerance)})
        if arch is not None:
            layer = input_layer(arch)
            for object_id in ids:
                if not rs.ObjectLayer(object_id, layer):
                    raise ValueError("Rhino could not organize the section/guide curves. Their geometry is unchanged.")
                rs.ObjectColor(object_id, (40, 150, 185))
    extent = max(abs(value) for group in groups for curve in group["curves"]
                 for p in curve["points"] for value in p)
    if extent <= tolerance * 10:
        raise ValueError("The drawing is too small for the document tolerance.")
    drawing = {"units": str(sc.doc.ModelUnitSystem), "groups": groups, "coordinate_limit": extent * 3}
    if arch is not None:
        drawing["arch"] = arch
    return drawing, plan_frame


def remove(ids):
    for object_id in ids:
        if rs.IsObject(object_id):
            rs.DeleteObject(object_id)


def build_option(option, reference, offset, tolerance):
    origin, u, v = reference
    w = Rhino.Geometry.Vector3d.CrossProduct(u, v)
    curves, surfaces = [], []
    try:
        for section in option["sections"]:
            points = [origin + u * (section["x"] + offset) + v * y + w * z
                      for y, z in section["points"]]
            curve = rs.AddPolyline(points + [points[0]])
            if not curve:
                raise ValueError("Rhino could not create a cross section.")
            curves.append(curve)
        surfaces = rs.AddLoftSrf(curves, loft_type=2) or []
        if not surfaces:
            raise ValueError("Rhino could not loft this interpretation.")
        if len(surfaces) > 1:
            joined = rs.JoinSurfaces(surfaces, delete_input=False)
            if not joined:
                raise ValueError("Rhino could not join the loft surfaces.")
            remove(surfaces)
            surfaces = [joined]
        if not rs.CapPlanarHoles(surfaces[0]) or not rs.IsPolysurfaceClosed(surfaces[0]):
            raise ValueError("The interpretation did not form a closed solid.")
        brep = rs.coercebrep(surfaces[0])
        if brep is None or not brep.IsValid or not brep.IsSolid:
            raise ValueError("Rhino rejected the generated solid.")
        rs.ObjectName(surfaces[0], option["name"])
        rs.SetUserText(surfaces[0], "AI interpretation", json.dumps(option))
        return surfaces[0]
    except Exception:
        remove(surfaces)
        raise
    finally:
        remove(curves)


def previews(options, reference, tolerance, arch=None):
    all_x = ([p[0] for curve in arch["arcs"].values() for p in curve] if arch else
             [section["x"] for option in options for section in option["sections"]])
    spacing = max(all_x) - min(all_x)
    spacing = max(spacing * 1.4, tolerance * 100)
    objects, labels = [], []
    colors = [(40, 130, 180), (45, 155, 110), (215, 135, 45)]
    try:
        for index, option in enumerate(options):
            offset = spacing * index
            progress("Creating option %s of 3: %s" % (index + 1, option["name"]))
            try:
                solid = (build_arch(option, arch, reference, offset, tolerance) if arch else
                         build_option(option, reference, offset, tolerance))
            except Exception as error:
                raise ValueError("Option %s (%s) could not be created: %s. Unfinished previews were removed." %
                                 (index + 1, option["name"], error)) from error
            objects.append(solid)
            rs.ObjectColor(solid, colors[index])
            anchor = reference[0] + reference[1] * (min(all_x) + offset)
            label = rs.AddTextDot("Option %s: %s" % (index + 1, option["name"]), anchor)
            if label:
                labels.append(label)
        return objects, labels, spacing
    except Exception:
        remove(objects + labels)
        raise


def describe(options):
    for index, option in enumerate(options):
        print("\nOption %s: %s\n%s" % (index + 1, option["name"], option["rationale"]))
        for assumption in option["assumptions"]:
            print("  Assumption: " + assumption)
        if option.get("guide_assessment"):
            print("  Guide comparison: " + option["guide_assessment"])


def progress(message):
    print(message, flush=True)
    rs.Prompt(message)


def confirm_correction(message):
    progress("Interpretation rejected: " + message)
    return rs.MessageBox(message + "\n\nRequest ONE correction from DeepSeek? This is another paid API request. "
                         "No objects have been created.", 4 | 32, "Correct interpretation?") == 6


def main():
    progress("Rhino AI Modeler " + TOOL_VERSION + " | " + TOOL_FOLDER + " | smooth six-surface arch builder")
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        key = rs.GetString("DeepSeek API key (visible input; not saved by this tool)")
    if not key or not key.strip():
        return
    consent = rs.MessageBox(
        "This tool sends sampled curves and your notes to DeepSeek. Each generation uses your API balance. "
        "Continue only if you may share this drawing. The results are approximate interpretations, not certified geometry.",
        4 | 32, "Rhino AI Modeler")
    if consent != 6:
        return
    tolerance = sc.doc.ModelAbsoluteTolerance
    current, transient, labels = None, [], []
    batch, next_offset = 0, 0
    undo = sc.doc.BeginUndoRecord("AI modeling options")
    try:
        mode = rs.GetString("Modeling workflow", "NonUniformArch", ["NonUniformArch", "General"])
        if mode is None:
            raise Cancelled()
        drawing, reference = collect_drawing(tolerance, mode == "NonUniformArch")
        existing = []
        for object_id in rs.AllObjects() or []:
            value = rs.GetUserText(object_id, "AI batch")
            if value and value.isdigit():
                existing.append(object_id)
                batch = max(batch, int(value))
        if existing:
            bounds = rs.BoundingBox(existing)
            if not bounds:
                raise ValueError("Rhino could not locate saved comparisons for placing the new batch.")
            x_values = [p[0] for curve in drawing["arch"]["arcs"].values() for p in curve] if "arch" in drawing else [
                p[0] for group in drawing["groups"] for curve in group["curves"] for p in curve["points"]]
            span = max(x_values) - min(x_values)
            next_offset = max(0, max((p - reference[0]) * reference[1] for p in bounds) - min(x_values) + max(span * 0.4, tolerance * 100))
        default_notes = ("Preserve the front band, shifted rear opening, and unequal end plans. Infer only the hidden rear exterior and transitions."
                         if "arch" in drawing else "Interpret the traced drawing conservatively")
        notes = rs.GetString("Describe uncertainties or desired interpretation", default_notes)
        if notes is None:
            raise Cancelled()
        selected = None
        while True:
            options = request_options(key.strip(), drawing, notes, tolerance, selected,
                                      confirm_correction=confirm_correction, progress=progress)
            progress("Interpretation accepted. Preparing three modeling options.")
            rs.EnableRedraw(False)
            try:
                batch_reference = (reference[0] + reference[1] * next_offset, reference[1], reference[2])
                transient, labels, spacing = previews(options, batch_reference, tolerance, drawing.get("arch"))
                batch += 1
                batch_offset = next_offset
                next_offset += spacing * 3
            finally:
                rs.EnableRedraw(True)
                sc.doc.Views.Redraw()
            progress("Three options created. Inspect the colored previews and choose one or discard all.")
            describe(options)
            rs.UnselectAllObjects()
            rs.SelectObjects(transient)
            rs.ZoomSelected()
            rs.UnselectAllObjects()
            choice = rs.GetString("Keep one option, keep all three, or discard this new batch", "Option1",
                                  ["Option1", "Option2", "Option3", "KeepAllThree", "DiscardAll"])
            if choice is None or choice == "DiscardAll":
                remove(transient + labels)
                transient, labels = [], []
                break
            keep_all = choice == "KeepAllThree"
            saved = list(transient) if keep_all else [transient[int(choice[-1]) - 1]]
            for option_index, object_id in enumerate(transient):
                if object_id in saved:
                    title = "Batch %s, Revision %s, Option %s: %s" % (batch, batch - 1, option_index + 1, options[option_index]["name"])
                    rs.ObjectName(object_id, title)
                    rs.SetUserText(object_id, "AI batch", str(batch))
                    rs.SetUserText(object_id, "AI parent object", str(current) if current else "Original interpretation")
                    rs.SetUserText(object_id, "AI status", "Saved comparison")
                    if len(labels) == 3:
                        rs.TextDotText(labels[option_index], title)
            if keep_all:
                transient, labels = [], []
                choice = rs.GetString("All three saved. Choose a target to revise, or Finish", "Finish",
                                      ["Option1", "Option2", "Option3", "Finish"])
                if choice is None or choice == "Finish":
                    break
                index = int(choice[-1]) - 1
                chosen = saved[index]
            else:
                index = int(choice[-1]) - 1
                chosen = saved[0]
                retained_labels = [labels[index]] if len(labels) == 3 else []
                remove([obj for obj in transient if obj != chosen] + [label for label in labels if label not in retained_labels])
                transient, labels = [], []
                if current is None and not existing:
                    offset = batch_offset + spacing * index
                    if offset and not rs.MoveObject(chosen, reference[1] * (-offset)):
                        raise ValueError("Rhino could not place the selected option.")
                    for label in retained_labels:
                        if offset:
                            rs.MoveObject(label, reference[1] * (-offset))
            if current:
                rs.SetUserText(current, "AI status", "Previous version retained")
            current, selected = chosen, options[index]
            rs.SetUserText(current, "AI status", "Active revision target")
            rs.SelectObject(current)
            action = rs.GetString("Keep this object or request three revisions?", "Keep", ["Keep", "Revise"])
            if action is None or action == "Keep":
                break
            notes = rs.GetString("Describe your revisions (all saved alternatives and previous versions will remain)")
            if notes is None or not notes.strip():
                break
    except Cancelled:
        print("Cancelled. Original/interpreted curves and all saved alternatives and versions are preserved.")
    except Exception as error:
        message = "Modeling stopped: " + str(error) + "\nOriginal/interpreted curves and all saved alternatives and versions are preserved."
        progress(message)
        rs.MessageBox(message, 0 | 16, "Modeling stopped")
    finally:
        remove(transient + labels)
        rs.EnableRedraw(True)
        sc.doc.EndUndoRecord(undo)
        sc.doc.Views.Redraw()


if __name__ == "__main__":
    main()
