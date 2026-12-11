"""Geometric regressions for manual faces and obstacle-avoiding connections."""
import unittest

from PySide6.QtCore import QRectF

from bjvnet.gui.diagram import SIDES, adapt_manual_route, connection_point, move_route_segment, route_connection


class RoutingTests(unittest.TestCase):
    def assert_clear(self, route, rectangles):
        self.assertIsNotNone(route)
        points = route["points"]
        self.assertGreaterEqual(len(points), 2)
        for a, b in zip(points, points[1:]):
            self.assertTrue(a[0] == b[0] or a[1] == b[1], (a, b))
            for name, rect in rectangles.items():
                if a[0] == b[0]:
                    crosses = rect.left() < a[0] < rect.right() and max(min(a[1], b[1]), rect.top()) < min(max(a[1], b[1]), rect.bottom())
                else:
                    crosses = rect.top() < a[1] < rect.bottom() and max(min(a[0], b[0]), rect.left()) < min(max(a[0], b[0]), rect.right())
                self.assertFalse(crosses, (name, a, b))

    def test_all_sixteen_face_pairs_stay_outside_cards(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(240, 150, 120, 100),
                 "blocker": QRectF(130, 50, 80, 150)}
        for start in SIDES:
            for end in SIDES:
                with self.subTest(start=start, end=end):
                    route = route_connection(boxes, "a", "b", (start, end))
                    self.assert_clear(route, boxes)
                    self.assertEqual(route["sides"], (start, end))
                    for point, rect, side in ((route["points"][0], boxes["a"], start), (route["points"][-1], boxes["b"], end)):
                        anchor = connection_point(rect, side)
                        self.assertEqual(point, (anchor.x(), anchor.y()))
                    dx, dy = SIDES[start]
                    a, b = route["points"][:2]
                    self.assertGreater((b[0] - a[0]) * dx + (b[1] - a[1]) * dy, 0)
                    dx, dy = SIDES[end]
                    a, b = route["points"][-2:]
                    self.assertLess((b[0] - a[0]) * dx + (b[1] - a[1]) * dy, 0)

    def test_aligned_facing_ports_form_one_straight_segment(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(200, 0, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "left"))
        self.assertEqual(route["points"], [(100, 40), (200, 40)])

    def test_screenshot_layout_does_not_cross_windows_or_host(self):
        boxes = {"windows": QRectF(25, 150, 240, 115), "host": QRectF(390, 145, 265, 130),
                 "wsl": QRectF(390, 60, 260, 75), "router": QRectF(390, 292, 290, 250)}
        self.assert_clear(route_connection(boxes, "windows", "host"), boxes)
        self.assert_clear(route_connection(boxes, "windows", "host", ("bottom", "top")), boxes)

    def test_same_side_endpoints_go_around_an_obstacle(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(240, 0, 100, 80),
                 "blocker": QRectF(120, -30, 100, 100)}
        route = route_connection(boxes, "a", "b", ("right", "right"))
        self.assert_clear(route, boxes)
        self.assertGreater(len(route["points"]), 2)

    def test_enclosed_endpoint_has_no_path_through_the_covering_box(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(240, 0, 100, 80),
                 "cover": QRectF(210, -30, 160, 140)}
        self.assertIsNone(route_connection(boxes, "a", "b"))

    def test_close_and_negative_coordinates_still_route(self):
        boxes = {"a": QRectF(-100, -80, 100, 80), "b": QRectF(2, -80, 100, 80)}
        route = route_connection(boxes, "a", "b")
        self.assert_clear(route, boxes)
        self.assertEqual(len(route["points"]), 2)

    def test_unobstructed_dogleg_uses_the_middle_of_the_gap(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(300, 150, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "left"))
        self.assert_clear(route, boxes)
        self.assertEqual(route["points"][1:3], [(200, 40), (200, 190)])

    def test_same_side_route_leaves_space_outside_both_cards(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(0, 200, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "right"))
        self.assert_clear(route, boxes)
        self.assertEqual(route["points"][1:3], [(124, 40), (124, 240)])

    def test_manual_rail_moves_and_adapts_to_changed_ports(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(300, 150, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "left"))
        moved = move_route_segment(route, 1, 240, boxes, "a", "b")
        self.assert_clear(moved, boxes)
        self.assertEqual(moved["points"][0], route["points"][0])
        self.assertEqual(moved["points"][-1], route["points"][-1])
        boxes["a"].translate(0, 20)
        adapted = adapt_manual_route(moved, boxes, "a", "b")
        self.assert_clear(adapted, boxes)
        self.assertEqual(adapted["points"][1:3], [(240, 60), (240, 190)])

    def test_invalid_manual_rails_do_not_cross_boxes_or_reverse_faces(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(300, 150, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "left"))
        self.assertIsNone(move_route_segment(route, 1, 50, boxes, "a", "b"))
        boxes["obstacle"] = QRectF(230, 70, 30, 60)
        self.assertIsNone(move_route_segment(route, 1, 240, boxes, "a", "b"))

    def test_straight_run_can_be_pulled_into_a_detour_with_fixed_endpoints(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(300, 0, 100, 80)}
        route = route_connection(boxes, "a", "b", ("right", "left"))
        moved = move_route_segment(route, 0, 100, boxes, "a", "b")
        self.assert_clear(moved, boxes)
        self.assertEqual(len(moved["points"]), 6)
        self.assertEqual(moved["points"][0], route["points"][0])
        self.assertEqual(moved["points"][-1], route["points"][-1])

    def test_both_end_runs_of_an_elbow_can_be_adjusted(self):
        boxes = {"a": QRectF(0, 0, 100, 80), "b": QRectF(300, 200, 100, 80)}
        route = {"points": [(100, 40), (350, 40), (350, 200)], "sides": ("right", "top")}
        self.assert_clear(move_route_segment(route, 0, 100, boxes, "a", "b"), boxes)
        self.assert_clear(move_route_segment(route, 1, 250, boxes, "a", "b"), boxes)
