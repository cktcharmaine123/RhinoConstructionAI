import json
import uuid

import Rhino
import rhinoscriptsyntax as rs
import scriptcontext as sc
from System import Guid

from tracing_fit import fit_tracing
from smooth_arch import build_smooth_arch, _curve, native_profile, profile_data


def select_curve(prompt, allowed):
    object_id = rs.GetObject(prompt, rs.filter.curve, preselect=False)
    if object_id is None:
        return None
    if object_id not in allowed:
        raise ValueError("Choose a curve from the view curves you already selected.")
    return object_id


def collect_arch(plan_ids, elevation_ids, plan_frame, elevation_frame, tolerance):
    arcs, used, sources = {}, set(), {}
    origin, u, v = elevation_frame
    for role, label in (("front_outer", "largest arc: FRONT outer edge"),
                        ("front_inner", "middle arc: FRONT opening edge"),
                        ("rear_inner", "smallest shifted arc: REAR opening edge")):
        object_id = select_curve("Select the " + label, elevation_ids)
        if object_id is None:
            return None
        if object_id in used or rs.IsCurveClosed(object_id):
            raise ValueError("Select three different open arch curves, one for each boundary.")
        used.add(object_id)
        sources[role] = object_id
        samples = rs.DivideCurve(object_id, 64, create_points=False)
        if not samples:
            raise ValueError("Rhino could not sample an arch boundary.")
        arcs[role] = [[(p - origin) * u, (p - origin) * v] for p in samples]
    feet = []
    origin, u, v = plan_frame
    for label in ("LEFT", "RIGHT"):
        object_id = select_curve("Select the closed four-sided " + label + " foot PLAN outline", plan_ids)
        if object_id is None:
            return None
        if object_id in used or not rs.IsCurveClosed(object_id) or not rs.IsPolyline(object_id):
            raise ValueError("Each foot plan must be a separate closed four-sided polyline. Join its lines before running.")
        used.add(object_id)
        points = rs.PolylineVertices(object_id)
        if not points:
            raise ValueError("Rhino could not read a foot plan.")
        feet.append([[(p - origin) * u, (p - origin) * v] for p in points])
    percent = rs.GetReal("Allowed tracing adjustment (% of foot size / arch width)", 1.0, 0.01, 10.0)
    if percent is None:
        return None
    angle = rs.GetReal("Allowed front/rear edge tilt (degrees)", 2.0, 0.01, 10.0)
    if angle is None:
        return None
    arch = fit_tracing(arcs, feet, tolerance, percent, angle)
    arch["curve_set"] = uuid.uuid4().hex[:8]
    arch["profiles"] = {role: profile_data(rs.coercecurve(object_id), elevation_frame) for role, object_id in sources.items()}
    if not collect_references(arch, sources, elevation_frame):
        return None
    if not review_tracing(arch, plan_frame, elevation_frame):
        return None
    source_layer = input_layer(arch)
    for object_id in list(plan_ids) + list(elevation_ids):
        rs.ObjectLayer(object_id, source_layer)
        rs.ObjectColor(object_id, (40, 150, 185))
    return arch


def input_layer(arch):
    if not arch.get("curve_set") or not arch.get("tracing", {}).get("approved"):
        raise ValueError("Approved curve-set setup is incomplete. Run the updated main script with all six files together before adding section guides.")
    layer = rs.AddLayer("AI Inputs " + arch["curve_set"], (40, 150, 185))
    if not layer:
        raise ValueError("Rhino could not create the approved input layer. Curves and saved models are unchanged.")
    return layer


def collect_references(arch, sources, reference):
    choice = rs.GetString("Record historical divisions 11, 12, 13, 14 on the three arcs?", "No", ["Yes", "No"])
    if choice is None:
        return False
    if choice == "No":
        return True
    origin, u, v = reference
    arch["historical_references"] = {}
    for role, object_id in sources.items():
        curve = rs.coercecurve(object_id).DuplicateCurve()
        if (curve.PointAtStart - origin) * u > (curve.PointAtEnd - origin) * u:
            curve.Reverse()
        positions = [{"label": "Beginning", "point": [(curve.PointAtStart - origin) * u, (curve.PointAtStart - origin) * v], "fraction": 0.0}]
        last = curve.Domain.T0
        for label in ("11", "12", "13", "14"):
            picked = rs.GetPoint(role.replace("_", " ") + ": snap to the curve intersection at historical division " + label)
            if picked is None:
                return False
            success, parameter = curve.ClosestPoint(picked)
            if not success or curve.PointAt(parameter).DistanceTo(picked) > sc.doc.ModelAbsoluteTolerance * 10:
                raise ValueError("Snap each historical reference to its actual boundary curve, not a control point.")
            if not last < parameter < curve.Domain.T1:
                raise ValueError("Historical references must run from beginning to end in order 11, 12, 13, 14.")
            last = parameter
            p = curve.PointAt(parameter)
            fraction = curve.GetLength(Rhino.Geometry.Interval(curve.Domain.T0, parameter)) / curve.GetLength()
            positions.append({"label": label, "point": [(p - origin) * u, (p - origin) * v], "fraction": fraction})
        positions.append({"label": "End", "point": [(curve.PointAtEnd - origin) * u, (curve.PointAtEnd - origin) * v], "fraction": 1.0})
        arch["historical_references"][role] = positions
    return True


def review_tracing(arch, plan_frame, elevation_frame):
    tracing = arch["tracing"]
    if not arch.get("curve_set"):
        arch["curve_set"] = uuid.uuid4().hex[:8]
    previews, keep = [], False
    try:
        groups = [(points, plan_frame, "Adjusted foot %s" % (i + 1))
                  for i, points in enumerate(tracing["adjusted_feet"])]
        groups += [(points, elevation_frame, "Adjusted " + name.replace("_", " "))
                   for name, points in arch["arcs"].items()]
        for points, reference, label in groups:
            origin, u, v = reference
            world = [origin + u * x + v * y for x, y in points]
            if label.startswith("Adjusted foot"):
                object_id = rs.AddPolyline(world)
            else:
                role = label[9:].replace(" ", "_")
                data = arch.get("profiles", {}).get(role)
                preferred = native_profile(data, lambda x, z: origin + u * x + v * z) if data else None
                curve = _curve(world, sc.doc.ModelAbsoluteTolerance, preferred)
                arch.setdefault("profiles", {})[role] = profile_data(curve, reference)
                print(label + ": " + str(curve.ToNurbsCurve().Points.Count) + " control points; smooth curve.", flush=True)
                object_id = sc.doc.Objects.AddCurve(curve)
            if not object_id or object_id == Guid.Empty:
                raise ValueError("Rhino could not display the proposed outline adjustment.")
            previews.append(object_id)
            rs.ObjectColor(object_id, (225, 145, 35))
            rs.ObjectName(object_id, label)
            dot = rs.AddTextDot(label, world[0])
            if dot:
                previews.append(dot)
        origin, u, v = elevation_frame
        for role, positions in arch.get("historical_references", {}).items():
            for position in positions:
                x, z = position["point"]
                dot = rs.AddTextDot("Original " + role.replace("_", " ") + " " + position["label"], origin + u * x + v * z)
                if dot:
                    previews.append(dot)
        messages = []
        for change in tracing["changes"]:
            message = "%s: %s Maximum movement %.4g document units (%.2f%%), edge tilt %.2f degrees.%s" % (
                change["part"], change["description"], change["movement"], change["percent"],
                change["angle_degrees"], " ABOVE YOUR LIMIT." if change["exceeds_limit"] else "")
            messages.append(message)
            print(message, flush=True)
        sc.doc.Views.Redraw()
        if tracing["requires_approval"]:
            if rs.MessageBox("Some adjustments exceed your chosen tolerance.\n\n" + "\n".join(messages) +
                             "\n\nApprove these larger changes? Original curves will remain untouched.",
                             4 | 32, "Approve larger tracing adjustments?") != 6:
                return False
        print("Inspect the orange interpreted outlines against your originals before continuing.", flush=True)
        accepted = rs.GetString("Use orange interpreted outlines? Original curves are unchanged", "Cancel", ["Use", "Cancel"]) == "Use"
        if accepted:
            curve_set = arch["curve_set"]
            layer = rs.AddLayer("AI Interpreted Curves " + curve_set, (225, 145, 35))
            if not layer:
                raise ValueError("Rhino could not preserve the interpreted curves.")
            for object_id in previews:
                rs.ObjectLayer(object_id, layer)
            tracing["approved"] = True
            arch["curve_set"] = curve_set
            keep = True
        return accepted
    finally:
        if not keep:
            for object_id in previews:
                if rs.IsObject(object_id):
                    rs.DeleteObject(object_id)
        sc.doc.Views.Redraw()


def build_arch(option, arch, reference, offset, tolerance):
    brep = build_smooth_arch(option, arch, reference, offset, tolerance)
    if brep.Faces.Count != 6:
        raise ValueError("The updated arch builder requires exactly six surfaces. No fragmented solid was saved.")
    print(option["name"] + ": closed smooth solid with " + str(brep.Faces.Count) + " surfaces.", flush=True)
    object_id = sc.doc.Objects.AddBrep(brep)
    if object_id == Guid.Empty:
        raise ValueError("Rhino could not add the arch to the document.")
    try:
        rs.ObjectName(object_id, option["name"])
        rs.SetUserText(object_id, "AI interpretation", json.dumps(option))
        rs.SetUserText(object_id, "Fixed arch boundaries", json.dumps(arch))
        rs.SetUserText(object_id, "Geometry construction", "Six smooth surfaces; flexible exterior height")
        rs.SetUserText(object_id, "Surface count", str(brep.Faces.Count))
        return object_id
    except Exception:
        rs.DeleteObject(object_id)
        raise

