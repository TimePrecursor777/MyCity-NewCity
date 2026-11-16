"""The map canvas: draws roads and zones, colours them by the active layer."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QPainterPath, QPen, QBrush, QPainter, QFont
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsPathItem, QGraphicsEllipseItem, \
    QGraphicsSimpleTextItem

from ..core.city import City

CLASS_COLOURS = {
    "motorway": "#6a4ea3", "trunk": "#9c5a2e", "arterial": "#d07a24", "collector": "#b89c1d",
    "local": "#8b9099", "path": "#3e9a5c", "connector": "#b7bcc4",
}
CLASS_WIDTH = {"motorway": 4.5, "trunk": 4.0, "arterial": 3.2, "collector": 2.4, "local": 1.4, "path": 1.0,
               "connector": 0.8}

# Layers: key -> (label, legend)
LAYERS = {
    "class": ("Road type", [(c, k.title()) for k, c in CLASS_COLOURS.items() if k != "connector"]),
    "vc": ("Congestion (volume ÷ capacity)", [("#2e9e5b", "Free-flowing, under 60%"), ("#c9b11d", "Busy, 60–85%"),
                                              ("#e07a1f", "Near capacity, 85–100%"), ("#cf2f2f", "Over capacity"),
                                              ("#7a1020", "Gridlock, over 120%")]),
    "flow": ("Traffic volume", [("#cfd8e3", "Quiet"), ("#2f6fb5", "Busy"), ("#0b2f66", "Busiest roads")]),
    "lanes": ("Lanes each way", [("#b9c2cc", "1"), ("#5d8fc9", "2"), ("#1f4f99", "3+")]),
    "speed": ("Speed limit", [("#3e9a5c", "30–40 km/h"), ("#c9b11d", "50 km/h"), ("#e07a1f", "60–80 km/h"),
                              ("#cf2f2f", "100 km/h")]),
    "risk": ("Crash risk", [("#d8dde3", "Low"), ("#e0902a", "Medium"), ("#b3202a", "Highest")]),
    "changes": ("Optimiser changes", [("#1f9e57", "New road"), ("#cf2f2f", "Closed road (dashed)"),
                                      ("#2f6fb5", "Lanes changed"), ("#8a4fc0", "Speed limit changed"),
                                      ("#b9c2cc", "Unchanged")]),
}


def _ramp(stops, t):
    t = max(0.0, min(1.0, t))
    for (a, ca), (b, cb) in zip(stops[:-1], stops[1:]):
        if t <= b:
            u = (t - a) / max(b - a, 1e-9)
            A, B = QColor(ca), QColor(cb)
            return QColor(int(A.red() + (B.red() - A.red()) * u), int(A.green() + (B.green() - A.green()) * u),
                          int(A.blue() + (B.blue() - A.blue()) * u))
    return QColor(stops[-1][1])


class MapView(QGraphicsView):
    roadClicked = Signal(int)
    zoneClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#f4f6f3"))
        self.city: City | None = None
        self.base: City | None = None
        self.road_items: dict[int, QGraphicsPathItem] = {}
        self.ghost_items: list = []
        self.zone_items: dict[int, QGraphicsEllipseItem] = {}
        self.layer = "class"
        self.road_values: dict[str, dict[int, float]] = {}   # layer -> road id -> value
        self.show_zones = True
        self.show_connectors = False
        self.selected: tuple[str, int] | None = None
        self.changed: dict[int, str] = {}
        self._press = None

    # ---- building ------------------------------------------------------
    def set_city(self, city: City, base: City | None = None, fit=True):
        self.city, self.base = city, base
        self.rebuild(fit)

    def rebuild(self, fit=False):
        sc = self.scene()
        sc.clear()
        self.road_items.clear(); self.zone_items.clear(); self.ghost_items.clear()
        if not self.city:
            return
        net = self.city.network
        for r in net.roads.values():
            item = QGraphicsPathItem(self._path(r))
            item.setData(0, ("road", r.id))
            item.setZValue({"motorway": 5, "trunk": 4, "arterial": 3, "collector": 2}.get(r.kind, 1))
            sc.addItem(item)
            self.road_items[r.id] = item
        # roads present in the base city but removed in this one
        if self.base:
            for r in self.base.network.roads.values():
                if r.id not in net.roads:
                    g = QGraphicsPathItem(self._path(r, self.base))
                    g.setData(0, ("ghost", r.id))
                    g.setZValue(6)
                    sc.addItem(g)
                    self.ghost_items.append(g)
        maxpop = max([z.population for z in self.city.zones.values()] + [1])
        for z in self.city.zones.values():
            if z.geom:     # real outline (census area)
                path = QPainterPath()
                path.moveTo(z.geom[0][0], -z.geom[0][1])
                for x, y in z.geom[1:]:
                    path.lineTo(x, -y)
                path.closeSubpath()
                e = QGraphicsPathItem(path)
                e.setData(0, ("zone", z.id))
                e.setZValue(-1)
                sc.addItem(e)
                self.zone_items[z.id] = e
                continue
            rad = 120 + 650 * math.sqrt(z.population / maxpop) if z.kind != "external" else 250
            e = QGraphicsEllipseItem(z.x - rad, -z.y - rad, 2 * rad, 2 * rad)
            e.setData(0, ("zone", z.id))
            e.setZValue(0)
            sc.addItem(e)
            self.zone_items[z.id] = e
        self.recolour()
        if fit:
            self.fit()

    def _path(self, r, city=None):
        net = (city or self.city).network
        p = QPainterPath()
        pts = r.geom or [[net.nodes[r.u].x, net.nodes[r.u].y], [net.nodes[r.v].x, net.nodes[r.v].y]]
        p.moveTo(pts[0][0], -pts[0][1])
        for x, y in pts[1:]:
            p.lineTo(x, -y)
        return p

    def fit(self):
        r = self.scene().itemsBoundingRect()
        if r.isValid():
            self.fitInView(r.adjusted(-300, -300, 300, 300), Qt.KeepAspectRatio)

    # ---- colouring -------------------------------------------------------
    def set_layer(self, layer: str):
        self.layer = layer
        self.recolour()

    def recolour(self):
        if not self.city:
            return
        roads = self.city.network.roads
        vals = self.road_values.get(self.layer, {})
        vmax = max(vals.values(), default=1.0) or 1.0
        for rid, item in self.road_items.items():
            r = roads.get(rid)
            if r is None:          # removed while an optimiser is running; redrawn when it finishes
                item.setVisible(False)
                continue
            if r.kind == "connector":
                item.setVisible(self.show_connectors)
                pen = QPen(QColor(CLASS_COLOURS["connector"]), 0.8, Qt.DotLine)
                pen.setCosmetic(True); item.setPen(pen)
                continue
            w = CLASS_WIDTH.get(r.kind, 1.2)
            col = self._colour(r, vals, vmax)
            pen = QPen(col, w)
            pen.setCosmetic(True)
            pen.setCapStyle(Qt.RoundCap)
            if r.kind == "path":
                pen.setStyle(Qt.DashLine)
            if self.selected == ("road", rid):
                pen = QPen(QColor("#111111"), w + 4); pen.setCosmetic(True)
            item.setPen(pen)
        for g in self.ghost_items:
            pen = QPen(QColor("#cf2f2f"), 2.2, Qt.DashLine); pen.setCosmetic(True)
            g.setPen(pen)
            g.setVisible(self.layer == "changes")
        for zid, e in self.zone_items.items():
            z = self.city.zones[zid]
            e.setVisible(self.show_zones)
            sel = self.selected == ("zone", zid)
            if z.kind == "external":
                base = QColor("#8a4fc0")
            else:
                base = QColor("#2f6fb5" if z.jobs > z.population * 0.8 else "#3e9a5c")
            fill = QColor(base)
            if z.geom:   # shade census areas by how many people + jobs per hectare
                dens = (z.population + z.jobs) / max(z.area_m2 / 1e4, 0.01)
                fill.setAlpha(min(int(12 + dens * 1.2), 110) if not sel else 140)
            else:
                fill.setAlpha(70 if sel else 28)
            e.setBrush(QBrush(fill))
            pen = QPen(QColor("#111111") if sel else base, 2.5 if sel else (0.4 if z.geom else 1.0))
            pen.setCosmetic(True)
            e.setPen(pen)

    def _colour(self, r, vals, vmax) -> QColor:
        L = self.layer
        if L == "class":
            return QColor(CLASS_COLOURS.get(r.kind, "#888"))
        if L == "lanes":
            return QColor("#b9c2cc" if r.lanes <= 1 else "#5d8fc9" if r.lanes == 2 else "#1f4f99")
        if L == "speed":
            s = r.speed_kph
            return QColor("#3e9a5c" if s <= 40 else "#c9b11d" if s <= 50 else "#e07a1f" if s <= 80 else "#cf2f2f")
        if L == "changes":
            kind = self.changed.get(r.id)
            return QColor({"add": "#1f9e57", "lanes": "#2f6fb5", "speed": "#8a4fc0"}.get(kind, "#c9ced6"))
        v = vals.get(r.id)
        if v is None:
            return QColor("#d5d9de")
        if L == "vc":
            return _ramp([(0, "#2e9e5b"), (0.5, "#2e9e5b"), (0.71, "#c9b11d"), (0.83, "#e07a1f"),
                          (0.92, "#cf2f2f"), (1.0, "#7a1020")], v / 1.2)
        if L == "flow":
            return _ramp([(0, "#cfd8e3"), (0.5, "#2f6fb5"), (1.0, "#0b2f66")], math.sqrt(v / vmax))
        if L == "risk":
            return _ramp([(0, "#d8dde3"), (0.5, "#e0902a"), (1.0, "#b3202a")], math.sqrt(v / vmax))
        return QColor("#888")

    def select(self, kind: str | None, id_: int | None = None, centre=False):
        self.selected = (kind, id_) if kind else None
        self.recolour()
        if centre and kind == "road" and id_ in self.road_items:
            self.centerOn(self.road_items[id_].boundingRect().center())
        elif centre and kind == "zone" and id_ in self.zone_items:
            self.centerOn(self.zone_items[id_].boundingRect().center())

    # ---- interaction -----------------------------------------------------
    def wheelEvent(self, ev):
        f = 1.25 if ev.angleDelta().y() > 0 else 0.8
        self.scale(f, f)

    def mousePressEvent(self, ev):
        self._press = ev.position()
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if self._press is None or (ev.position() - self._press).manhattanLength() > 4:
            return
        pos = self.mapToScene(ev.position().toPoint())
        tol = 6 / max(self.transform().m11(), 1e-9)   # 6 px in scene units
        box = QRectF(pos.x() - tol, pos.y() - tol, 2 * tol, 2 * tol)
        best, bd = None, math.inf
        for it in self.scene().items(box):
            d = it.data(0)
            if not d or d[0] != "road" or not it.isVisible():
                continue
            dist = _dist_to_path(it.path(), pos)
            if dist < bd:
                best, bd = d[1], dist
        if best is not None and bd <= tol * 1.5:
            self.roadClicked.emit(best)
            return
        for it in self.scene().items(pos):
            d = it.data(0)
            if d and d[0] == "zone" and it.isVisible():
                self.zoneClicked.emit(d[1])
                return


def _dist_to_path(path: QPainterPath, p: QPointF) -> float:
    best = math.inf
    n = path.elementCount()
    for i in range(n - 1):
        a, b = path.elementAt(i), path.elementAt(i + 1)
        ax, ay, bx, by = a.x, a.y, b.x, b.y
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((p.x() - ax) * dx + (p.y() - ay) * dy) / L))
        best = min(best, math.hypot(p.x() - ax - t * dx, p.y() - ay - t * dy))
    return best
