import Rhino

from arch_geometry import arch_grid


def native_profile(data, map_point):
    curve = Rhino.Geometry.NurbsCurve(3, data["rational"], data["degree"] + 1, len(data["points"]))
    for index, (x, z, weight) in enumerate(data["points"]):
        curve.Points.SetPoint(index, map_point(x, z), weight)
    for index, knot in enumerate(data["knots"]):
        curve.Knots[index] = knot
    return curve


def profile_data(curve, reference):
    origin, u, v = reference
    nurbs = curve.ToNurbsCurve()
    return {"degree": nurbs.Degree, "rational": nurbs.IsRational,
            "points": [[(p.Location - origin) * u, (p.Location - origin) * v, p.Weight] for p in nurbs.Points],
            "knots": list(nurbs.Knots)}


def _matches(curve, points, tolerance):
    for point in points:
        success, parameter = curve.ClosestPoint(point)
        if not success or curve.PointAt(parameter).DistanceTo(point) > tolerance:
            return False
    return curve.PointAtStart.DistanceTo(points[0]) <= tolerance and curve.PointAtEnd.DistanceTo(points[-1]) <= tolerance


def _curve(points, tolerance, preferred=None):
    if preferred is not None:
        if preferred.PointAtStart.DistanceTo(points[-1]) < preferred.PointAtStart.DistanceTo(points[0]):
            preferred.Reverse()
        if _matches(preferred, points, tolerance):
            return preferred
    arc = Rhino.Geometry.Arc(points[0], points[len(points) // 2], points[-1])
    if arc.IsValid:
        candidate = Rhino.Geometry.ArcCurve(arc)
        matches = True
        for point in points:
            success, parameter = candidate.ClosestPoint(point)
            if not success or candidate.PointAt(parameter).DistanceTo(point) > tolerance:
                matches = False
                break
        if matches:
            return candidate
    curve = Rhino.Geometry.Curve.CreateInterpolatedCurve(points, 3, Rhino.Geometry.CurveKnotStyle.Uniform)
    if curve is None or not curve.IsValid:
        raise ValueError("Rhino could not fit a smooth arch profile.")
    for count in (6, 8, 12, 16, 24, 32):
        rebuilt = curve.Rebuild(count, 3, True)
        if rebuilt is not None and rebuilt.IsValid and _matches(rebuilt, points, tolerance):
            checks = [curve.PointAtNormalizedLength(i / 256) for i in range(257)]
            if all(rebuilt.ClosestPoint(p)[0] and rebuilt.PointAt(rebuilt.ClosestPoint(p)[1]).DistanceTo(p) <= tolerance for p in checks):
                return rebuilt
    print("Profile needs more than 32 control points at the approved tolerance; keeping its smooth fit, not making extra faces.", flush=True)
    return curve


def _loft(curves, straight=False):
    loft_type = Rhino.Geometry.LoftType.Straight if straight else Rhino.Geometry.LoftType.Normal
    result = Rhino.Geometry.Brep.CreateFromLoft(
        curves, Rhino.Geometry.Point3d.Unset, Rhino.Geometry.Point3d.Unset, loft_type, False
    )
    if not result or len(result) != 1 or not result[0].IsValid or result[0].Faces.Count != 1:
        raise ValueError("Rhino could not create a single clean arch surface.")
    return result[0]


def _edge(brep, start, end, tolerance):
    for edge in brep.Edges:
        forward = edge.PointAtStart.DistanceTo(start) <= tolerance and edge.PointAtEnd.DistanceTo(end) <= tolerance
        backward = edge.PointAtStart.DistanceTo(end) <= tolerance and edge.PointAtEnd.DistanceTo(start) <= tolerance
        if forward or backward:
            curve = edge.DuplicateCurve()
            if backward:
                curve.Reverse()
            return curve
    raise ValueError("A smooth surface boundary did not match the intended arch corners.")


def build_smooth_arch(option, arch, reference, offset, tolerance):
    vertices, _ = arch_grid(arch, option, tolerance)
    n = len(arch["arcs"]["front_outer"])
    width = 2 * n
    origin, u, v = reference
    w = Rhino.Geometry.Vector3d.CrossProduct(u, v)
    world = [origin + u * (x + offset) + v * y + w * z for x, y, z in vertices]
    outer_points, inner_points = [], []
    for row in range(9):
        band = world[row * width:(row + 1) * width]
        outer_points.append(band[:n])
        inner_points.append(list(reversed(band[n:])))
    def profile(points, row, role):
        data = arch.get("profiles", {}).get(role)
        preferred = None
        band = vertices[row * width:(row + 1) * width]
        if data and max(p[1] for p in band) - min(p[1] for p in band) <= tolerance:
            y = band[0][1]
            preferred = native_profile(data, lambda x, z: origin + u * (x + offset) + v * y + w * z)
        return _curve(points, tolerance, preferred) if preferred is not None else _curve(points, tolerance)

    outer = _loft([profile(points, row, "front_outer" if row == 0 else "") for row, points in enumerate(outer_points)])
    inner = _loft([profile(points, row, "front_inner" if row == 0 else "rear_inner" if row == 8 else "")
                   for row, points in enumerate(inner_points)])
    patches = [outer, inner]
    corners = [(0, 0, 0, -1), (-1, 0, -1, -1), (0, 0, -1, 0), (0, -1, -1, -1)]
    for start_row, start_index, end_row, end_index in corners:
        outside = _edge(outer, outer_points[start_row][start_index], outer_points[end_row][end_index], tolerance)
        inside = _edge(inner, inner_points[start_row][start_index], inner_points[end_row][end_index], tolerance)
        patches.append(_loft([outside, inside], straight=True))
    joined = Rhino.Geometry.Brep.JoinBreps(patches, tolerance)
    if not joined or len(joined) != 1 or not joined[0].IsValid or not joined[0].IsSolid:
        raise ValueError("Smooth arch surfaces did not join into one valid closed solid. No triangular substitute was created.")
    brep = joined[0]
    if brep.Faces.Count > 6:
        raise ValueError("Rhino produced unexpected extra faces instead of the six intended smooth surfaces.")
    if brep.SolidOrientation == Rhino.Geometry.BrepSolidOrientation.Inward:
        brep.Flip()
    return brep
