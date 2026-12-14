"""Draws each arrow as right-angled lines that go around the boxes, never through them.

The work runs across the page: an arrow likes to leave a box on its right and arrive on the left.

For every arrow, routes with 0 to 4 bends are tried between the free sides of its two nodes. A
route is kept only if it touches no other node and no label, and comes no closer than ARROW_GAP to
any earlier arrow: arrows never touch or cross. The cheapest kept route wins (fewest bends, then
shortest). When no clean route exists the part is refused, because a messy diagram is worse than none.

Coordinates are points from the diagram's top-left corner; y grows downward.
"""

from . import theme

STUB_OUT = 7.0        # an arrow leaves its node straight for at least this long
STUB_IN = 9.0         # and arrives straight for at least this long, so the arrowhead shows
CLEARANCE = 3.0       # how close a line may pass to a box
ARROW_GAP = 3.0       # two different arrows never touch, cross, or run closer than this
ANSWER_PAD, ANSWER_H = 4.0, 9.6      # a decision's answer sits in a small pill this much wider than its word
ANSWER_GAP = 4.0      # room for another arrow's head and the answer outline
SIDES = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}

# What a route costs. A decision's top, bottom and right belong to its answers, so an arrow entering
# one anywhere but its left costs more than an extra bend; long detours around the diagram cost more than a bend too.
# A route that touches or crosses another arrow is never allowed at any cost (review finding F01).
BEND = 30.0
PER_POINT = 0.12
DECISION_SIDE_ENTRY = 45.0
SIDE_RANK = 8.0        # leaving by a less-liked side costs this much per place down the list


class Rect(object):
    def __init__(self, x0, y0, x1, y1):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1

    def inflate(self, d):
        return Rect(self.x0 - d, self.y0 - d, self.x1 + d, self.y1 + d)

    def overlaps(self, other):
        return self.x0 < other.x1 and other.x0 < self.x1 and self.y0 < other.y1 and other.y0 < self.y1

    def hit_by(self, a, b):
        """True when the straight line a-b (horizontal or vertical) passes through this rectangle."""
        if a[0] == b[0]:
            low, high = min(a[1], b[1]), max(a[1], b[1])
            return self.x0 < a[0] < self.x1 and low < self.y1 and self.y0 < high
        low, high = min(a[0], b[0]), max(a[0], b[0])
        return self.y0 < a[1] < self.y1 and low < self.x1 and self.x0 < high


class RouteError(Exception):
    pass


class Routed(object):
    """One finished arrow."""

    def __init__(self, edge, points, label_at=None):
        self.edge = edge
        self.points = points       # [(x, y), ...] from the source's side to the target's side
        self.label_at = label_at   # the Rect of the small pill holding a decision's answer, or None
        self.main = edge.main


def port(placed, side):
    """Where an arrow meets a node on the given side."""
    half_w, half_h = placed.w / 2.0, placed.h / 2.0
    dx, dy = SIDES[side]
    return (placed.cx + dx * half_w, placed.cy + dy * half_h)


class _Stuck(Exception):
    def __init__(self, edge):
        Exception.__init__(self)
        self.edge = edge


def route_all(diagram, edges):
    """Routes every edge of one part. Returns [Routed]; raises RouteError naming the arrow that cannot fit.

    Arrows are routed one by one, and each takes the sides of its nodes it uses. When one gets stuck
    because earlier arrows took the sides it needed, it is moved to the front and all are routed again.
    """
    def is_side_exit(edge):       # two nodes of one column: their arrow runs straight, so it goes first
        return _same_column(diagram.placed[edge.source], diagram.placed[edge.target])

    def key(edge):
        return (0 if is_side_exit(edge) else 1, 0 if edge.main else 1,
                diagram.placed[edge.source].node.index, edge.branch or 0)

    order = sorted(edges, key=key)
    first_free = sum(1 for edge in order if is_side_exit(edge))
    stuck_edge = None
    for _ in range(len(order) + 1):
        try:
            return _route_in_order(diagram, order)
        except _Stuck as stuck:
            stuck_edge = stuck.edge
            if order.index(stuck_edge) <= first_free:
                break
            order.remove(stuck_edge)
            order.insert(first_free, stuck_edge)
    raise RouteError('the arrow from "%s" to "%s" cannot be drawn without crossing a box. List the nodes in the '
                     'order they happen, move a step to another lane, or split the part.'
                     % (stuck_edge.source, stuck_edge.target))


def _route_in_order(diagram, order):
    obstacles = {}
    for node_id, placed in diagram.placed.items():
        obstacles[node_id] = placed.rect.inflate(CLEARANCE)
        for n, rect in enumerate(placed.label_rects):
            obstacles["label:%s:%d" % (node_id, n)] = rect.inflate(1.5)
    used = dict((node_id, set()) for node_id in diagram.placed)
    segments = []          # (a, b) of every arrow drawn so far
    routed = []
    for edge in order:
        best = _best_route(diagram, edge, obstacles, used, segments)
        if best is None:
            raise _Stuck(edge)
        points, exit_side, entry_side = best
        used[edge.source].add(exit_side)
        used[edge.target].add(entry_side)
        label_at = None
        if edge.label:
            label_at = _place_label(diagram, edge, points, exit_side, obstacles, segments)
            obstacles["answer:%s:%s" % (edge.source, edge.branch)] = label_at.inflate(ANSWER_GAP)
        segments.extend(zip(points, points[1:]))
        routed.append(Routed(edge, points, label_at))
    return routed


# ---------------------------------------------------------------- choosing a route

def _best_route(diagram, edge, obstacles, used, segments):
    source = diagram.placed[edge.source]
    target = diagram.placed[edge.target]
    exits = [s for s in _exit_sides(source, edge, target) if s not in used[edge.source]]
    entries = [s for s in _entry_sides(target, source) if s not in used[edge.target]]
    if _same_column(source, target):
        down = target.cy > source.cy
        straight = _search(diagram, edge, ["bottom" if down else "top"], ["top" if down else "bottom"],
                           obstacles, segments, most_bends=0)
        if straight is not None:
            return straight
    return _search(diagram, edge, exits, entries, obstacles, segments)


def _same_column(a, b):
    return abs(a.cx - b.cx) < 0.01


def _search(diagram, edge, exits, entries, obstacles, segments, most_bends=4):
    source = diagram.placed[edge.source]
    target = diagram.placed[edge.target]
    best = None          # (cost, points, exit side, entry side)
    for bends in range(most_bends + 1):
        for exit_side in exits:
            start = port(source, exit_side)
            out = SIDES[exit_side]
            for entry_side in entries:
                end = port(target, entry_side)
                inward = tuple(-v for v in SIDES[entry_side])
                for points in _shapes(diagram, start, out, end, inward, bends):
                    scored = _score(points, out, inward, edge, source, target, exit_side, entry_side,
                                    obstacles, segments, diagram)
                    if scored is None:
                        continue
                    cost = scored[0] + SIDE_RANK * exits.index(exit_side)
                    if best is None or cost < best[0]:
                        best = (cost, scored[1], exit_side, entry_side)
        # Every bend costs BEND, so a route with one more bend can no longer win once the best
        # cost is at or below that floor.
        if best is not None and best[0] <= BEND * (bends + 1):
            break
    if best is None:
        return None
    return best[1], best[2], best[3]


def _exit_sides(source, edge, target):
    """The sides an arrow may leave by, the liked one first: an answer leaves a decision toward the
    lane it goes to, so the decision's other sides stay free for its other answers."""
    if source.node.type == "decision" and abs(target.cy - source.cy) > 0.01:
        toward = "top" if target.cy < source.cy else "bottom"
        return [toward, "right", "bottom" if toward == "top" else "top"]
    return ["right", "bottom", "top"]


def _entry_sides(target, source):
    toward = "top" if source.cy < target.cy else "bottom"
    away = "bottom" if toward == "top" else "top"
    return ["left", toward, away]


def _shapes(diagram, a, out, b, inward, bends):
    """Candidate paths with this many bends from a (leaving along `out`) to b (arriving along `inward`)."""
    ax, ay = a
    bx, by = b
    rows = sorted(set(diagram.channel_ys + [ay + out[1] * 11.0, by - inward[1] * 11.0]))
    cols = sorted(set(diagram.channel_xs + [ax + out[0] * 11.0, bx - inward[0] * 11.0]))
    vertical_out, vertical_in = out[0] == 0, inward[0] == 0
    if bends == 0:
        yield [a, b]
    elif bends == 1:
        if vertical_out and not vertical_in:
            yield [a, (ax, by), b]
        if not vertical_out and vertical_in:
            yield [a, (bx, ay), b]
    elif bends == 2:
        if vertical_out and vertical_in:
            for y in rows:
                yield [a, (ax, y), (bx, y), b]
        if not vertical_out and not vertical_in:
            for x in cols:
                yield [a, (x, ay), (x, by), b]
    elif bends == 3:
        if vertical_out and not vertical_in:
            for y in rows:
                for x in cols:
                    yield [a, (ax, y), (x, y), (x, by), b]
        if not vertical_out and vertical_in:
            for x in cols:
                for y in rows:
                    yield [a, (x, ay), (x, y), (bx, y), b]
    elif bends == 4 and vertical_out and vertical_in:
        for y1 in rows:
            for x in cols:
                for y2 in rows:
                    yield [a, (ax, y1), (x, y1), (x, y2), (bx, y2), b]
    elif bends == 4 and not vertical_out and not vertical_in:
        for x1 in cols:
            for y in rows:
                for x2 in cols:
                    yield [a, (x1, ay), (x1, y), (x2, y), (x2, by), b]


def _score(points, out, inward, edge, source, target, exit_side, entry_side, obstacles, segments, diagram):
    points = _simplify(points)
    if len(points) < 2:
        return None
    first, last = _direction(points[0], points[1]), _direction(points[-2], points[-1])
    if first != out or last != inward:
        return None
    if _length(points[0], points[1]) < STUB_OUT - 0.01 or _length(points[-2], points[-1]) < STUB_IN - 0.01:
        return None
    for x, y in points:
        if not (diagram.left <= x <= diagram.width - 1.0 and 1.0 <= y <= diagram.bottom - 1.0):
            return None
    count = len(points) - 1
    for index, (a, b) in enumerate(zip(points, points[1:])):
        for key, rect in obstacles.items():
            if index == 0 and key == edge.source:
                continue
            if index == count - 1 and key == edge.target:
                continue
            if rect.hit_by(a, b):
                return None
    for a, b in zip(points, points[1:]):
        for c, d in segments:
            if _meets(a, b, c, d):
                return None
    bends = count - 1
    length = sum(_length(p, q) for p, q in zip(points, points[1:]))
    cost = bends * BEND + length * PER_POINT
    if target.node.type == "decision" and entry_side != "left":
        cost += DECISION_SIDE_ENTRY
    return cost, points


def _simplify(points):
    cleaned = [points[0]]
    for point in points[1:]:
        if abs(point[0] - cleaned[-1][0]) < 0.01 and abs(point[1] - cleaned[-1][1]) < 0.01:
            continue
        cleaned.append(point)
    changed = True
    while changed and len(cleaned) > 2:
        changed = False
        for i in range(1, len(cleaned) - 1):
            a, b, c = cleaned[i - 1], cleaned[i], cleaned[i + 1]
            if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                if _direction(a, b) == _direction(b, c):
                    del cleaned[i]
                    changed = True
                    break
                return []          # the path doubles back on itself
    for a, b in zip(cleaned, cleaned[1:]):
        if a[0] != b[0] and a[1] != b[1]:
            return []              # not a right-angled path
    return cleaned


def _direction(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    return ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))


def _length(a, b):
    return abs(b[0] - a[0]) + abs(b[1] - a[1])


def _meets(a, b, c, d):
    """True when two right-angled lines come within ARROW_GAP of each other: touching, crossing,
    or running alongside. Both are treated as thin boxes grown by the gap, which also catches a line
    that stops just short of another."""
    gap = ARROW_GAP
    return (min(a[0], b[0]) <= max(c[0], d[0]) + gap and min(c[0], d[0]) - gap <= max(a[0], b[0]) and
            min(a[1], b[1]) <= max(c[1], d[1]) + gap and min(c[1], d[1]) - gap <= max(a[1], b[1]))


# ---------------------------------------------------------------- a decision's answer label

def _place_label(diagram, edge, points, exit_side, obstacles, segments):
    """Keep the first clear position beside the line where it leaves the decision."""
    source = diagram.placed[edge.source]
    _, top, bottom = diagram.lanes[source.lane_index]
    font, size = theme.ANSWER
    w, h = theme.width(edge.label, font, size) + 2 * ANSWER_PAD, ANSWER_H
    x, y = points[0]
    if exit_side == "right":
        options = [Rect(x + 3, y - 2 - h, x + 3 + w, y - 2), Rect(x + 3, y + 2, x + 3 + w, y + 2 + h)]
    else:
        y0 = y - 1.0 - h if exit_side == "top" else y + 1.0
        options = [Rect(x + 3, y0, x + 3 + w, y0 + h), Rect(x - 3 - w, y0, x - 3, y0 + h)]
    # A vertical answer sits 1 pt from its own decision, inside the extra
    # clearance reserved for arrows. Its flags are separate obstacles.
    blocked = [source.rect if key == edge.source else box for key, box in obstacles.items()]
    # The numbered circles and question marks extend past the top left corners.
    for node in diagram.placed.values():
        if node.shape == "box":
            left, upper = node.rect.x0, node.rect.y0
            blocked.append(Rect(left - 6, upper - 6, left + 12, upper + 12))
    for rect in options:
        # The lanes are inside the page. Leave the frame and lane rules clear.
        if not (diagram.left <= rect.x0 and rect.x1 <= diagram.width - 1.0 and
                top + 1.0 <= rect.y0 and rect.y1 <= bottom - 1.0):
            continue
        if any(box.overlaps(rect) for box in blocked):
            continue
        padded = rect.inflate(ANSWER_GAP)
        if any(padded.hit_by(a, b) for a, b in segments):
            continue
        # Beside its own exit only the line and pill strokes need clearance.
        beside = rect.inflate(1.6)
        if not any(beside.hit_by(a, b) for a, b in zip(points, points[1:])):
            return rect
    raise RouteError('the decision "%s" has no clear space for the answer "%s". '
                     'Move the decision earlier, shorten the answer, or split the part.'
                     % (source.node.title, edge.label))
