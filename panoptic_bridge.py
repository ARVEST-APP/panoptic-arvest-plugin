"""What the plugin needs from Panoptic beyond its plugin interface, read from Panoptic as it is
(no change to Panoptic): its loaded project (to import a folder, as "Local folder" does), a
property's values per image, the map a spatial view shows, and that view's grid layout.
"""
import json
import math
import sqlite3
from pathlib import Path

#: Tags saved by "Save the clusters in a new property" are named Clustering_<count>.<i>[.<j>…]
CLUSTER_TAG_PREFIX = 'Clustering_'


# ---------------------------------------------------------------------- the project

def find_project(base_path):
    """(the loaded Project whose folder this is, its name), or (None, None)."""
    from panoptic.routes.deps import get_panoptic
    panoptic = get_panoptic()
    if panoptic is None:
        return None, None
    target = Path(base_path).resolve()
    for state in panoptic.get_projects_state():
        if not state.loaded:
            continue
        project = panoptic.get_project(state.id)
        if project is not None and Path(project.folder).resolve() == target:
            return project, state.name
    return None, None


def import_folder(base_path, folder: str) -> bool:
    """Imports (or re-imports) a folder into the project, as "Add an image source › Local folder" does."""
    project, _ = find_project(base_path)
    if project is None:
        return False
    project.import_folder(str(folder))
    return True


# ---------------------------------------------------------------------- property values

def property_values(iface, prop, instances) -> dict:
    """sha1 -> the property's value for that image (the first instance's, when several), ready for
    Arvest: tags as their names (a cluster tag as its number), several as a list."""
    sha1_of = {i.id: i.sha1 for i in instances}
    sha1s = list(dict.fromkeys(sha1_of.values()))
    out = {}
    with iface._data_reader() as r:
        if prop.dtype in ('tag', 'multi_tags'):
            tags = {t.id: t.value for t in r.get_tags(list_id=prop.tag_list_id)} if prop.tag_list_id is not None else {}
            if prop.mode == 'sha1':
                rows = [(v.sha1, v.tag_id) for v in r.get_sha1_tag_values(property_id=prop.id, sha1=sha1s)]
            else:
                rows = [(sha1_of[v.instance_id], v.tag_id)
                        for v in r.get_instance_tag_values(property_id=prop.id, instance_id=list(sha1_of))]
            per = {}
            for sha1, tag_id in rows:
                if tag_id in tags:
                    per.setdefault(sha1, []).append(tags[tag_id])
            for sha1, names in per.items():
                values = [tag_value(n) for n in sorted(names)]
                out[sha1] = values[0] if len(values) == 1 else values
        elif prop.mode == 'sha1':
            for v in r.get_sha1_values(property_id=prop.id, sha1=sha1s):
                out.setdefault(v.sha1, _plain(v.value))
        else:
            for v in r.get_instance_values(property_id=prop.id, instance_id=list(sha1_of)):
                out.setdefault(sha1_of[v.instance_id], _plain(v.value))
    return {k: v for k, v in out.items() if v is not None and v != ''}


def tag_value(name: str):
    """A saved cluster's tag ("Clustering_4.2") as its number (2); "Clustering_4.0.1" as "0.1"; others as they are."""
    if name.startswith(CLUSTER_TAG_PREFIX) and '.' in name:
        rest = name.split('.', 1)[1]
        return int(rest) if rest.isdigit() else rest
    return name


def _plain(value):
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value


# ---------------------------------------------------------------------- spatial views

def spatial_views(base_path) -> list:
    """The spatial views shown in the project's tabs (as Panoptic last saved them):
    [{"tab", "map", "layout", "density", "spread"}]."""
    path = Path(base_path) / 'project.db'
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute('SELECT state FROM tab_data').fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    views = []
    for (state,) in rows:
        try:
            state = json.loads(state)
        except (TypeError, ValueError):
            continue
        shown = (state.get('views') or [])[:2 if state.get('splitView') else 1]   # the second only when split
        for view in shown:
            options = view.get('mapOptions') or {}
            if view.get('type') == 'map' and options.get('selectedMap') is not None:
                views.append({'tab': state.get('name') or '', 'map': options['selectedMap'],
                              'layout': options.get('layout') or 'scatter',
                              'density': options.get('gridDensity') or DEFAULT_GRID_DENSITY,
                              'spread': options.get('mapSpread') or 1})
    return views


# ---------------------------------------------------------------------- the grid layout
# Panoptic's own (panoptic_front/src/mixins/mapview/GridLayout.ts), so the columns and rows are
# the ones its spatial view shows in "grid" mode.

DEFAULT_GRID_DENSITY = 1.5
MAX_ASPECT = 4


def _round(x):
    return math.floor(x + 0.5)   # as JavaScript's Math.round


def grid_assignment(xs, ys, density=DEFAULT_GRID_DENSITY):
    """(cols, rows, col[], row[]): each point its own cell, keeping the projection's layout."""
    n = len(xs)
    col, row = [0] * n, [0] * n
    if n == 0:
        return 0, 0, col, row
    finite = [i for i in range(n) if math.isfinite(xs[i]) and math.isfinite(ys[i])]
    if finite:
        min_x, max_x = min(xs[i] for i in finite), max(xs[i] for i in finite)
        min_y, max_y = min(ys[i] for i in finite), max(ys[i] for i in finite)
    else:
        min_x = max_x = min_y = max_y = 0
    w, h = max_x - min_x, max_y - min_y
    aspect = 1
    if w > 0 and h > 0:
        aspect = min(MAX_ASPECT, max(1 / MAX_ASPECT, w / h))
    elif w > 0:
        aspect = MAX_ASPECT
    elif h > 0:
        aspect = 1 / MAX_ASPECT
    cells = max(n, math.ceil(n * max(1, density)))
    cols = max(1, min(cells, _round(math.sqrt(cells * aspect))))
    rows = math.ceil(cells / cols)

    u, v = [0.0] * n, [0.0] * n
    for i in range(n):
        x = xs[i] if math.isfinite(xs[i]) else (min_x + max_x) / 2
        y = ys[i] if math.isfinite(ys[i]) else (min_y + max_y) / 2
        u[i] = (x - min_x) / w * cols if w > 0 else cols / 2
        v[i] = (y - min_y) / h * rows if h > 0 else rows / 2

    order_u = sorted(range(n), key=lambda i: (u[i], v[i], i))
    order_v = sorted(range(n), key=lambda i: (v[i], u[i], i))
    is_low = [False] * n

    def partition(order, lo, hi):
        low = [p for p in order[lo:hi] if is_low[p]]
        high = [p for p in order[lo:hi] if not is_low[p]]
        order[lo:hi] = low + high

    stack = [(0, cols, 0, rows, 0, n)]
    while stack:
        c0, c1, r0, r1, lo, hi = stack.pop()
        count = hi - lo
        if count == 0:
            continue
        width, height = c1 - c0, r1 - r0
        if width * height == 1:
            col[order_u[lo]] = c0
            row[order_u[lo]] = r0
            continue
        split_cols = width >= height
        key = u if split_cols else v
        start = c0 if split_cols else r0
        length = width if split_cols else height
        across = height if split_cols else width
        mid = start + length // 2
        ordered = order_u if split_cols else order_v
        a, b = lo, hi
        while a < b:
            m = (a + b) >> 1
            if key[ordered[m]] < mid:
                a = m + 1
            else:
                b = m
        cap_low = (mid - start) * across
        cap_high = (start + length - mid) * across
        k = max(count - cap_high, min(a - lo, cap_low))
        for i in range(lo, lo + k):
            is_low[ordered[i]] = True
        partition(order_v if split_cols else order_u, lo, hi)
        for i in range(lo, lo + k):
            is_low[ordered[i]] = False
        if split_cols:
            stack.append((mid, c1, r0, r1, lo + k, hi))
            stack.append((c0, mid, r0, r1, lo, lo + k))
        else:
            stack.append((c0, c1, mid, r1, lo + k, hi))
            stack.append((c0, c1, r0, mid, lo, lo + k))
    return cols, rows, col, row


def map_positions(map_data, layout='scatter', density=DEFAULT_GRID_DENSITY, spread=1) -> dict:
    """sha1 -> (x, y) as the spatial view places it: the map's coordinates (times its spread) in
    "scatter" mode, the column and row of its cell in "grid" mode. Over the whole map, as the view does."""
    sha1s = map_data[0::3]
    xs = [float(x) for x in map_data[1::3]]
    ys = [float(y) for y in map_data[2::3]]
    if layout == 'grid':
        _, _, col, row = grid_assignment(xs, ys, density)
        return {s: (col[i], row[i]) for i, s in enumerate(sha1s)}
    return {s: (round(xs[i] * spread, 3), round(ys[i] * spread, 3)) for i, s in enumerate(sha1s)}
