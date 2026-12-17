"""Where the documents go in the Arvest project: the playground's own rules (its
src/lib/scripts/workspace_editor/arrange.js, ported), so a project opened from Panoptic looks like one
made with the playground's "Open in a project".

- Each document gets a box of its image's shape, its longest side DOC_SIDE; the editor then fits the box
  to the document exactly (`fit_box`).
- `tile`: rows of equal height, filled to a width that makes the whole roughly square.
- `as_in_view`: the spatial view's picture (y turned down, as screens count it), brought together: a
  grid without its empty rows and columns; a scatter normalized (outliers pulled in, empty stretches
  closed up) to a canvas the documents fill, then boxes that still cover each other pushed apart.
- `tile_groups`: each cluster tiled on its own, the clusters in rows, apart.
"""
import math

DOC_SIDE = 400
GAP = 40
MAX_SPREAD = 4
SEPARATE_UP_TO = 400   # pushing boxes apart costs n² per round: beyond, the view's spacing is kept as is


def _clamp(v, lo, hi):
    return min(hi, max(lo, v))


def box_of(aspect, side=DOC_SIDE):
    """A box of `aspect` (width / height), its longest side `side`."""
    a = _clamp(aspect if aspect and aspect > 0 else 1, 0.25, 4)
    return (side, round(side / a)) if a >= 1 else (round(side * a), side)


def tile(aspects, side=DOC_SIDE, gap=GAP, x0=0, y0=0):
    """Rows of equal height (side × 0.8), filled to a width that makes the block about square, a little
    wider than high. [{x, y, width, height}] in the documents' order, the block's top left at (x0, y0)."""
    h = round(side * 0.8)
    widths = [round(h * _clamp(a if a and a > 0 else 1, 0.25, 4)) for a in aspects]
    if not widths:
        return []
    area = sum((w + gap) * (h + gap) for w in widths)
    target = max(max(widths), math.sqrt(area * 1.5))
    out, x, y = [], 0, 0
    for w in widths:
        if x > 0 and x + w / 2 > target:   # a row ends once the next would pass the width by half of itself
            x, y = 0, y + h + gap
        out.append({'x': x0 + x, 'y': y0 + y, 'width': w, 'height': h})
        x += w + gap
    return out


def spread(boxes, gap=GAP, most=MAX_SPREAD):
    """Spaced out evenly: the centres moved away from their middle by the one factor (at most `most`) that
    keeps every pair apart, so the picture keeps its shape."""
    if len(boxes) < 2:
        return boxes
    s = 1
    for i in range(len(boxes)):
        a = boxes[i]
        for j in range(i + 1, len(boxes)):
            b = boxes[j]
            dx, dy = abs(a['cx'] - b['cx']), abs(a['cy'] - b['cy'])
            if dx < 1e-6 and dy < 1e-6:
                continue
            fx = ((a['width'] + b['width']) / 2 + gap) / dx if dx > 1e-6 else math.inf
            fy = ((a['height'] + b['height']) / 2 + gap) / dy if dy > 1e-6 else math.inf
            s = max(s, min(fx, fy))
    s = min(s, most)
    if s <= 1:
        return boxes
    mx = sum(b['cx'] for b in boxes) / len(boxes)
    my = sum(b['cy'] for b in boxes) / len(boxes)
    for b in boxes:
        b['cx'] = mx + (b['cx'] - mx) * s
        b['cy'] = my + (b['cy'] - my) * s
    return boxes


def separate(boxes, gap=GAP, iterations=80):
    """Push overlapping boxes ({cx, cy, width, height}) apart along the axis they overlap least."""
    for _ in range(iterations):
        moved = False
        for i in range(len(boxes)):
            a = boxes[i]
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                ox = (a['width'] + b['width']) / 2 + gap - abs(a['cx'] - b['cx'])
                oy = (a['height'] + b['height']) / 2 + gap - abs(a['cy'] - b['cy'])
                if ox <= 0 or oy <= 0:
                    continue
                moved = True
                if ox < oy or (a['cx'] == b['cx'] and a['cy'] == b['cy']):
                    s = -1 if a['cx'] < b['cx'] or a['cx'] == b['cx'] else 1
                    a['cx'] += s * ox / 2
                    b['cx'] -= s * ox / 2
                else:
                    s = -1 if a['cy'] < b['cy'] else 1
                    a['cy'] += s * oy / 2
                    b['cy'] -= s * oy / 2
        if not moved:
            break
    return boxes


def _corners(boxes, x0=0, y0=0):
    left = min(b['cx'] - b['width'] / 2 for b in boxes)
    top = min(b['cy'] - b['height'] / 2 for b in boxes)
    return [{'x': round(x0 + b['cx'] - b['width'] / 2 - left), 'y': round(y0 + b['cy'] - b['height'] / 2 - top),
             'width': b['width'], 'height': b['height']} for b in boxes]


#: How much of the canvas the documents of a spatial view cover, roughly, once brought together
FILL = 0.5
#: Each axis: this much of a point's place comes from its rank (the empty stretches of a map close up),
#: the rest from where it really is (its clumps stay clumps)
RANK_WEIGHT = 0.5


def _quantile(sorted_values, q):
    if not sorted_values:
        return 0
    i = (len(sorted_values) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (i - lo)


def _normalize_axis(values):
    """Values brought to about 0..1: the middle 90% of them spread over 0..1 (a few far ones cannot
    stretch the rest), blended with their rank (empty stretches close up), the far ones pulled to the edge."""
    n = len(values)
    if n == 1:
        return [0.5]
    ordered = sorted(values)
    lo, hi = _quantile(ordered, 0.05), _quantile(ordered, 0.95)
    if hi - lo < 1e-12:
        lo, hi = ordered[0], ordered[-1]
    width = hi - lo if hi - lo > 1e-12 else 1
    rank = {}
    for r, i in enumerate(sorted(range(n), key=lambda i: values[i])):
        rank[i] = r / (n - 1)
    out = []
    for i, v in enumerate(values):
        linear = _clamp((v - lo) / width, -0.1, 1.1)
        out.append((1 - RANK_WEIGHT) * linear + RANK_WEIGHT * rank[i])
    return out


def _compact_ranks(values):
    """Grid cells: the columns (or rows) used, numbered 0, 1, 2… in their order (the empty ones go)."""
    used = {v: n for n, v in enumerate(sorted(set(values)))}
    return [used[v] for v in values]


def as_in_view(points, aspects, grid=False, side=DOC_SIDE, gap=GAP):
    """The spatial view's layout, brought together: `points` [(x, y)] as Panoptic has them (y up).

    - Grid: each document in its cell, the empty rows and columns left out.
    - Otherwise: each axis normalized (_normalize_axis), the whole scaled so the documents cover about
      FILL of the canvas, its shape the view's (at most twice as wide as high, or the reverse); boxes that
      still cover each other are pushed apart."""
    if not points:
        return []
    cell = side + gap
    boxes = []
    if grid:
        cols = _compact_ranks([x for x, _ in points])
        rows = _compact_ranks([-y for _, y in points])   # y up in Panoptic, down on the canvas
        for c, r, a in zip(cols, rows, aspects):
            w, h = box_of(a, side)
            boxes.append({'cx': c * cell, 'cy': r * cell, 'width': w, 'height': h})
        return _corners(boxes)
    xs = _normalize_axis([x for x, _ in points])
    ys = _normalize_axis([-y for _, y in points])
    span_x = (max(x for x, _ in points) - min(x for x, _ in points)) or 1
    span_y = (max(y for _, y in points) - min(y for _, y in points)) or 1
    ratio = _clamp(span_x / span_y, 0.5, 2)
    area = len(points) * cell * cell / FILL
    width, height = math.sqrt(area * ratio), math.sqrt(area / ratio)
    for x, y, a in zip(xs, ys, aspects):
        w, h = box_of(a, side)
        boxes.append({'cx': x * width, 'cy': y * height, 'width': w, 'height': h})
    if len(boxes) <= SEPARATE_UP_TO:
        separate(boxes, gap)
    return _corners(boxes)


def tile_groups(groups_aspects, side=DOC_SIDE, gap=GAP):
    """Each group ([aspects]) tiled on its own, the groups placed in rows (twice the gap around each, as
    the playground keeps groups apart). [[{x, y, width, height}] per group]."""
    blocks = [tile(aspects, side, gap) for aspects in groups_aspects]
    sizes = [(max((b['x'] + b['width'] for b in block), default=0),
              max((b['y'] + b['height'] for b in block), default=0)) for block in blocks]
    between = gap * 4
    area = sum((w + between) * (h + between) for w, h in sizes)
    target = max([w for w, _ in sizes] + [math.sqrt(area * 1.5)])
    out, x, y, row_h = [], 0, 0, 0
    for block, (w, h) in zip(blocks, sizes):
        if x > 0 and x + w / 2 > target:
            x, y, row_h = 0, y + row_h + between, 0
        out.append([{**b, 'x': b['x'] + x, 'y': b['y'] + y} for b in block])
        x += w + between
        row_h = max(row_h, h)
    return out
