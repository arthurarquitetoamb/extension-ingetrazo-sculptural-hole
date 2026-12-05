"""Sculptural Hole — IngeTrazo plugin.

Creates an equatorial loft cutter from selected profile faces and subtracts it
from one selected solid group. The cutter expands from the projected profile at
the equator toward the target's bounding cross-sections; the Recomposed modes
can also mirror either end, so the hole contracts there instead of expanding.
"""
from __future__ import annotations

import copy
import math
import traceback

from PySide6.QtGui import QVector3D
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

try:
    from core.group import Group, iter_placements
    from core.mesh import Face, Mesh
    from core.solids import (
        SUBTRACT, SolidError, SolidOperationCommand,
    )
    CORE_OK = True
    CORE_ERROR = None
except Exception as exc:
    CORE_OK = False
    CORE_ERROR = exc

PLUGIN_NAME = "Sculptural Hole"
EPS = 1e-8
DIGITS = 6


def _unit(v):
    length = float(v.length())
    return QVector3D(v) / length if length > EPS else None


def _dot(a, b):
    return float(QVector3D.dotProduct(a, b))


def _cross(a, b):
    return QVector3D.crossProduct(a, b)


def _newell(points):
    x = y = z = 0.0
    for i, p in enumerate(points):
        q = points[(i + 1) % len(points)]
        x += (p.y() - q.y()) * (p.z() + q.z())
        y += (p.z() - q.z()) * (p.x() + q.x())
        z += (p.x() - q.x()) * (p.y() + q.y())
    return QVector3D(x, y, z)


def _point(v):
    if hasattr(v, "position"):
        v = v.position
    return QVector3D(float(v.x()), float(v.y()), float(v.z()))


def _point_key(p):
    return tuple(round(float(getattr(p, a)()), DIGITS) for a in "xyz")


def _face_matrices(scene):
    matrices = {}
    for top in getattr(scene, "groups", ()) or ():
        for placement, matrix in iter_placements(top):
            if matrix is None:
                continue
            for face in getattr(getattr(placement, "mesh", None), "faces", ()) or ():
                matrices.setdefault(id(face), matrix)
    return matrices


def _selected_faces(scene, exclude_groups=()):
    matrices = _face_matrices(scene)
    excluded = set(exclude_groups)
    result, seen = [], set()

    def add(face, matrix=None):
        if getattr(face, "interior", False):
            return
        pts = []
        for p in getattr(face, "vertices", ()) or ():
            q = matrix.map(p) if matrix is not None else p
            pts.append(_point(q))
        if len(pts) < 3 or _newell(pts).length() <= EPS:
            return
        key = tuple(sorted(_point_key(p) for p in pts))
        if key in seen:
            return
        seen.add(key)
        result.append((pts, copy.deepcopy(dict(getattr(face, "attrs", {}) or {}))))

    for item in list(getattr(scene, "selection", None) or ()):
        if isinstance(item, Face):
            add(item, matrices.get(id(item)))
        elif isinstance(item, Group) and item not in excluded:
            for placement, matrix in iter_placements(item):
                for face in getattr(getattr(placement, "mesh", None), "faces", ()) or ():
                    add(face, matrix)
    return result


def _selected_target(scene):
    groups = [x for x in (getattr(scene, "selection", None) or ())
              if isinstance(x, Group)]
    faces = [x for x in (getattr(scene, "selection", None) or ())
             if isinstance(x, Face)]
    if not faces or len(groups) != 1:
        raise ValueError("Select one or more profile faces and exactly one target solid group.")
    return groups[0]


def _line_vector(scene):
    """Read a selected line/edge using common IngeTrazo endpoint conventions."""
    for item in list(getattr(scene, "selection", None) or ()):
        if isinstance(item, (Face, Group)):
            continue
        pairs = (("start", "end"), ("p1", "p2"), ("a", "b"),
                 ("start_point", "end_point"))
        for first, second in pairs:
            if hasattr(item, first) and hasattr(item, second):
                try:
                    direction = _point(getattr(item, second)) - _point(getattr(item, first))
                    if direction.length() > EPS:
                        return _unit(direction)
                except Exception:
                    pass
        for name in ("points", "vertices"):
            values = getattr(item, name, None)
            if values and len(values) >= 2:
                try:
                    direction = _point(values[-1]) - _point(values[0])
                    if direction.length() > EPS:
                        return _unit(direction)
                except Exception:
                    pass
    raise ValueError("Line direction requires one selected line or edge with two endpoints.")


def _target_bounds(group):
    mesh = getattr(group, "mesh", None)
    vertices = list(getattr(mesh, "vertices", ()) or ())
    if not vertices:
        raise ValueError("The target group has no directly accessible mesh vertices.")
    points = [_point(v) for v in vertices]
    return tuple((min(getattr(p, a)() for p in points),
                  max(getattr(p, a)() for p in points)) for a in "xyz")


def _basis(direction):
    helper = QVector3D(1, 0, 0) if abs(direction.x()) < 0.8 else QVector3D(0, 1, 0)
    u = _unit(_cross(direction, helper))
    v = _unit(_cross(direction, u))
    return u, v


def _box_corners(bounds):
    (xmin, xmax), (ymin, ymax), (zmin, zmax) = bounds
    return [QVector3D(x, y, z) for x in (xmin, xmax)
            for y in (ymin, ymax) for z in (zmin, zmax)]


def _box_edges(bounds):
    corners = _box_corners(bounds)
    edges = []
    for i, p in enumerate(corners):
        for j in range(i + 1, len(corners)):
            q = corners[j]
            differing = sum(abs(getattr(p, a)() - getattr(q, a)()) > EPS for a in "xyz")
            if differing == 1:
                edges.append((p, q))
    return edges


def _section(bounds, direction, level, u, v, origin):
    hits = []
    for a, b in _box_edges(bounds):
        da, db = _dot(a, direction), _dot(b, direction)
        if abs(da - level) <= EPS:
            hits.append(a)
        if abs(db - level) <= EPS:
            hits.append(b)
        if (da < level < db) or (db < level < da):
            t = (level - da) / (db - da)
            hits.append(a + (b - a) * t)
    unique = {}
    for p in hits:
        unique.setdefault(_point_key(p), p)
    pts = list(unique.values())
    if len(pts) < 3:
        raise ValueError("Projection direction does not produce a usable target cross-section.")
    centre = QVector3D()
    for p in pts:
        centre += p
    centre /= len(pts)
    pts.sort(key=lambda p: math.atan2(_dot(p - centre, v), _dot(p - centre, u)))
    return pts


def _resample(loop, count):
    if len(loop) < 3:
        raise ValueError("A projected contour needs at least three points.")
    lengths = [(loop[(i + 1) % len(loop)] - loop[i]).length() for i in range(len(loop))]
    total = sum(lengths)
    if total <= EPS:
        raise ValueError("A selected profile has a zero-length boundary.")
    # Keep the original vertices in the sample set.  A purely uniform grid can
    # straddle a corner and turn it into a spurious bevel facet, which shows up
    # as an extra "ramp" on a rectangular profile.
    cumulative = [0.0]
    for length in lengths:
        cumulative.append(cumulative[-1] + length)
    positions = [total * k / count for k in range(count)]
    used = set()
    for vertex in cumulative[:-1]:
        index = min((i for i in range(count) if i not in used),
                    key=lambda i: abs(positions[i] - vertex), default=None)
        if index is None:
            break
        used.add(index)
        positions[index] = vertex
    positions.sort()
    # Snapping can collapse two samples that already sat on the same place;
    # refill the largest gaps so the ring always has exactly `count` points.
    unique = []
    for position in positions:
        if not unique or position - unique[-1] > 1e-9:
            unique.append(position)
    while len(unique) < count:
        gap, index = max((unique[i + 1] - unique[i], i)
                         for i in range(len(unique) - 1))
        unique.insert(index + 1, unique[index] + 0.5 * gap)
    output = []
    for distance in unique:
        for i, length in enumerate(lengths):
            if distance <= cumulative[i + 1] + 1e-12 or i == len(lengths) - 1:
                t = (distance - cumulative[i]) / max(length, EPS)
                output.append(loop[i] + (loop[(i + 1) % len(loop)] - loop[i]) * t)
                break
    return output


def _centroid(points):
    c = QVector3D()
    for p in points:
        c += p
    return c / max(1, len(points))


def _scaled_loop(loop, scale):
    c = _centroid(loop)
    return [c + (p - c) * scale for p in loop]


def _line_endpoints(item):
    """The two endpoints of a line/edge selection item, or ``None``.

    A polyline is rejected on purpose: the Custom Profile is drawn as a set
    of individual lines, and accepting a multi-point item would silently use
    some other coordinate convention.
    """
    for first, second in (("start", "end"), ("p1", "p2"), ("a", "b"),
                          ("start_point", "end_point")):
        if hasattr(item, first) and hasattr(item, second):
            try:
                return _point(getattr(item, first)), _point(getattr(item, second))
            except Exception:
                pass
    for name in ("points", "vertices"):
        values = getattr(item, name, None)
        if not values:
            continue
        try:
            points = [_point(v) for v in values]
        except Exception:
            continue
        if len(points) == 2:
            return points[0], points[1]
        if len(points) > 2:
            raise ValueError(
                "The custom bevel profile must be selected as individual "
                "lines, not as a polyline.")
    return None


def _custom_curve(scene):
    """Return a normalized custom bevel curve from selected lines/edges.

    The graph is read in the model's XY plane: X is the bevel progression and
    Y is the expansion. Segments are chained through shared endpoints and the
    chains are ordered by X, so the curve reads as a function even when the
    lines were drawn in a different order.
    """
    segments = []
    for item in list(getattr(scene, "selection", None) or ()):
        if isinstance(item, (Face, Group)):
            continue
        endpoints = _line_endpoints(item)
        if endpoints is not None:
            segments.append(endpoints)
    if not segments:
        raise ValueError(
            "Custom Profile mode requires selected lines (edges with two "
            "endpoints); polylines are not accepted.")

    # Chain the lines by their shared endpoints, so a profile drawn as a
    # sequence of separate lines keeps its order.
    remaining = list(segments)
    chains = []
    while remaining:
        first, second = remaining.pop(0)
        chain = [first, second]
        grew = True
        while grew:
            grew = False
            for index, (start, end) in enumerate(remaining):
                if _point_key(start) == _point_key(chain[-1]):
                    chain.append(end)
                elif _point_key(end) == _point_key(chain[-1]):
                    chain.append(start)
                elif _point_key(start) == _point_key(chain[0]):
                    chain.insert(0, end)
                elif _point_key(end) == _point_key(chain[0]):
                    chain.insert(0, start)
                else:
                    continue
                remaining.pop(index)
                grew = True
                break
        chains.append(chain)

    # Orient every chain left to right, then order the chains by their start,
    # so the graph reads as drawn instead of being blindly x-sorted.
    oriented = []
    for chain in chains:
        if float(chain[-1].x()) < float(chain[0].x()):
            chain = list(reversed(chain))
        oriented.append(chain)
    oriented.sort(key=lambda chain: float(chain[0].x()))
    candidates = [point for chain in oriented for point in chain]
    if len(candidates) < 2:
        raise ValueError(
            "The custom bevel profile needs at least two distinct line "
            "endpoints.")
    # The profile is interpreted as a 2D graph: first coordinate is progress,
    # second coordinate is bevel expansion. Normalize and clamp it.
    pairs = [(float(p.x()), float(p.y())) for p in candidates]
    lo, hi = min(x for x, _ in pairs), max(x for x, _ in pairs)
    if hi - lo <= EPS:
        raise ValueError("The custom bevel profile must have a non-zero horizontal span.")
    ymin, ymax = min(y for _, y in pairs), max(y for _, y in pairs)
    span = max(ymax - ymin, EPS)
    return [((x - lo) / (hi - lo), (y - ymin) / span) for x, y in pairs]


def _curve_value(curve, t):
    if curve is None:
        return t
    for i in range(len(curve) - 1):
        x0, y0 = curve[i]
        x1, y1 = curve[i + 1]
        if x0 <= t <= x1:
            f = (t - x0) / max(x1 - x0, EPS)
            return y0 + (y1 - y0) * f
    return curve[-1][1] if t >= 1 else curve[0][1]


def _hyperbolic_amount(t, strength):
    """A hyperboloid-of-one-sheet bevel.

    The radial expansion follows ``sqrt(1 + (k*t)^2)``: it has its waist at
    the equator (t = 0) and widens toward the band edges (t = 1), exactly the
    cross-section of a one-sheet hyperboloid. ``strength`` sets how sharply
    it flares.
    """
    k = max(0.2, float(strength))
    denominator = math.sqrt(1.0 + k * k) - 1.0
    if denominator <= EPS:
        return t
    return (math.sqrt(1.0 + (k * t) ** 2) - 1.0) / denominator


def _chamfer_width(height, angle):
    """Horizontal run for an angle measured from the hole wall."""
    angle = 45.0 if angle is None else float(angle)
    if not math.isfinite(angle):
        raise ValueError("The chamfer angle must be a finite number.")
    angle = min(89.0, max(1.0, angle))
    return height * math.tan(math.radians(angle))


def _recomposed_chamfer_amount(f, run_fraction,
                               bottom_sign=1.0, top_sign=1.0,
                               top_run_fraction=None):
    """Recomposed split with straight chamfers instead of fillet arcs.

    Same construction as :func:`_recomposed_amount`: the central land stays on
    the projected profile and the two end runs reach the band edges. Here
    those runs are straight chamfers, so their expansion grows linearly.
    ``top_run_fraction`` optionally differs from the bottom run fraction. A
    positive sign expands the run outward, a negative one contracts that end.
    """
    bottom_run = min(max(float(run_fraction), 0.0), 0.5)
    top_run = bottom_run if top_run_fraction is None else min(
        max(float(top_run_fraction), 0.0), 0.5)
    if bottom_run > EPS and f <= bottom_run:
        # u = 0 at the land, u = 1 at the south band edge.
        u = 1.0 - f / bottom_run
        return bottom_sign * u
    if top_run > EPS and f >= 1.0 - top_run:
        # u = 0 at the land, u = 1 at the north band edge.
        u = (f - (1.0 - top_run)) / top_run
        return top_sign * u
    return 0.0


def _recomposed_amount(f, arc_fraction, bottom_sign=1.0, top_sign=1.0,
                       top_arc_fraction=None):
    """A fillet arc split at the equator and recomposed around a straight land.

    ``f`` runs 0..1 across the band. The middle is the equatorial land at
    the projected profile (expansion 0). ``arc_fraction`` sizes the bottom
    run and optional ``top_arc_fraction`` independently sizes the top run.
    Each half keeps its centre at the end of the land. A positive sign puts
    the centre inside
    the volume, so the shoulder opens from the land (horizontal tangent) and
    reaches full expansion at the band edge (vertical tangent).  A negative
    sign mirrors the centre outside the hole wall: the arc contracts instead,
    which gives the S profile when the two ends use opposite signs.
    """
    bottom_arc = min(max(float(arc_fraction), 0.0), 0.5)
    top_arc = bottom_arc if top_arc_fraction is None else min(
        max(float(top_arc_fraction), 0.0), 0.5)
    if bottom_arc > EPS and f <= bottom_arc:
        # u = 0 at the land, u = 1 at the south band edge.
        u = 1.0 - f / bottom_arc
        return bottom_sign * (1.0 - math.sqrt(max(0.0, 1.0 - u * u)))
    if top_arc > EPS and f >= 1.0 - top_arc:
        # u = 0 at the land, u = 1 at the north band edge.
        u = (f - (1.0 - top_arc)) / top_arc
        return top_sign * (1.0 - math.sqrt(max(0.0, 1.0 - u * u)))
    return 0.0


def _recomposed_mixed_amount(f, bottom_fraction, bottom_type, bottom_sign,
                             top_fraction, top_type, top_sign):
    """Evaluate independent Arc/Chamfer runs around a straight central land."""
    bottom_fraction = min(max(float(bottom_fraction), 0.0), 1.0)
    top_fraction = min(max(float(top_fraction), 0.0), 1.0)
    if bottom_fraction > EPS and f <= bottom_fraction:
        u = 1.0 - f / bottom_fraction
        shape = u if bottom_type == "Chamfer" else (
            1.0 - math.sqrt(max(0.0, 1.0 - u * u)))
        return bottom_sign * shape
    if top_fraction > EPS and f >= 1.0 - top_fraction:
        u = (f - (1.0 - top_fraction)) / top_fraction
        shape = u if top_type == "Chamfer" else (
            1.0 - math.sqrt(max(0.0, 1.0 - u * u)))
        return top_sign * shape
    return 0.0


def _add_face(mesh, points, attrs):
    face = mesh.add_face(points)
    if attrs:
        face.attrs.update(copy.deepcopy(attrs))
    return face


def _add_wall(mesh, points, attrs):
    """Add a wall as triangles so every surface patch is planar."""
    clean = []
    for point in points:
        if not clean or (point - clean[-1]).length() > EPS:
            clean.append(point)
    if len(clean) > 1 and (clean[0] - clean[-1]).length() <= EPS:
        clean.pop()
    if len(clean) < 3:
        return
    if len(clean) == 3:
        if _newell(clean).length() > EPS:
            _add_face(mesh, clean, attrs)
        return
    # Loft walls are quads. Splitting each quad along the same diagonal
    # removes non-planar polygon faces while preserving shared boundaries.
    for tri in ([clean[0], clean[1], clean[2]],
                [clean[0], clean[2], clean[3]]):
        if _newell(tri).length() > EPS:
            _add_face(mesh, tri, attrs)


def _solid_mesh_report(mesh):
    """Return edge-manifold diagnostics for a polygon mesh."""
    edges = {}
    face_count = 0
    for face in getattr(mesh, "faces", ()) or ():
        points = [_point(p) for p in (getattr(face, "vertices", ()) or ())]
        if len(points) < 3:
            continue
        face_count += 1
        for i, point in enumerate(points):
            a = _point_key(point)
            b = _point_key(points[(i + 1) % len(points)])
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            direction = 1 if (a, b) == key else -1
            count, balance = edges.get(key, (0, 0))
            edges[key] = (count + 1, balance + direction)
    boundary = sum(1 for count, _ in edges.values() if count == 1)
    nonmanifold = sum(1 for count, _ in edges.values() if count > 2)
    inconsistent = sum(1 for count, balance in edges.values()
                       if count == 2 and balance != 0)
    return face_count, boundary, nonmanifold, inconsistent


def _require_closed_solid(mesh, label):
    face_count, boundary, nonmanifold, inconsistent = _solid_mesh_report(mesh)
    if face_count == 0 or boundary or nonmanifold or inconsistent:
        raise ValueError(
            f"{label} is not a closed, consistently oriented manifold "
            f"(faces: {face_count}, open edges: {boundary}, "
            f"non-manifold edges: {nonmanifold}, "
            f"orientation conflicts: {inconsistent}).")


def _merge_coplanar_faces(mesh, angle_tolerance=1e-5, distance_tolerance=1e-5):
    """Fuse contiguous coplanar faces into polygons, including island holes.

    Plane equality alone is not enough: two disconnected collars can share a
    plane, and treating their boundaries as one region used to leave all their
    triangles unfused.  Connected components are therefore found first through
    shared edges.  Existing holed faces and ambiguous regions are preserved.
    """
    output = Mesh()

    def add_polygon(points, attrs, holes=None):
        try:
            face = output.add_face(points, holes or None)
        except Exception:
            return None
        if attrs:
            face.attrs.update(copy.deepcopy(attrs))
        return face

    records = []
    for face in list(getattr(mesh, "faces", ()) or ()):
        pts = [_point(p) for p in (getattr(face, "vertices", ()) or ())]
        if len(pts) < 3:
            continue
        attrs = getattr(face, "attrs", {}) or {}
        holes = [[_point(p) for p in hole]
                 for hole in (getattr(face, "holes", ()) or ())]
        if holes:
            # Do not dismantle an already valid composite face.
            add_polygon(pts, attrs, holes)
            continue
        normal = _unit(_newell(pts))
        if normal is None:
            add_polygon(pts, attrs)
            continue
        records.append((face, pts, normal, _dot(normal, pts[0])))

    groups = []
    for record in records:
        face, _, normal, offset = record
        attrs = getattr(face, "attrs", {}) or {}
        for group in groups:
            ref_face, _, ref_normal, ref_offset = group[0]
            ref_attrs = getattr(ref_face, "attrs", {}) or {}
            if (attrs == ref_attrs
                    and _dot(normal, ref_normal) >= 1.0 - angle_tolerance
                    and abs(offset - ref_offset) <= distance_tolerance):
                group.append(record)
                break
        else:
            groups.append([record])

    for group in groups:
        # Union-find the faces connected by a welded edge inside this plane.
        parent = list(range(len(group)))

        def find(index):
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        edge_faces = {}
        for index, (_, pts, _, _) in enumerate(group):
            for i, point in enumerate(pts):
                a = _point_key(point)
                b = _point_key(pts[(i + 1) % len(pts)])
                if a != b:
                    key = (a, b) if a < b else (b, a)
                    edge_faces.setdefault(key, []).append(index)
        for indices in edge_faces.values():
            if len(indices) != 2:
                continue
            a, b = (find(i) for i in indices)
            if a != b:
                parent[b] = a
        components = {}
        for index, record in enumerate(group):
            components.setdefault(find(index), []).append(record)

        for component in components.values():
            if len(component) == 1:
                face, pts, _, _ = component[0]
                add_polygon(pts, getattr(face, "attrs", {}) or {})
                continue

            directed = {}
            for face, pts, _, _ in component:
                for i, point in enumerate(pts):
                    a = _point_key(point)
                    b = _point_key(pts[(i + 1) % len(pts)])
                    if a == b:
                        continue
                    reverse = (b, a)
                    if directed.get(reverse):
                        directed[reverse].pop()
                        if not directed[reverse]:
                            del directed[reverse]
                    else:
                        directed.setdefault((a, b), []).append(
                            (point, pts[(i + 1) % len(pts)]))

            edges = [edge for values in directed.values() for edge in values]
            loops = []
            unused = list(edges)
            while unused:
                first = unused.pop(0)
                loop = [first[0], first[1]]
                start_key = _point_key(first[0])
                current_key = _point_key(first[1])
                guard = 0
                while current_key != start_key and guard <= len(edges) + 1:
                    guard += 1
                    match_index = next(
                        (i for i, edge in enumerate(unused)
                         if _point_key(edge[0]) == current_key), None)
                    if match_index is None:
                        break
                    edge = unused.pop(match_index)
                    loop.append(edge[1])
                    current_key = _point_key(edge[1])
                if current_key == start_key and len(loop) >= 4:
                    loop.pop()  # remove repeated closing vertex
                    loops.append(loop)
                else:
                    loops = []
                    break

            attrs = getattr(component[0][0], "attrs", {}) or {}
            merged = None
            if loops and all(len(loop) >= 3 for loop in loops):
                ranked = sorted(loops, key=lambda loop: _newell(loop).length(),
                                reverse=True)
                outer = ranked[0]
                normal = component[0][2]
                if _dot(_newell(outer), normal) < 0:
                    outer = list(reversed(outer))
                holes = []
                for hole in ranked[1:]:
                    if _dot(_newell(hole), normal) > 0:
                        hole = list(reversed(hole))
                    holes.append(hole)
                merged = add_polygon(outer, attrs, holes)
            if merged is None:
                for face, pts, _, _ in component:
                    add_polygon(pts, getattr(face, "attrs", {}) or {})
    return output


def _loft_cutter(profile, attrs, bounds, direction, bevel_height,
                 bevel_mode, custom_curve, fillet_radius,
                 chamfer_segments, profile_segments, hyperbolic_strength,
                 top_side=1.0, bottom_side=1.0,
                 cut_top=True, cut_bottom=True, top_gap=None,
                 recomposed_run="Arc", bottom_fillet_radius=None,
                 top_run_type=None, bottom_run_type=None,
                 top_chamfer_angle=None, bottom_chamfer_angle=None,
                 top_chamfer_start=None, bottom_chamfer_start=None):
    corners = _box_corners(bounds)
    projections = [_dot(p, direction) for p in corners]
    box_low, box_high = min(projections), max(projections)
    if box_high - box_low <= EPS:
        raise ValueError("The target solid has no extent along the projection direction.")
    span_box = box_high - box_low
    margin = span_box * 0.01
    low, high = box_low - margin, box_high + margin
    origin = _centroid(corners)
    auto_centre = _dot(origin, direction)
    requested = max(float(bevel_height), 0.0) * 0.5
    span = min(auto_centre - low, high - auto_centre)
    if top_gap is None:
        # Default: preserve the original centred/equatorial placement.  A
        # height covering the target fills the band between its two faces.
        centre_level = auto_centre
        available = min(auto_centre - box_low, box_high - auto_centre)
        # A blind band must end just inside the untouched face, not exactly
        # on it; the full bevel is retained, only its height is limited.
        if not cut_bottom:
            available = min(available, auto_centre - box_low - margin)
        if not cut_top:
            available = min(available, box_high - margin - auto_centre)
        bh = min(requested, available)
    else:
        # Optional placement: the TOP of the band sits top_gap below the
        # target's highest face.  A negative gap puts it above that face.
        # Changing the gap moves the whole band without changing its height.
        gap = float(top_gap)
        if not math.isfinite(gap):
            raise ValueError("The top distance must be a finite number.")
        if not cut_top:
            # Keep the blind end just inside the untouched top face.
            gap = max(gap, margin)
        available = span_box - gap
        if not cut_bottom:
            available -= margin
        if available <= EPS:
            raise ValueError(
                "The top distance leaves no room for the bevel in the target.")
        bh = min(requested, available * 0.5)
        centre_level = box_high - gap - bh
    if bh > EPS and centre_level - bh >= box_high - EPS:
        raise ValueError("The top distance places the whole bevel above the target.")
    if cut_top:
        # A negative gap can place the band top above the target.  Extend the
        # straight collar beyond it so the cutter remains a valid closed tool.
        high = max(high, centre_level + bh + margin)
    u, v = _basis(direction)
    # Move every selected profile point onto the bevel band's centre plane.
    projected = [p + direction * (centre_level - _dot(p, direction)) for p in profile]
    if _dot(_newell(projected), direction) < 0:
        projected.reverse()
    # Align the cyclic start of the profile with the target section's start;
    # this avoids twisted correspondences while preserving concave contours.
    anchor_level = min(max(centre_level, box_low + margin), box_high - margin)
    middle_section = _section(bounds, direction, anchor_level, u, v, origin)
    anchor = min(range(len(projected)),
                 key=lambda i: (projected[i] - middle_section[0]).length())
    projected = projected[anchor:] + projected[:anchor]
    # Keep the source contour's angular resolution.  Multiplying it made a
    # modest circular face needlessly dense (32 source vertices became 128),
    # without improving the shape: every ring still lies on the same polygon.
    # Small polygons retain enough samples for stable corner-preserving lofts.
    count = max(24, min(128, len(projected)))
    profile_loop = _resample(projected, count)

    recomposed = bevel_mode in ("Recomposed", "Recomposed fillet",
                                "Recomposed Chamfer")
    legacy_run = ("Chamfer" if bevel_mode == "Recomposed Chamfer"
                  else recomposed_run)
    legacy_chamfer_dimensions = (top_run_type is None
                                 and bottom_run_type is None)
    top_run_type = legacy_run if top_run_type is None else top_run_type
    bottom_run_type = (legacy_run if bottom_run_type is None
                       else bottom_run_type)
    if top_run_type not in ("Arc", "Chamfer") or bottom_run_type not in (
            "Arc", "Chamfer"):
        raise ValueError("Each Recomposed end must use Arc or Chamfer.")
    # bh is half the TOTAL bevel height: the band runs from -bh to +bh around
    # its centre plane (run + land + run in the Recomposed modes).
    if bevel_mode == "Fillet":
        # Fixed smooth sampling for the circular fillet arc.
        bevel_steps = 32
    elif bevel_mode == "Chamfer":
        # One segment per side still needs the centre ring: two faces meet
        # there, forming the classic two-sided chamfer.
        bevel_steps = 2 * max(1, min(32, int(chamfer_segments)))
    elif bevel_mode == "Hyperbolic":
        # Sixteen rings per full band give a light but still smooth curve.
        # The strength controls the shape, not the sampling.
        bevel_steps = 16
    elif recomposed:
        # Arcs use a fixed smooth sampling.  Chamfers are sampled separately
        # below, using exactly the divisions requested by the user.
        bevel_steps = (32 if top_run_type == bottom_run_type == "Chamfer"
                       else 64)
    else:
        bevel_steps = 2 * max(2, min(32, int(profile_segments)))

    # Arc radii define both runs of an arc. A current Chamfer starts at a
    # user-selected percentage of the total band; its angle from the hole
    # wall determines width. Legacy calls retain radius-sized chamfers.
    mean_radius = sum((p - _centroid(profile_loop)).length()
                      for p in profile_loop) / max(1, len(profile_loop))
    top_radius = min(max(float(fillet_radius), 0.0), bh * 0.95)
    bottom_radius = top_radius if bottom_fillet_radius is None else min(
        max(float(bottom_fillet_radius), 0.0), bh * 0.95)
    if not recomposed:
        bottom_radius = top_radius
    if top_run_type == "Arc" or legacy_chamfer_dimensions:
        top_run_height = top_run_width = top_radius
    else:
        top_start = 50.0 if top_chamfer_start is None else float(
            top_chamfer_start)
        if not math.isfinite(top_start):
            raise ValueError("The top chamfer start must be a finite number.")
        top_start = min(100.0, max(0.0, top_start))
        top_run_height = 2.0 * bh * (1.0 - top_start / 100.0)
        top_run_width = _chamfer_width(top_run_height, top_chamfer_angle)
    if bottom_run_type == "Arc" or legacy_chamfer_dimensions:
        bottom_run_height = bottom_run_width = bottom_radius
    else:
        bottom_start = 50.0 if bottom_chamfer_start is None else float(
            bottom_chamfer_start)
        if not math.isfinite(bottom_start):
            raise ValueError("The base chamfer start must be a finite number.")
        bottom_start = min(100.0, max(0.0, bottom_start))
        bottom_run_height = 2.0 * bh * bottom_start / 100.0
        bottom_run_width = _chamfer_width(
            bottom_run_height, bottom_chamfer_angle)
    common_expansion = top_radius / max(mean_radius, EPS)
    top_expansion = top_run_width / max(mean_radius, EPS)
    bottom_expansion = bottom_run_width / max(mean_radius, EPS)
    # Signed expansion for each band end. A negative side mirrors the arc /
    # chamfer / custom curve, contracting that end instead of expanding it.
    min_scale = 0.05
    bottom_scale = max(1.0 + bottom_expansion * bottom_side, min_scale)
    top_scale = max(1.0 + top_expansion * top_side, min_scale)
    bottom_edge = _scaled_loop(profile_loop, bottom_scale)
    top_edge = _scaled_loop(profile_loop, top_scale)
    # Recomposed: independent run lengths decide where each arc/chamfer ends.
    # Sample both kinks explicitly and retain one straight central land.
    bottom_arc_fraction = top_arc_fraction = 0.0
    if recomposed:
        bottom_arc_fraction = min(
            max(bottom_run_height / max(2.0 * bh, EPS), 0.0), 1.0)
        top_arc_fraction = min(
            max(top_run_height / max(2.0 * bh, EPS), 0.0), 1.0)
        if bottom_arc_fraction + top_arc_fraction > 1.0 + 1e-9:
            raise ValueError(
                "The top and base runs overlap. Move the chamfer start "
                "positions or reduce the arc radii.")
        land = max(0.0, 1.0 - bottom_arc_fraction - top_arc_fraction)
        # Each chamfer uses exactly the requested divisions. Arc runs retain
        # smooth fixed sampling, and the central land remains straight.
        n_bottom_arc = (max(1, min(64, int(chamfer_segments)))
                        if bottom_run_type == "Chamfer" else max(
                            8, int(round(bevel_steps * bottom_arc_fraction))))
        n_top_arc = (max(1, min(64, int(chamfer_segments)))
                     if top_run_type == "Chamfer" else max(
                         8, int(round(bevel_steps * top_arc_fraction))))
        n_land = (1 if top_run_type == bottom_run_type == "Chamfer"
                  else max(1, int(round(bevel_steps * land))))
        bevel_fractions = [
            bottom_arc_fraction * i / n_bottom_arc
            for i in range(n_bottom_arc)]
        bevel_fractions += [
            bottom_arc_fraction + land * i / n_land
            for i in range(n_land + 1)]
        bevel_fractions += [
            1.0 - top_arc_fraction + top_arc_fraction * i / n_top_arc
            for i in range(1, n_top_arc + 1)]
        bevel_fractions.sort()
        sampled = []
        for f in bevel_fractions:
            if not sampled or f - sampled[-1] > 1e-9:
                sampled.append(f)
        bevel_fractions = sampled
    else:
        bevel_fractions = [i / bevel_steps for i in range(bevel_steps + 1)]
    if bh <= EPS:
        # Zero height is a genuinely straight hole, not a small automatic
        # bevel.  One centre ring joins the two straight collars (or caps a
        # blind cut), with zero expansion because the available radius is 0.
        bevel_fractions = [0.5]
    # A blind cut leaves a target face untouched, but keeps the COMPLETE bevel
    # band.  Only the straight collar beyond that end is omitted, so the arc
    # and its side selector still affect the recess.  The open end is capped
    # at the corresponding band edge, producing a flat recess floor/top.
    if not cut_bottom and not cut_top:
        raise ValueError("At least one end must be cut.")
    levels = []
    # The cutter continues straight from each band edge out past the target
    # faces, so the bevel band is the only flare.  Nothing beyond the intended
    # opening is removed: the target's faces keep their original outline.
    if cut_bottom:
        levels.append((low, "collar", 0.0))
    for f in bevel_fractions:
        levels.append((centre_level - bh + 2 * bh * f, "bevel", f))
    if cut_top:
        levels.append((high, "collar", 1.0))

    rings = []
    for level, kind, f in levels:
        if kind == "collar":
            # Straight continuation of the band edge, outside the target.
            # It follows the signed expansion of that end so the cutter stays
            # continuous when the end contracts (mirrored arc).
            edge = bottom_edge if f < 0.5 else top_edge
            ring = [p + direction * (level - centre_level) for p in edge]
        else:
            t = abs(2.0 * f - 1.0)
            if bevel_mode == "Fillet":
                amount = 0.5 - 0.5 * math.cos(math.pi * t)
            elif bevel_mode == "Chamfer":
                # A faceted quarter-arc; the requested segment count controls
                # its polygonal smoothness. Coplanar facets are merged later.
                amount = math.sin(0.5 * math.pi * t)
            elif bevel_mode == "Hyperbolic":
                amount = _hyperbolic_amount(t, hyperbolic_strength)
            elif recomposed:
                amount = _recomposed_mixed_amount(
                    f, bottom_arc_fraction, bottom_run_type, bottom_side,
                    top_arc_fraction, top_run_type, top_side)
            else:
                amount = _curve_value(custom_curve, t)
            if not recomposed:
                # The Recomposed functions already carry the two signs.  The
                # other curves are unsigned, so mirror the appropriate half.
                amount *= bottom_side if f < 0.5 else top_side
            expansion = common_expansion
            if recomposed:
                expansion = (bottom_expansion if f <= bottom_arc_fraction
                             else top_expansion)
            ring = _scaled_loop(profile_loop,
                                max(1.0 + expansion * amount, min_scale))
            ring = [p + direction * (level - centre_level) for p in ring]
        rings.append(ring)

    mesh = Mesh()
    # Side skin of the closed cutter.
    for r in range(len(rings) - 1):
        a, b = rings[r], rings[r + 1]
        for i in range(count):
            j = (i + 1) % count
            _add_wall(mesh, [a[i], a[j], b[j], b[i]], attrs)
    _add_face(mesh, list(reversed(rings[0])), attrs)
    _add_face(mesh, rings[-1], attrs)
    merged = _merge_coplanar_faces(mesh)
    # Merging is an optimisation, never a reason to reject an otherwise valid
    # cutter.  Ambiguous coplanar regions (notably some chamfer/custom curves
    # flush with the top face) fall back to the original watertight loft.
    if _solid_mesh_report(merged)[1:] == (0, 0, 0):
        return merged
    return mesh


def _run(app, axis, bevel_height, bevel_mode,
         fillet_radius, chamfer_segments, profile_segments,
         hyperbolic_strength=2.0, top_side=1.0, bottom_side=1.0,
         cut_top=True, cut_bottom=True, top_gap=None,
         recomposed_run="Arc", bottom_fillet_radius=None,
         top_run_type=None, bottom_run_type=None,
         top_chamfer_angle=None, bottom_chamfer_angle=None,
         top_chamfer_start=None, bottom_chamfer_start=None):
    target = _selected_target(app.scene)
    faces = _selected_faces(app.scene, (target,))
    if not faces:
        raise ValueError("Select at least one profile face.")
    if axis == "Selected Line":
        direction = _line_vector(app.scene)
    else:
        direction = {"X": QVector3D(1, 0, 0), "Y": QVector3D(0, 1, 0),
                     "Z": QVector3D(0, 0, 1)}[axis]
    custom = _custom_curve(app.scene) if bevel_mode == "Custom Profile" else None
    bounds = _target_bounds(target)
    cutter_meshes = []
    for profile, attrs in faces:
        cutter_meshes.append(_loft_cutter(
            profile, attrs, bounds, direction, bevel_height,
            bevel_mode, custom, fillet_radius,
            chamfer_segments, profile_segments, hyperbolic_strength,
            top_side, bottom_side, cut_top, cut_bottom, top_gap,
            recomposed_run, bottom_fillet_radius,
            top_run_type, bottom_run_type,
            top_chamfer_angle, bottom_chamfer_angle,
            top_chamfer_start, bottom_chamfer_start))
    # Combine all generated cutter faces in one mesh.
    cutter_mesh = Mesh()
    for part in cutter_meshes:
        for face in getattr(part, "faces", ()) or ():
            pts = [_point(p) for p in (getattr(face, "vertices", ()) or ())]
            if len(pts) >= 3:
                _add_face(cutter_mesh, pts, getattr(face, "attrs", {}) or {})
    if not getattr(cutter_mesh, "faces", None):
        raise ValueError("The sculptural cutter could not be generated.")
    _require_closed_solid(cutter_mesh, "Generated sculptural cutter")
    target_mesh = getattr(target, "mesh", None)
    if target_mesh is not None:
        _require_closed_solid(target_mesh, "Selected target group")
    cutter = Group(cutter_mesh, name=f"{PLUGIN_NAME} Tool")
    command = SolidOperationCommand(SUBTRACT, [cutter, target])
    try:
        command.prepare()
    except SolidError as exc:
        raise RuntimeError(f"Boolean subtraction failed: {exc}")
    # Manifold returns triangles.  The core normally fuses coplanar ones, but
    # T-junctions can leave contiguous planar patches behind.  Give those
    # regions a second, connectivity-aware pass, and accept it only when it
    # reduces the face count without opening or breaking the solid.
    for group in getattr(command, "created", ()) or ():
        result_mesh = getattr(group, "mesh", None)
        if result_mesh is None or not any(
                len(getattr(face, "vertices", ()) or ()) == 3
                for face in result_mesh.faces):
            continue
        merged = _merge_coplanar_faces(result_mesh)
        if (len(merged.faces) < len(result_mesh.faces)
                and _solid_mesh_report(merged)[1:] == (0, 0, 0)):
            result_mesh.restore_state(merged.capture_state())
    app.viewport.history.execute(command)
    error = getattr(app.viewport.history, "last_error", None)
    if error:
        raise RuntimeError(f"IngeTrazo could not apply the cut: {error}")
    notify = getattr(app.viewport, "notify_scene_changed", None)
    if callable(notify):
        notify()
    app.viewport.update()
    app.viewport.flash_status(
        f"{PLUGIN_NAME} applied ({axis}, {bevel_mode}, {len(faces)} profile face(s)).", 5000)


class SculpturalHolePanel:
    def __init__(self, app):
        self.app = app
        self.widget = QWidget()
        self._build()

    def _build(self):
        layout = QVBoxLayout(self.widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        intro = QLabel(
            "Select profile face(s) and one target solid group. Projects the "
            "profile through the target with a sculptural bevel band. Height "
            "0.0 creates a straight hole.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        layout.addLayout(grid)

        def field(row, column, text, widget):
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(QLabel(text))
            box.addWidget(widget)
            grid.addLayout(box, row, column)

        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z", "Selected Line"])
        self.axis.setCurrentText("Z")
        field(0, 0, "Direction", self.axis)

        self.height = QDoubleSpinBox()
        self.height.setRange(0.0, 100000.0)
        self.height.setDecimals(3)
        self.height.setSingleStep(0.1)
        self.height.setValue(0.0)
        self.height.setToolTip(
            "TOTAL bevel height along the projection direction: the band runs "
            "from -height/2 to +height/2 (in the Recomposed modes it holds "
            "run + land + run). Setting it to the target's height lets the "
            "bevel reach the top and base faces, with a small overlap for a "
            "clean through-cut.")
        field(1, 0, "Bevel height", self.height)

        self.mode = QComboBox()
        self.mode.addItems(["Hyperbolic", "Recomposed", "Custom Profile"])
        self.mode.setCurrentText("Recomposed")
        field(0, 1, "Bevel mode", self.mode)
        self.mode.currentTextChanged.connect(self._update_bevel_controls)

        self.top_side = QComboBox()
        self.top_side.addItems(["Inside volume (expands)",
                                "Outside volume (contracts)"])
        self.top_side.setToolTip(
            "Which side of the hole wall the top curve centre sits on. Inside "
            "the volume it expands; outside it mirrors the curve and contracts "
            "the hole at the top. Available in every bevel mode, including "
            "blind cuts.")
        field(2, 0, "Top arc side", self.top_side)

        self.bottom_side = QComboBox()
        self.bottom_side.addItems(["Inside volume (expands)",
                                   "Outside volume (contracts)"])
        self.bottom_side.setToolTip(
            "Which side of the hole wall the bottom curve centre sits on. "
            "Inside the volume it expands; outside it mirrors the curve and "
            "contracts the hole at the base. Available in every bevel mode, "
            "including blind cuts.")
        field(3, 0, "Base arc side", self.bottom_side)

        ends = QHBoxLayout()
        ends.setContentsMargins(0, 0, 0, 0)
        self.cut_top = QCheckBox("Cut top end")
        self.cut_top.setChecked(True)
        self.cut_top.setToolTip(
            "Uncheck to leave the top face untouched. The complete bevel band "
            "is preserved and capped at its upper edge, so the result is a "
            "blind recess from the base instead of a through hole.")
        self.cut_top.toggled.connect(self._update_bevel_controls)
        ends.addWidget(self.cut_top)
        self.cut_bottom = QCheckBox("Cut base end")
        self.cut_bottom.setChecked(True)
        self.cut_bottom.setToolTip(
            "Uncheck to leave the base face untouched. The complete bevel band "
            "is preserved and capped at its lower edge, so the result is a "
            "blind recess from the top instead of a through hole.")
        self.cut_bottom.toggled.connect(self._update_bevel_controls)
        ends.addWidget(self.cut_bottom)
        ends.addStretch(1)
        grid.addLayout(ends, 9, 0, 1, 2)

        self.top_radius = QDoubleSpinBox()
        self.top_radius.setRange(0.0, 100000.0)
        self.top_radius.setDecimals(3)
        self.top_radius.setSingleStep(0.1)
        self.top_radius.setValue(0.0)
        self.top_radius.setToolTip(
            "Radius of the upper Recomposed arc. Limited by the band height; "
            "zero leaves the top on the projected profile. Active only when "
            "Top run type is Arc.")
        field(1, 1, "Fillet top arc radius", self.top_radius)

        self.bottom_radius = QDoubleSpinBox()
        self.bottom_radius.setRange(0.0, 100000.0)
        self.bottom_radius.setDecimals(3)
        self.bottom_radius.setSingleStep(0.1)
        self.bottom_radius.setValue(0.0)
        self.bottom_radius.setToolTip(
            "Radius of the lower Recomposed arc. Limited by the band height; "
            "zero leaves the base on the projected profile. Active only when "
            "Base run type is Arc.")
        field(2, 1, "Fillet base arc radius", self.bottom_radius)

        def chamfer_angle(row, text, tooltip):
            widget = QDoubleSpinBox()
            widget.setRange(1.0, 89.0)
            widget.setDecimals(1)
            widget.setSingleStep(1.0)
            widget.setValue(45.0)
            widget.setSuffix("°")
            widget.setToolTip(tooltip)
            field(row, 1, text, widget)
            return widget

        self.top_chamfer_angle = chamfer_angle(
            3, "Top chamfer angle",
            "Upper chamfer angle measured from the hole wall. Its vertical "
            "size comes from Top chamfer start and Bevel height; 45° gives "
            "equal width and height.")
        self.bottom_chamfer_angle = chamfer_angle(
            4, "Base chamfer angle",
            "Lower chamfer angle measured from the hole wall. Its vertical "
            "size comes from Base chamfer start and Bevel height; 45° gives "
            "equal width and height.")

        def chamfer_start(row, text, tooltip):
            widget = QDoubleSpinBox()
            widget.setRange(0.0, 100.0)
            widget.setDecimals(1)
            widget.setSingleStep(1.0)
            widget.setValue(50.0)
            widget.setSuffix("%")
            widget.setToolTip(tooltip)
            field(row, 1, text, widget)
            return widget

        self.top_chamfer_start = chamfer_start(
            5, "Top chamfer start",
            "Position of the upper chamfer's lower end within Bevel height: "
            "0% is the band's bottom and 100% its top. Default 50% starts at "
            "the centre. Runs cannot overlap.")
        self.bottom_chamfer_start = chamfer_start(
            6, "Base chamfer start",
            "Position of the lower chamfer's upper end within Bevel height: "
            "0% is the band's bottom and 100% its top. Default 50% starts at "
            "the centre. Runs cannot overlap.")

        self.top_run_type = QComboBox()
        self.top_run_type.addItems(["Arc", "Chamfer"])
        self.top_run_type.setToolTip(
            "Choose independently whether the upper Recomposed run is a "
            "fillet arc or a straight chamfer.")
        field(4, 0, "Top run type", self.top_run_type)
        self.top_run_type.currentTextChanged.connect(
            self._update_bevel_controls)

        self.bottom_run_type = QComboBox()
        self.bottom_run_type.addItems(["Arc", "Chamfer"])
        self.bottom_run_type.setToolTip(
            "Choose independently whether the lower Recomposed run is a "
            "fillet arc or a straight chamfer.")
        field(5, 0, "Base run type", self.bottom_run_type)
        self.bottom_run_type.currentTextChanged.connect(
            self._update_bevel_controls)

        self.chamfer_segments = QSpinBox()
        self.chamfer_segments.setRange(1, 64)
        self.chamfer_segments.setValue(1)
        self.chamfer_segments.setToolTip(
            "Number of straight subdivisions in each Recomposed chamfer run.")
        field(6, 0, "Chamfer divisions", self.chamfer_segments)

        self.hyperbolic = QDoubleSpinBox()
        self.hyperbolic.setRange(0.2, 8.0)
        self.hyperbolic.setDecimals(2)
        self.hyperbolic.setSingleStep(0.1)
        self.hyperbolic.setValue(1.0)
        self.hyperbolic.setToolTip(
            "Hyperboloid strength: the waist at the equator stays flat and "
            "the profile flares toward the band edges; higher values flare "
            "more sharply.")
        field(7, 1, "Hyperbolic strength", self.hyperbolic)

        self.profile_segments = QSpinBox()
        self.profile_segments.setRange(2, 64)
        self.profile_segments.setValue(12)
        field(7, 0, "Custom segments", self.profile_segments)

        gap_box = QVBoxLayout()
        gap_box.setSpacing(2)
        self.use_top_gap = QCheckBox("Set top distance")
        self.use_top_gap.setToolTip(
            "Off keeps the bevel band centred as before. On positions the "
            "whole band by the distance from its top to the target's highest "
            "face along the projection direction.")
        gap_box.addWidget(self.use_top_gap)
        self.top_gap = QDoubleSpinBox()
        self.top_gap.setRange(-100000.0, 100000.0)
        self.top_gap.setDecimals(3)
        self.top_gap.setSingleStep(0.1)
        self.top_gap.setValue(0.0)
        self.top_gap.setEnabled(False)
        self.top_gap.setToolTip(
            "Distance from the TOP of the bevel band to the target's highest "
            "face. Zero puts the band top exactly at that face; a negative "
            "value puts it above the face. The requested Bevel height is "
            "preserved whenever it fits in the target.")
        self.use_top_gap.toggled.connect(self.top_gap.setEnabled)
        gap_box.addWidget(self.top_gap)
        grid.addLayout(gap_box, 8, 0, 1, 2)

        note = QLabel(
            "Recomposed: choose Arc or Chamfer independently at the top and "
            "base. Arcs use radii; chamfers use angles and selectable start "
            "positions within Bevel height. Use 'Side' to expand or contract each "
            "end. Hyperbolic creates a "
            "flared waist. Custom Profile requires individual lines. Uncheck "
            "Cut top/base for blind recesses.")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.status = QLabel("Select profile face(s) and one target solid group.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.create = QPushButton("Create Sculptural Hole")
        self.create.setStyleSheet("font-weight: bold; padding: 8px;")
        self.create.clicked.connect(self._create)
        layout.addWidget(self.create)
        layout.addStretch(1)
        self._update_bevel_controls()
        self.refresh()

    def _update_bevel_controls(self, *_):
        mode = self.mode.currentText()
        recomposed = mode == "Recomposed"
        top_arc = recomposed and self.top_run_type.currentText() == "Arc"
        bottom_arc = (recomposed
                      and self.bottom_run_type.currentText() == "Arc")
        top_chamfer = (recomposed
                       and self.top_run_type.currentText() == "Chamfer")
        bottom_chamfer = (recomposed
                          and self.bottom_run_type.currentText() == "Chamfer")

        self.top_run_type.setEnabled(recomposed)
        self.bottom_run_type.setEnabled(recomposed)
        self.top_radius.setEnabled(top_arc)
        self.bottom_radius.setEnabled(bottom_arc)
        self.top_chamfer_angle.setEnabled(top_chamfer)
        self.bottom_chamfer_angle.setEnabled(bottom_chamfer)
        self.top_chamfer_start.setEnabled(top_chamfer)
        self.bottom_chamfer_start.setEnabled(bottom_chamfer)
        self.chamfer_segments.setEnabled(top_chamfer or bottom_chamfer)

        self.hyperbolic.setEnabled(mode == "Hyperbolic")
        self.profile_segments.setEnabled(mode == "Custom Profile")

        # Both signed profiles are available in every mode, including blind
        # cuts: the complete bevel band is preserved, so the choice has an
        # immediate geometric effect even when its end collar is disabled.
        self.top_side.setEnabled(True)
        self.bottom_side.setEnabled(True)
        self.refresh()

    def refresh(self, *_):
        try:
            groups = [x for x in (getattr(self.app.scene, "selection", None) or ())
                      if isinstance(x, Group)]
            faces = _selected_faces(self.app.scene, groups)
            self.status.setText(f"Profile faces: {len(faces)} | Target groups: {len(groups)}")
            self.create.setEnabled(
                bool(faces) and len(groups) == 1
                and (self.cut_top.isChecked() or self.cut_bottom.isChecked()))
        except Exception as exc:
            self.status.setText(f"Selection error: {exc}")
            self.create.setEnabled(False)

    def _create(self):
        try:
            if not self.cut_top.isChecked() and not self.cut_bottom.isChecked():
                raise ValueError("Enable at least one end to cut.")
            top_side = 1.0 if self.top_side.currentIndex() == 0 else -1.0
            bottom_side = 1.0 if self.bottom_side.currentIndex() == 0 else -1.0
            _run(self.app, self.axis.currentText(), self.height.value(),
                 self.mode.currentText(),
                 self.top_radius.value(), self.chamfer_segments.value(),
                 self.profile_segments.value(), self.hyperbolic.value(),
                 top_side, bottom_side,
                 self.cut_top.isChecked(), self.cut_bottom.isChecked(),
                 self.top_gap.value() if self.use_top_gap.isChecked() else None,
                 bottom_fillet_radius=self.bottom_radius.value(),
                 top_run_type=self.top_run_type.currentText(),
                 bottom_run_type=self.bottom_run_type.currentText(),
                 top_chamfer_angle=self.top_chamfer_angle.value(),
                 bottom_chamfer_angle=self.bottom_chamfer_angle.value(),
                 top_chamfer_start=self.top_chamfer_start.value(),
                 bottom_chamfer_start=self.bottom_chamfer_start.value())
            QMessageBox.information(self.widget, PLUGIN_NAME,
                                    "The sculptural hole was created successfully.")
        except Exception as exc:
            traceback.print_exc()
            QMessageBox.warning(self.widget, PLUGIN_NAME, str(exc))
        self.refresh()


def setup(app):
    if not CORE_OK:
        QMessageBox.critical(None, PLUGIN_NAME,
                             f"IngeTrazo core is unavailable: {CORE_ERROR}")
        return
    try:
        panel = SculpturalHolePanel(app)
        dock = app.add_panel(PLUGIN_NAME, panel.widget, name="sculptural_hole")
        app.add_menu_action(
            "Sculptural Hole…", lambda: app.show_panel(dock),
            tip="Cut a target solid with an equatorial sculptural loft and bevel.")
        try:
            app.on_document_changed(panel.refresh)
        except Exception:
            pass
        panel.refresh()
    except Exception:
        traceback.print_exc()
        QMessageBox.critical(None, PLUGIN_NAME,
                             "Could not load the plugin.\n" + traceback.format_exc())
