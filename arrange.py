"""Where the documents go in the Arvest project: the playground's own rules (its
src/lib/scripts/workspace_editor/arrange.js, ported), so a project opened from Panoptic looks like one
made with the playground's "Open in a project".

- Each document gets a box of its image's shape, its longest side DOC_SIDE; the editor then fits the box
  to the document exactly (`fit_box`).
- `tile`: rows of equal height, filled to a width that makes the whole roughly square.
- `as_in_view`: the spatial view's picture kept (y turned down, as screens count it), the documents as
  far apart as they need not to cover each other.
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


def as_in_view(points, aspects, grid=False, side=DOC_SIDE, gap=GAP):
    """The spatial view's layout: `points` [(x, y)] as Panoptic has them (y up). In a grid, a cell becomes a
    document's place; otherwise the distances grow until the documents, at their median distance from
    their nearest neighbour, are side by side; boxes that would still cover each other are pushed apart."""
    if not points:
        return []
    if grid:
        k = side + gap
    else:
        k = (side + gap) / max(_median_nearest(points), 1e-9)
    boxes = []
    for (x, y), a in zip(points, aspects):
        w, h = box_of(a, side)
        boxes.append({'cx': x * k, 'cy': -y * k, 'width': w, 'height': h})
    if not grid:
        spread(boxes, gap)
        if len(boxes) <= SEPARATE_UP_TO:
            separate(boxes, gap)
    return _corners(boxes)


def _median_nearest(points):
    if len(points) < 2:
        return 1
    sample = points if len(points) <= 600 else points[::max(1, len(points) // 600)]
    nearest = []
    for i, (x, y) in enumerate(sample):
        best = math.inf
        for j, (u, v) in enumerate(points):
            if (u, v) != (x, y):
                best = min(best, math.hypot(u - x, v - y))
        if best < math.inf:
            nearest.append(best)
    if not nearest:
        return 1
    nearest.sort()
    return nearest[len(nearest) // 2]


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
