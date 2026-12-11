"""Native diagram geometry, interaction and orthogonal connection routing."""
from heapq import heappop, heappush
from itertools import count
from math import ceil, floor

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QApplication, QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsView

BLUE = QColor("#2865aa")
MUTED = QColor("#708299")
SIDES = {"right": (1, 0), "bottom": (0, 1), "left": (-1, 0), "top": (0, -1)}


def connection_point(rect, side):
    dx, dy = SIDES[side]
    return QPointF(rect.center().x() + dx * rect.width() / 2,
                   rect.center().y() + dy * rect.height() / 2)


def route_is_clear(route, rectangles, source, target):
    """Check endpoint directions, orthogonality and actual body intersections."""
    points = route["points"]
    if len(points) < 2:
        return False
    for index, id, side in ((0, source, route["sides"][0]), (-1, target, route["sides"][1])):
        anchor = connection_point(rectangles[id], side)
        if points[index] != (anchor.x(), anchor.y()):
            return False
    for a, b, side in ((points[0], points[1], route["sides"][0]), (points[-1], points[-2], route["sides"][1])):
        dx, dy = SIDES[side]
        if (b[0] - a[0]) * dx + (b[1] - a[1]) * dy <= 0:
            return False
    for a, b in zip(points, points[1:]):
        if a[0] != b[0] and a[1] != b[1]:
            return False
        for rect in rectangles.values():
            if a[0] == b[0]:
                crossing = rect.left() < a[0] < rect.right() and max(min(a[1], b[1]), rect.top()) < min(max(a[1], b[1]), rect.bottom())
            else:
                crossing = rect.top() < a[1] < rect.bottom() and max(min(a[0], b[0]), rect.left()) < min(max(a[0], b[0]), rect.right())
            if crossing:
                return False
    return True


def adapt_manual_route(route, rectangles, source, target):
    """Keep edited interior runs while the ports at both ends move or resize."""
    if len(route["points"]) < 4:
        return None
    points = list(route["points"])
    for index, neighbor, id, side in ((0, 1, source, route["sides"][0]), (-1, -2, target, route["sides"][1])):
        anchor = connection_point(rectangles[id], side)
        points[index] = (anchor.x(), anchor.y())
        x, y = points[neighbor]
        points[neighbor] = (x, anchor.y()) if SIDES[side][0] else (anchor.x(), y)
    updated = {"points": points, "sides": route["sides"]}
    return updated if route_is_clear(updated, rectangles, source, target) else None


def move_route_segment(route, index, coordinate, rectangles, source, target):
    """Move a run perpendicular to itself, adding endpoint stubs if needed."""
    if not 0 <= index < len(route["points"]) - 1:
        return None
    points = list(route["points"])
    a, b = points[index:index + 2]
    horizontal = a[1] == b[1]
    length = abs(b[0] - a[0]) + abs(b[1] - a[1])
    lead = min(20, length / 3)
    if len(points) == 2:
        dx, dy = SIDES[route["sides"][0]]
        first = (a[0] + dx * lead, a[1] + dy * lead)
        last = (b[0] - dx * lead, b[1] - dy * lead)
        points = ([a, first, (first[0], coordinate), (last[0], coordinate), last, b] if horizontal
                  else [a, first, (coordinate, first[1]), (coordinate, last[1]), last, b])
    elif index == 0:
        dx, dy = SIDES[route["sides"][0]]
        stub = (a[0] + dx * lead, a[1] + dy * lead)
        points = ([a, stub, (stub[0], coordinate), (b[0], coordinate)] if horizontal
                  else [a, stub, (coordinate, stub[1]), (coordinate, b[1])]) + points[2:]
    elif index == len(points) - 2:
        dx, dy = SIDES[route["sides"][1]]
        stub = (b[0] + dx * lead, b[1] + dy * lead)
        points = points[:-2] + ([(a[0], coordinate), (stub[0], coordinate), stub, b] if horizontal
                               else [(coordinate, a[1]), (coordinate, stub[1]), stub, b])
    elif horizontal:
        points[index:index + 2] = [(a[0], coordinate), (b[0], coordinate)]
    else:
        points[index:index + 2] = [(coordinate, a[1]), (coordinate, b[1])]
    moved = {"points": points, "sides": route["sides"]}
    return moved if route_is_clear(moved, rectangles, source, target) else None


def route_connection(rectangles, source, target, sides=("auto", "auto")):
    """Find an orthogonal route outside card interiors and the selected faces.

    A sparse visibility grid uses obstacle boundaries rather than every pixel.
    Multi-source A* compares all allowed faces in one search and penalizes bends.
    No route is returned when a requested endpoint is enclosed by another card.
    """
    clearance, lead, bend_cost = 4, 6, 30
    obstacles = {key: (r.left() - clearance, r.top() - clearance,
                       r.right() + clearance, r.bottom() + clearance)
                 for key, r in rectangles.items()}
    directions = list(SIDES.values())

    def crosses(p, q, rect):
        left, top, right, bottom = rect
        if p[0] == q[0]:
            return left < p[0] < right and max(min(p[1], q[1]), top) < min(max(p[1], q[1]), bottom)
        return top < p[1] < bottom and max(min(p[0], q[0]), left) < min(max(p[0], q[0]), right)

    # Facing, aligned endpoints need no escape stubs, including narrow gaps.
    # Use actual bodies here; clearance remains a routing preference elsewhere.
    direct = []
    for first in SIDES if sides[0] == "auto" else (sides[0],):
        for last in SIDES if sides[1] == "auto" else (sides[1],):
            dx, dy = SIDES[first]
            if SIDES[last] != (-dx, -dy):
                continue
            a, b = connection_point(rectangles[source], first), connection_point(rectangles[target], last)
            if not ((a.x() == b.x() if dy else a.y() == b.y()) and (b.x() - a.x()) * dx + (b.y() - a.y()) * dy > 0):
                continue
            start, end = (a.x(), a.y()), (b.x(), b.y())
            if not any(crosses(start, end, (r.left(), r.top(), r.right(), r.bottom())) for r in rectangles.values()):
                direct.append((abs(b.x() - a.x()) + abs(b.y() - a.y()), first, last, start, end))
    if direct:
        _, first, last, start, end = min(direct)
        return {"points": [start, end], "sides": (first, last)}

    endpoints = []
    for id, choice in ((source, sides[0]), (target, sides[1])):
        candidates = []
        for side in SIDES if choice == "auto" else (choice,):
            point = connection_point(rectangles[id], side)
            anchor = (point.x(), point.y())
            dx, dy = SIDES[side]
            escape = (anchor[0] + dx * lead, anchor[1] + dy * lead)
            if not any(crosses(anchor, escape, rect) for key, rect in obstacles.items() if key != id):
                candidates.append((side, anchor, escape))
        endpoints.append(candidates)
    if not all(endpoints):
        return None
    xs = {v for rect in obstacles.values() for v in (rect[0], rect[2])}
    ys = {v for rect in obstacles.values() for v in (rect[1], rect[3])}
    for candidates in endpoints:
        for _, _, point in candidates:
            xs.add(point[0])
            ys.add(point[1])
    xs.update((min(xs) - 20, max(xs) + 20))
    ys.update((min(ys) - 20, max(ys) + 20))
    xs, ys = sorted(xs), sorted(ys)
    x_index, y_index = {x: i for i, x in enumerate(xs)}, {y: i for i, y in enumerate(ys)}
    goals = {}
    for side, anchor, point in endpoints[1]:
        goals[(x_index[point[0]], y_index[point[1]])] = (side, anchor)
    free_cache, edge_cache = {}, {}

    def free(x, y):
        return not any(left < x < right and top < y < bottom for left, top, right, bottom in obstacles.values())

    def vertex_free(i, j):
        if (i, j) not in free_cache:
            free_cache[(i, j)] = free(xs[i], ys[j])
        return free_cache[(i, j)]

    def heuristic(i, j):
        return min(abs(xs[i] - xs[x]) + abs(ys[j] - ys[y]) for x, y in goals) + lead

    queue, distance, parent, origin = [], {}, {}, {}
    serial = count()
    for side, anchor, point in endpoints[0]:
        i, j = x_index[point[0]], y_index[point[1]]
        if not vertex_free(i, j):
            continue
        state = (i, j, directions.index(SIDES[side]))
        distance[state], parent[state], origin[state] = lead, None, (side, anchor)
        heappush(queue, (lead + heuristic(i, j), lead, next(serial), state))
    best_cost, best = float("inf"), None
    while queue:
        estimate, cost, _, state = heappop(queue)
        if estimate >= best_cost:
            break
        if cost != distance[state]:
            continue
        i, j, direction = state
        if (i, j) in goals:
            side, anchor = goals[(i, j)]
            final_direction = (directions.index(SIDES[side]) + 2) % 4
            if direction != (final_direction + 2) % 4:
                total = cost + lead + (bend_cost if direction != final_direction else 0)
                if total < best_cost:
                    best_cost, best = total, (state, side, anchor)
        for next_direction, (di, dj) in enumerate(directions):
            ni, nj = i + di, j + dj
            if next_direction == (direction + 2) % 4 or not (0 <= ni < len(xs) and 0 <= nj < len(ys)):
                continue
            if not vertex_free(ni, nj):
                continue
            edge = tuple(sorted(((i, j), (ni, nj))))
            if edge not in edge_cache:
                edge_cache[edge] = free((xs[i] + xs[ni]) / 2, (ys[j] + ys[nj]) / 2)
            if not edge_cache[edge]:
                continue
            next_state = (ni, nj, next_direction)
            new_cost = cost + abs(xs[ni] - xs[i]) + abs(ys[nj] - ys[j]) + (bend_cost if direction != next_direction else 0)
            if new_cost < distance.get(next_state, float("inf")):
                distance[next_state], parent[next_state], origin[next_state] = new_cost, state, origin[state]
                heappush(queue, (new_cost + heuristic(ni, nj), new_cost, next(serial), next_state))
    if best is None:
        return None
    state, end_side, end_anchor = best
    start_side, start_anchor = origin[state]
    points = [end_anchor]
    while state is not None:
        points.append((xs[state[0]], ys[state[1]]))
        state = parent[state]
    points.append(start_anchor)
    points.reverse()
    simplified = []
    for point in points:
        if simplified and simplified[-1] == point:
            continue
        while len(simplified) >= 2 and ((simplified[-2][0] == simplified[-1][0] == point[0]) or
                                      (simplified[-2][1] == simplified[-1][1] == point[1])):
            simplified.pop()
        simplified.append(point)
    route = {"points": simplified, "sides": (start_side, end_side)}
    # Prefer the middle of an unobstructed gap over a rail hugging one card.
    dx, dy = SIDES[start_side]
    if SIDES[end_side] in ((-dx, -dy), (dx, dy)):
        a, b = simplified[0], simplified[-1]
        if start_side == end_side:
            first, last, direction = (a[0], b[0], dx) if dx else (a[1], b[1], dy)
            middle = (max(first, last) if direction > 0 else min(first, last)) + direction * 24
        else:
            middle = (a[0] + b[0]) / 2 if dx else (a[1] + b[1]) / 2
        points = [a, (middle, a[1]), (middle, b[1]), b] if dx else [a, (a[0], middle), (b[0], middle), b]
        centered = {"points": points, "sides": route["sides"]}
        if route_is_clear(centered, rectangles, source, target):
            return centered
    return route


class ConnectionItem(QGraphicsPathItem):
    """Clickable connection; leave the endpoint circles available to the cards."""
    def __init__(self, key, picked):
        super().__init__()
        self.key, self.picked = key, picked
        self.port_points = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("클릭하면 꺾임 조절 손잡이를 표시합니다.")

    def boundingRect(self):
        # QGraphicsPathItem can derive its bounds from virtual shape(). Our
        # hit shape excludes port circles and can be empty for short links;
        # painting must still cover the complete path, including both ends.
        if self.path().isEmpty():
            return QRectF()
        margin = max(8, self.pen().widthF() / 2 + 1)
        return self.path().controlPointRect().adjusted(-margin, -margin, margin, margin)

    def shape(self):
        stroker = QPainterPathStroker()
        stroker.setWidth(12)
        shape = stroker.createStroke(self.path())
        ends = QPainterPath()
        ends.setFillRule(Qt.FillRule.WindingFill)
        if not self.path().isEmpty():
            for fraction in (0, 1):
                ends.addEllipse(self.path().pointAtPercent(fraction), 12, 12)
        for point in self.port_points:
            ends.addEllipse(point, 10, 10)
        return shape.subtracted(ends)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked(self.key)
            event.accept()
        else:
            event.ignore()


class BendHandle(QGraphicsRectItem):
    """Drag one interior run in fixed steps; its two ports stay attached."""
    def __init__(self, key, index, moved, finished):
        super().__init__(-5, -5, 10, 10)
        self.key, self.index, self.moved = key, index, moved
        self.finished = finished
        self.horizontal = False
        self.coordinate = 0
        self.grid_step = 20
        self.drag_start = None
        self.route = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setPen(QPen(BLUE, 1.5))
        self.setBrush(QColor("white"))
        self.setZValue(20)
        self.setToolTip("드래그: 선의 꺾이는 위치 조절")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = (event.scenePos(), self.coordinate, self.pos(), self.route)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            origin, coordinate, position, route = self.drag_start
            delta = event.scenePos() - origin
            shift = delta.y() if self.horizontal else delta.x()
            value = coordinate + round(shift / self.grid_step) * self.grid_step
            if self.moved(self.key, self.index, value, route):
                self.setPos(QPointF(position.x(), value) if self.horizontal else QPointF(value, position.y()))
            event.accept()

    def mouseReleaseEvent(self, event):
        self.drag_start = None
        event.accept()
        self.finished()


class DiagramBox(QGraphicsRectItem):
    """Own interactive geometry; resizing never changes the lab configuration."""
    def __init__(self, rect, entity, changed, minimum, parent=None):
        super().__init__(QRectF(0, 0, rect.width(), rect.height()), parent)
        self.entity = entity
        self.observed_label = '미조회'
        self.observed_color = QColor('#788594')
        self.observation_tip_base = None
        self.connected = False
        self.attachment_side = None
        self.side_selected = None
        self.entity_selected = None
        self.field_edited = None
        self.editable_fields = {}
        self.changed = None
        self.minimum = minimum
        self.resize_start = None
        self.grid_step = 20
        self.dragging = False
        self.align_geometry = None
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsFocusable |
                      QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges |
                      QGraphicsItem.GraphicsItemFlag.ItemSendsScenePositionChanges)
        self.setPos(rect.topLeft())
        self.setAcceptHoverEvents(True)
        self.changed = changed
        self.setData(0, entity["id"])

    def resize_handle(self):
        return QRectF(self.rect().right() - 14, self.rect().bottom() - 14, 14, 14)

    def paint_observation(self, painter, rect):
        painter.save()
        painter.setFont(QFont(QApplication.font().family(), 8))
        width = min(rect.width(), painter.fontMetrics().horizontalAdvance(self.observed_label) + 18)
        badge = QRectF(rect.right() - width, rect.top(), width, rect.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.observed_color)
        painter.drawEllipse(QPointF(badge.left() + 4, badge.center().y()), 3, 3)
        painter.setPen(self.observed_color)
        label = painter.fontMetrics().elidedText(self.observed_label, Qt.TextElideMode.ElideRight, max(0, int(width - 13)))
        painter.drawText(badge.adjusted(13, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.restore()
        return width + 8

    def paint_handle(self, painter):
        rect = self.rect()
        painter.setPen(QPen(QColor("#8ba4bf"), 1.2))
        for offset in (4, 8, 12):
            painter.drawLine(QPointF(rect.right() - offset, rect.bottom() - 3),
                             QPointF(rect.right() - 3, rect.bottom() - offset))

    def paint_attachment_points(self, painter):
        if self.connected:
            painter.setPen(QPen(BLUE, 1.3))
            for side in SIDES:
                painter.setBrush(BLUE if side == self.attachment_side else QColor("white"))
                painter.drawEllipse(connection_point(self.rect(), side), 4, 4)

    def boundingRect(self):
        return super().boundingRect().adjusted(-6, -6, 6, 6)

    def shape(self):
        shape = super().shape()
        if getattr(self, "connected", False):
            handles = QPainterPath()
            for side in SIDES:
                handles.addEllipse(connection_point(self.rect(), side), 6, 6)
            shape = shape.united(handles)
        return shape

    def hoverMoveEvent(self, event):
        self.setCursor(Qt.CursorShape.SizeFDiagCursor if self.resize_handle().contains(event.pos())
                       else Qt.CursorShape.IBeamCursor if any(self.field_rects()[key].contains(event.pos()) for key in self.editable_fields)
                       else Qt.CursorShape.OpenHandCursor)
        super().hoverMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.resize_handle().contains(event.pos()):
            for key, pointers in self.editable_fields.items():
                if self.field_rects()[key].contains(event.pos()):
                    self.dragging = False
                    self.field_edited(pointers)
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if self.connected and event.button() == Qt.MouseButton.LeftButton:
            for side in SIDES:
                if (event.pos() - connection_point(self.rect(), side)).manhattanLength() <= 9:
                    self.side_selected(self.entity["id"], side)
                    event.accept()
                    return
        if event.button() == Qt.MouseButton.LeftButton and self.entity_selected:
            self.entity_selected(self.entity["id"])
        if event.button() == Qt.MouseButton.LeftButton and self.resize_handle().contains(event.pos()):
            self.resize_start = (event.scenePos(), self.rect().size())
            if self.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsSelectable:
                self.scene().clearSelection()
                self.setSelected(True)
            event.accept()
        else:
            self.dragging = event.button() == Qt.MouseButton.LeftButton
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.resize_start is None:
            super().mouseMoveEvent(event)
            return
        origin, size = self.resize_start
        delta = event.scenePos() - origin
        step = self.grid_step
        width = max(ceil(self.minimum[0] / step) * step, round((size.width() + delta.x()) / step) * step)
        height = max(ceil(self.minimum[1] / step) * step, round((size.height() + delta.y()) / step) * step)
        # A namespace must continue to enclose its children. Individual cards
        # stay in that namespace; changing a layout never changes membership.
        for child in self.childItems():
            bounds = child.mapRectToParent(child.boundingRect())
            width = max(width, ceil((bounds.right() + 10) / step) * step)
            height = max(height, ceil((bounds.bottom() + 10) / step) * step)
        parent = self.parentItem()
        if parent:
            content = parent.content_rect()
            width = min(width, floor((content.right() - self.pos().x()) / step) * step)
            height = min(height, floor((content.bottom() - self.pos().y()) / step) * step)
        rect = QRectF(0, 0, width, height)
        if self.align_geometry:
            _, rect = self.align_geometry(self, self.pos(), rect, True)
        if rect != self.rect():
            self.setRect(rect)
            self.changed()
        event.accept()

    def mouseReleaseEvent(self, event):
        self.dragging = False
        if self.resize_start is not None:
            self.resize_start = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            parent = self.parentItem()
            if self.dragging:
                step = self.grid_step
                value = QPointF(round(value.x() / step) * step, round(value.y() / step) * step)
                if parent:
                    content = parent.content_rect()
                    left, top = ceil(content.left() / step) * step, ceil(content.top() / step) * step
                    right = floor((content.right() - self.rect().width()) / step) * step
                    bottom = floor((content.bottom() - self.rect().height()) / step) * step
                    value = QPointF(max(left, min(value.x(), right)) if left <= right else self.pos().x(),
                                    max(top, min(value.y(), bottom)) if top <= bottom else self.pos().y())
                if self.align_geometry:
                    value, _ = self.align_geometry(self, value, self.rect(), False)
            if parent:
                content = parent.content_rect()
                value = QPointF(max(content.left(), min(value.x(), content.right() - self.rect().width())),
                                max(content.top(), min(value.y(), content.bottom() - self.rect().height())))
            return value
        result = super().itemChange(change, value)
        if change in (QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged,
                      QGraphicsItem.GraphicsItemChange.ItemScenePositionHasChanged) and self.changed:
            self.changed()
        return result


class NamespaceBox(DiagramBox):
    """A movable namespace container whose child cards travel together."""
    def __init__(self, rect, entity, color, changed, notes=()):
        self.notes = tuple(notes)
        self.header_height = 40 + len(self.notes) * 20 if self.notes else 28
        super().__init__(rect, entity, changed, (200, self.header_height + 30))
        self.title = entity["name"]
        self.color = QColor(color)
        self.setZValue(-3)
        self.setToolTip("\n".join((self.title, entity["role"], *self.notes, "제목·빈 공간 드래그: 그룹 이동", "오른쪽 아래 손잡이: 크기 조절")))

    def content_rect(self):
        return self.rect().adjusted(8, self.header_height + 8, -8, -8)

    def caption_rects(self):
        return (QRectF(12, 4, self.rect().width() - 24, 22),
                *(QRectF(15, 30 + index * 20, self.rect().width() - 30, 20) for index in range(len(self.notes))))

    def field_rects(self):
        return dict(zip(('name', *(f'note:{i}' for i in range(len(self.notes)))), self.caption_rects()))

    def paint(self, painter, option, widget=None):
        painter.setPen(QPen(BLUE if self.isSelected() else self.color, 2 if self.isSelected() else 1))
        painter.setBrush(QColor("#fcfefd"))
        painter.drawRect(self.rect())
        painter.fillRect(QRectF(0, 0, self.rect().width(), self.header_height), QColor("#eaf3ff") if self.isSelected() else QColor("#f0f5fa"))
        badge_width = self.paint_observation(painter, QRectF(self.rect().right() - 125, 5, 110, 22))
        font = QFont(QApplication.font().family(), 11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#223c55"))
        title_rect = self.rect().adjusted(15, 6, -15 - badge_width, 0)
        title = painter.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, max(0, int(title_rect.width())))
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, title)
        painter.setFont(QFont(QApplication.font().family(), 9))
        painter.setPen(MUTED)
        for index, note in enumerate(self.notes):
            text = painter.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, max(0, int(self.rect().width() - 30)))
            painter.drawText(QRectF(15, 30 + index * 20, self.rect().width() - 30, 20),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        self.paint_handle(painter)
        self.paint_attachment_points(painter)


class TopologyItem(DiagramBox):
    """A selectable node/port with a role, name and configured addresses."""
    def __init__(self, entity, rect, changed, compact=False, parent=None):
        super().__init__(rect, entity, changed, (110, 75) if compact else (160, 100), parent)
        self.compact = compact
        self.setZValue(2)
        self.setToolTip(f"{entity['name']}\n{entity['role']}\n{entity['namespace']}\n실제 상태: 조회하지 않음")

    def field_rects(self):
        pad = 10 if self.compact else 13
        width = self.rect().width() - pad * 2
        return {'role': QRectF(pad, 6, width, 36), 'name': QRectF(pad, 43, width, 25),
                'addresses': QRectF(pad, 72, width, self.rect().height() - 76)}

    def paint(self, painter, option, widget=None):
        rect = self.rect()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(BLUE if self.isSelected() else QColor("#cbd9e8"), 2 if self.isSelected() else 1))
        painter.setBrush(QColor("#edf5ff") if self.isSelected() else QColor("#ffffff"))
        painter.drawRoundedRect(rect, 7, 7)
        fields = self.field_rects()
        badge_width = self.paint_observation(painter, fields['name'])
        painter.setFont(QFont(QApplication.font().family(), 8 if self.compact else 9))
        painter.setPen(MUTED)
        painter.drawText(fields['role'],
                         Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, self.entity["role"])
        font = QFont(QApplication.font().family(), 10 if self.compact else 11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#223c55"))
        name_rect = fields['name'].adjusted(0, 0, -badge_width, 0)
        name = painter.fontMetrics().elidedText(self.entity['name'], Qt.TextElideMode.ElideRight, max(0, int(name_rect.width())))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        if not self.compact:
            addresses = [f["value"] for f in self.entity["fields"]
                         if f["label"] in ("설정된 IP/마스크", "설정된 Windows IP")]
            painter.setFont(QFont(QApplication.font().family(), 9))
            painter.setPen(QColor("#4d7094"))
            painter.drawText(fields['addresses'],
                             Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, " · ".join(addresses))
        self.paint_handle(painter)
        self.paint_attachment_points(painter)


class TopologyView(QGraphicsView):
    """Native scene navigation: scrolling, hand panning, zoom and fit."""
    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor("#f6f8fb"))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMinimumSize(440, 450)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.15 if event.angleDelta().y() > 0 else 1 / 1.15)
            event.accept()
        else:
            super().wheelEvent(event)

    def zoom(self, factor):
        if .35 <= self.transform().m11() * factor <= 2.5:
            self.scale(factor, factor)

    def fit(self):
        self.fitInView(self.sceneRect().adjusted(-12, -12, 12, 12), Qt.AspectRatioMode.KeepAspectRatio)
