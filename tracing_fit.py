import copy
import math

from arch_geometry import arch_grid, orient_arc, prepare_arch
from deepseek_bridge import _intersects


def _foot(points, tolerance):
    points = copy.deepcopy(points)
    if math.dist(points[0], points[-1]) <= tolerance * 10:
        points.pop()
    if len(points) != 4:
        raise ValueError("Tolerant fitting needs four corners per closed foot outline. Stepped or curved feet cannot be straightened safely.")
    for i in range(4):
        if math.dist(points[i], points[(i + 1) % 4]) <= tolerance * 10:
            raise ValueError("A foot outline has a collapsed side.")
    if _intersects(points[0], points[1], points[2], points[3], tolerance ** 2) or _intersects(
        points[1], points[2], points[3], points[0], tolerance ** 2
    ):
        raise ValueError("A foot outline crosses itself; it cannot be safely fitted.")
    indices = sorted(range(4), key=lambda i: points[i][1])
    front, rear = indices[:2], indices[2:]
    if (front[0] - front[1]) % 4 not in (1, 3):
        raise ValueError("The foot's front and rear edges are ambiguous. Check the plan depth direction.")
    front.sort(key=lambda i: points[i][0])
    rear.sort(key=lambda i: points[i][0])
    angles = []
    for edge in (front, rear):
        a, b = [points[i] for i in edge]
        angles.append(math.degrees(math.atan2(abs(b[1] - a[1]), abs(b[0] - a[0]))))
    size = max(math.dist(a, b) for a in points for b in points)
    if size <= tolerance * 10:
        raise ValueError("A foot outline is too small for document precision.")
    return {"points": points, "front": front, "rear": rear, "size": size, "angle": max(angles)}


def fit_tracing(arcs, feet, tolerance, percent=1.0, angle_degrees=2.0):
    if not 0 < percent <= 10 or not 0 < angle_degrees <= 10:
        raise ValueError("Choose a drawing tolerance above zero and at most 10%, and an angle limit at most 10 degrees.")
    originals = {"arcs": copy.deepcopy(arcs), "feet": copy.deepcopy(feet)}
    oriented = {name: orient_arc(copy.deepcopy(points)) for name, points in arcs.items()}
    fitted = [_foot(points, tolerance) for points in feet]
    fitted.sort(key=lambda foot: min(p[0] for p in foot["points"]))
    front_y = sum(foot["points"][i][1] for foot in fitted for i in foot["front"]) / 4
    adjusted_feet, changes, exceeded = [], [], False
    for index, foot in enumerate(fitted):
        original, points = foot["points"], copy.deepcopy(foot["points"])
        rear_y = sum(points[i][1] for i in foot["rear"]) / 2
        if rear_y - front_y <= tolerance * 10:
            raise ValueError("A foot has no positive rear depth after fitting. Check the plan depth direction.")
        for edge, y in ((foot["front"], front_y), (foot["rear"], rear_y)):
            for i in edge:
                points[i][1] = y
        movement = max(math.dist(a, b) for a, b in zip(original, points))
        movement_percent = 100 * movement / foot["size"]
        if movement_percent > 10 or foot["angle"] > 10:
            raise ValueError("A foot requires more than 10% movement or 10 degrees of straightening. Check reference directions or redraw this ambiguous outline.")
        large = movement > max(tolerance * 10, foot["size"] * percent / 100) or foot["angle"] > angle_degrees
        exceeded |= large
        if movement > tolerance:
            changes.append({"part": "Left foot" if index == 0 else "Right foot", "movement": movement,
                            "percent": movement_percent, "angle_degrees": foot["angle"], "exceeds_limit": large,
                            "description": "Front/rear edges aligned; deliberate slanted side retained."})
        adjusted_feet.append(points + [points[0]])
    left, right = fitted
    targets = {
        "front_outer": [left["points"][left["front"][0]][0], right["points"][right["front"][1]][0]],
        "front_inner": [left["points"][left["front"][1]][0], right["points"][right["front"][0]][0]],
        "rear_inner": [left["points"][left["rear"][1]][0], right["points"][right["rear"][0]][0]],
    }
    span = oriented["front_outer"][-1][0] - oriented["front_outer"][0][0]
    if span <= tolerance * 10:
        raise ValueError("The outer arch has no usable width.")
    spring = sum(p[1] for curve in oriented.values() for p in (curve[0], curve[-1])) / 6
    for name, points in oriented.items():
        start = [targets[name][0] - points[0][0], spring - points[0][1]]
        end = [targets[name][1] - points[-1][0], spring - points[-1][1]]
        movement = max(math.hypot(*start), math.hypot(*end))
        movement_percent = 100 * movement / span
        if movement_percent > 10:
            raise ValueError("Arc/plan registration differs by more than 10% of arch width. Check scale and shared origins.")
        large = movement > max(tolerance * 10, span * percent / 100)
        exceeded |= large
        for i, p in enumerate(points):
            t = i / (len(points) - 1)
            for k in (0, 1):
                p[k] += start[k] * (1 - t) + end[k] * t
        if movement > tolerance:
            changes.append({"part": name.replace("_", " "), "movement": movement,
                            "percent": movement_percent, "angle_degrees": 0, "exceeds_limit": large,
                            "description": "Opening/outer endpoints registered to foot corners and common spring line."})
    arch = prepare_arch(oriented, adjusted_feet, tolerance)
    arch_grid(arch, {"rear_thickness": 1, "transition": 1}, tolerance)
    arch["tracing"] = {"originals": originals, "adjusted_feet": adjusted_feet, "changes": changes,
                       "limits": {"percent": percent, "angle_degrees": angle_degrees}, "requires_approval": exceeded}
    return arch
