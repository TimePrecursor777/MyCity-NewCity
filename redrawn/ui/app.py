"""Desktop app: Qt (PySide6). Run with `python -m redrawn ui`."""
from __future__ import annotations

import copy
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QPointF
from PySide6.QtGui import QAction, QPainter, QPen, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QRadioButton, QButtonGroup, QCheckBox, QTextBrowser, QTabWidget,
                               QTableWidget, QTableWidgetItem, QHeaderView, QPushButton, QSlider, QSpinBox,
                               QDoubleSpinBox, QListWidget, QListWidgetItem, QProgressBar, QFileDialog,
                               QMessageBox, QDialog, QSplitter, QFormLayout, QGroupBox, QAbstractItemView)

from ..core.changes import Roadworks, AddRoad, SetLanes, SetSpeed, RemoveRoad, MovePeople
from ..core.city import City
from ..core.registry import available, get, load_plugins
from ..optimise.annealing import BOLD_MOVES
from ..optimise.objective import Objective, DEFAULT_WEIGHTS
from ..sim.clock import DaySimulation
from ..sim.model import Evaluator
from .map_view import MapView, LAYERS

DOCS = Path(__file__).resolve().parents[2] / "docs" / "explain"


# ---------------------------------------------------------------- helpers
class Worker(QThread):
    progress = Signal(object)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except Exception:
            self.failed.emit(traceback.format_exc())


class LineChart(QWidget):
    """Small line chart: one or two series of (x, y)."""
    def __init__(self, title="", parent=None):
        super().__init__(parent)
        self.title = title
        self.series: list[tuple[str, list[tuple[float, float]]]] = []
        self.marker_x: float | None = None
        self.setMinimumHeight(110)

    def set_series(self, series, marker_x=None):
        self.series, self.marker_x = series, marker_x
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(48, 28, -10, -22)
        pal = self.palette()
        p.setPen(pal.text().color())
        p.drawText(self.rect().adjusted(6, 2, 0, 0), Qt.AlignLeft | Qt.AlignTop, self.title)
        pts = [pt for _, s in self.series for pt in s]
        if not pts:
            p.drawText(r, Qt.AlignCenter, "No data yet")
            return
        xs, ys = [a for a, _ in pts], [b for _, b in pts]
        x0, x1 = min(xs), max(xs) or 1
        y0, y1 = min(ys), max(ys)
        if y1 - y0 < 1e-9:
            y0, y1 = y0 - 1, y1 + 1
        X = lambda x: r.left() + (x - x0) / max(x1 - x0, 1e-9) * r.width()
        Y = lambda y: r.bottom() - (y - y0) / (y1 - y0) * r.height()
        grid = QColor(pal.text().color()); grid.setAlpha(40)
        p.setPen(QPen(grid, 1))
        for k in range(5):
            yy = y0 + (y1 - y0) * k / 4
            p.drawLine(r.left(), Y(yy), r.right(), Y(yy))
            p.setPen(pal.text().color())
            p.drawText(2, int(Y(yy)) + 4, f"{yy:,.1f}" if abs(y1 - y0) < 100 else f"{yy:,.0f}")
            p.setPen(QPen(grid, 1))
        colours = ["#2f6fb5", "#cf6a2f"]
        for k, (name, s) in enumerate(self.series):
            if len(s) < 1:
                continue
            p.setPen(QPen(QColor(colours[k % 2]), 2))
            for (a, b), (c, d) in zip(s[:-1], s[1:]):
                p.drawLine(QPointF(X(a), Y(b)), QPointF(X(c), Y(d)))
            p.drawText(r.right() - 160, r.top() + 14 * (k + 1), name)
        if self.marker_x is not None:
            p.setPen(QPen(QColor("#888"), 1, Qt.DashLine))
            p.drawLine(QPointF(X(self.marker_x), r.top()), QPointF(X(self.marker_x), r.bottom()))
        p.setPen(pal.text().color())
        p.drawText(r.left(), self.rect().bottom() - 4, f"{x0:g}")
        p.drawText(r.right() - 30, self.rect().bottom() - 4, f"{x1:g}")


def hhmm(h):
    return f"{int(h):02d}:00"


# ---------------------------------------------------------------- explain window
class ExplainWindow(QDialog):
    def __init__(self, parent=None, topic: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("How it works")
        self.resize(980, 700)
        lay = QHBoxLayout(self)
        split = QSplitter()
        self.list = QListWidget()
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        split.addWidget(self.list); split.addWidget(self.text)
        split.setSizes([240, 740])
        lay.addWidget(split)
        self.files = sorted(DOCS.glob("*.md"))
        for f in self.files:
            first = f.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
            self.list.addItem(first)
        self.list.currentRowChanged.connect(self.show_row)
        start = 0
        if topic:
            for k, f in enumerate(self.files):
                if topic in f.stem:
                    start = k
        if self.files:
            self.list.setCurrentRow(start)

    def show_row(self, k):
        if 0 <= k < len(self.files):
            self.text.setMarkdown(self.files[k].read_text(encoding="utf-8"))


# ---------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self, city: City | None = None):
        super().__init__()
        self.setWindowTitle("Redrawn — city planning optimiser")
        self.resize(1500, 950)
        self.base: City | None = None
        self.city: City | None = None
        self.ev = Evaluator()
        self.run = None
        self.metrics = {}
        self.start_metrics = {}
        self.day = None
        self.events: list[Roadworks] = []
        self.opt = None
        self.optimiser = None
        self.worker: Worker | None = None
        self.hour = 8

        self.map = MapView()
        self.setCentralWidget(self.map)
        self.map.roadClicked.connect(self.on_road)
        self.map.zoneClicked.connect(self.on_zone)
        self._build_menus()
        self._build_layers()
        self._build_right()
        self._build_bottom()
        self.statusBar().showMessage("Ready")
        if city:
            self.load_city(city)

    # ---- layout --------------------------------------------------------
    def _build_menus(self):
        m = self.menuBar().addMenu("&File")
        for text, fn, key in [("New test city (synthetic)", self.new_synthetic, "Ctrl+N"),
                              ("Import OpenStreetMap file…", self.import_osm, None),
                              ("Open city…", self.open_city, "Ctrl+O"),
                              ("Save city…", self.save_city, "Ctrl+S"),
                              (None, None, None), ("Quit", self.close, "Ctrl+Q")]:
            if text is None:
                m.addSeparator(); continue
            a = QAction(text, self); a.triggered.connect(fn)
            if key:
                a.setShortcut(QKeySequence(key))
            m.addAction(a)
        m = self.menuBar().addMenu("&Model")
        a = QAction("Run model (morning peak)", self); a.setShortcut("F5"); a.triggered.connect(self.run_model)
        m.addAction(a)
        a = QAction("Simulate a day", self); a.setShortcut("F6"); a.triggered.connect(self.run_day)
        m.addAction(a)
        m = self.menuBar().addMenu("&Help")
        a = QAction("How it works", self); a.setShortcut("F1"); a.triggered.connect(lambda: ExplainWindow(self).exec())
        m.addAction(a)

    def _build_layers(self):
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(QLabel("<b>Colour roads by</b>"))
        self.layer_group = QButtonGroup(self)
        for k, (label, _) in LAYERS.items():
            rb = QRadioButton(label); rb.setProperty("key", k)
            self.layer_group.addButton(rb)
            v.addWidget(rb)
            if k == "class":
                rb.setChecked(True)
        self.layer_group.buttonToggled.connect(self.on_layer)
        self.legend = QLabel(); self.legend.setWordWrap(True); self.legend.setTextFormat(Qt.RichText)
        v.addSpacing(8); v.addWidget(self.legend)
        v.addSpacing(8)
        cz = QCheckBox("Show zones (shade = people + jobs per ha)"); cz.setChecked(True)
        cz.toggled.connect(lambda on: (setattr(self.map, "show_zones", on), self.map.recolour()))
        cc = QCheckBox("Show zone connectors")
        cc.toggled.connect(lambda on: (setattr(self.map, "show_connectors", on), self.map.recolour()))
        v.addWidget(cz); v.addWidget(cc)
        fit = QPushButton("Zoom to whole city"); fit.clicked.connect(self.map.fit)
        v.addWidget(fit)
        self.summary = QLabel(); self.summary.setWordWrap(True)
        v.addSpacing(10); v.addWidget(self.summary)
        v.addStretch(1)
        d = QDockWidget("Layers", self); d.setWidget(w); d.setObjectName("layers")
        self.addDockWidget(Qt.LeftDockWidgetArea, d)
        self._update_legend()

    def _build_right(self):
        tabs = QTabWidget()
        self.inspector = QTextBrowser()
        self.inspector.setOpenLinks(False)
        self.inspector.anchorClicked.connect(lambda url: ExplainWindow(self, url.toString()).exec())
        self.inspector.setHtml(self._welcome())
        tabs.addTab(self.inspector, "Inspector")
        sw = QWidget(); sv = QVBoxLayout(sw)
        self.scores = QTableWidget(0, 3)
        self.scores.setHorizontalHeaderLabels(["Measure", "Now", "vs start"])
        self.scores.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.scores.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.scores.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.scores.itemSelectionChanged.connect(self.on_score_row)
        self.score_text = QTextBrowser(); self.score_text.setMaximumHeight(170)
        sv.addWidget(self.scores); sv.addWidget(self.score_text)
        tabs.addTab(sw, "Scores")
        self.right_tabs = tabs
        d = QDockWidget("Details", self); d.setWidget(tabs); d.setObjectName("details")
        d.setMinimumWidth(380)
        self.addDockWidget(Qt.RightDockWidgetArea, d)

    def _build_bottom(self):
        tabs = QTabWidget()
        # --- time & roadworks
        tw = QWidget(); th = QHBoxLayout(tw)
        left = QVBoxLayout()
        row = QHBoxLayout()
        self.btn_day = QPushButton("Simulate a day"); self.btn_day.clicked.connect(self.run_day)
        self.btn_play = QPushButton("▶ Play"); self.btn_play.setCheckable(True); self.btn_play.toggled.connect(self.on_play)
        self.slider = QSlider(Qt.Horizontal); self.slider.setRange(5, 22); self.slider.setValue(8)
        self.slider.valueChanged.connect(self.on_hour)
        self.hour_label = QLabel("08:00")
        self.hour_label.setMinimumWidth(80)
        f = self.hour_label.font(); f.setPointSize(f.pointSize() + 4); f.setBold(True); self.hour_label.setFont(f)
        for x in (self.btn_day, self.btn_play, self.slider, self.hour_label):
            row.addWidget(x)
        row.setStretch(2, 1)
        left.addLayout(row)
        self.hour_info = QLabel("Run the day simulation to see how traffic changes hour by hour.")
        self.hour_info.setWordWrap(True)
        left.addWidget(self.hour_info)
        self.day_chart = LineChart("Average delay per trip through the day (minutes)")
        left.addWidget(self.day_chart, 1)
        th.addLayout(left, 3)
        box = QGroupBox("Roadworks and closures"); bv = QVBoxLayout(box)
        self.rw_list = QListWidget(); bv.addWidget(self.rw_list)
        form = QFormLayout()
        self.rw_start = QSpinBox(); self.rw_start.setRange(0, 23); self.rw_start.setValue(7)
        self.rw_end = QSpinBox(); self.rw_end.setRange(1, 24); self.rw_end.setValue(18)
        self.rw_cap = QSpinBox(); self.rw_cap.setRange(0, 100); self.rw_cap.setValue(50); self.rw_cap.setSuffix(" % capacity")
        form.addRow("From hour", self.rw_start); form.addRow("To hour", self.rw_end); form.addRow("Leaves", self.rw_cap)
        bv.addLayout(form)
        r2 = QHBoxLayout()
        b = QPushButton("Add on selected road"); b.clicked.connect(self.add_roadworks)
        b2 = QPushButton("Remove"); b2.clicked.connect(self.remove_roadworks)
        r2.addWidget(b); r2.addWidget(b2); bv.addLayout(r2)
        th.addWidget(box, 2)
        tabs.addTab(tw, "Time && roadworks")

        # --- optimiser
        ow = QWidget(); oh = QHBoxLayout(ow)
        settings = QVBoxLayout()
        form = QFormLayout()
        self.o_iter = QSpinBox(); self.o_iter.setRange(10, 100000); self.o_iter.setValue(200)
        self.o_budget = QDoubleSpinBox(); self.o_budget.setRange(0, 100000); self.o_budget.setValue(150); self.o_budget.setSuffix(" $M")
        self.o_seed = QSpinBox(); self.o_seed.setRange(0, 9999); self.o_seed.setValue(1)
        form.addRow("Attempts", self.o_iter); form.addRow("Budget", self.o_budget); form.addRow("Random seed", self.o_seed)
        settings.addLayout(form)
        self.o_bold = QCheckBox("Bold moves: new arterial roads and big suburb relocations")
        self.o_bold.setToolTip("Also tries new 1-4 km arterial roads (never across rivers or lakes) and moves 25-50% "
                               "of a zone's homes or jobs elsewhere. Gives a plan closer to rebuilding the city, "
                               "but takes longer and costs more.")
        settings.addWidget(self.o_bold)
        self.weights = QTableWidget(0, 2)
        self.weights.setHorizontalHeaderLabels(["What matters", "Weight"])
        self.weights.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        metrics = available("metric")
        for name, w in list(DEFAULT_WEIGHTS.items()) + [("resilience", 0.0)]:
            r = self.weights.rowCount(); self.weights.insertRow(r)
            it = QTableWidgetItem(getattr(metrics.get(name), "label", name)); it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.weights.setItem(r, 0, it); self.weights.setItem(r, 1, QTableWidgetItem(f"{w:g}"))
        settings.addWidget(self.weights)
        row = QHBoxLayout()
        self.btn_opt = QPushButton("Optimise"); self.btn_opt.clicked.connect(self.run_optimise)
        self.btn_stop = QPushButton("Stop"); self.btn_stop.setEnabled(False); self.btn_stop.clicked.connect(self.stop_optimise)
        self.btn_reset = QPushButton("Back to start city"); self.btn_reset.clicked.connect(self.reset_city)
        for x in (self.btn_opt, self.btn_stop, self.btn_reset):
            row.addWidget(x)
        settings.addLayout(row)
        self.progress = QProgressBar(); settings.addWidget(self.progress)
        oh.addLayout(settings, 2)
        self.opt_chart = LineChart("Score (lower is better)")
        oh.addWidget(self.opt_chart, 2)
        kv = QVBoxLayout()
        kv.addWidget(QLabel("<b>Changes in the plan</b> (click one to see it and why)"))
        self.kept = QListWidget(); self.kept.currentRowChanged.connect(self.on_kept)
        kv.addWidget(self.kept)
        oh.addLayout(kv, 3)
        tabs.addTab(ow, "Optimiser")
        d = QDockWidget("Simulate and optimise", self); d.setWidget(tabs); d.setObjectName("bottom")
        self.addDockWidget(Qt.BottomDockWidgetArea, d)
        self.bottom_tabs = tabs
        self.timer = QTimer(self); self.timer.setInterval(700); self.timer.timeout.connect(self._tick)

    # ---- city lifecycle ------------------------------------------------
    def load_city(self, city: City):
        self.base = city
        self.city = copy.deepcopy(city)
        self.ev = Evaluator.for_city(city)
        self.run, self.metrics, self.start_metrics, self.day, self.opt = None, {}, {}, None, None
        self.events.clear(); self.rw_list.clear(); self.kept.clear()
        self.map.road_values.clear(); self.map.changed.clear()
        self.map.set_city(self.city, self.base)
        self._update_summary()
        self.inspector.setHtml(self._welcome())
        self.run_model()

    def new_synthetic(self):
        self.load_city(get("importer", "synthetic")())

    def import_osm(self):
        path, _ = QFileDialog.getOpenFileName(self, "OpenStreetMap (Overpass JSON)", "", "JSON (*.json)")
        if not path:
            return
        zones, _ = QFileDialog.getOpenFileName(self, "Zones CSV (optional — cancel to estimate)", "", "CSV (*.csv)")
        self._busy(f"Importing {Path(path).name}…")
        self._start(lambda cb: get("importer", "osm")(path=path, zones_csv=zones or None), self.load_city)

    def open_city(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open city", "", "City (*.city.json.gz *.json.gz *.json)")
        if path:
            self.load_city(City.load(path))

    def save_city(self):
        if not self.city:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save city", f"{self.city.name}.city.json.gz", "City (*.json.gz)")
        if path:
            self.city.save(path)
            self.statusBar().showMessage(f"Saved {path}", 5000)

    def reset_city(self):
        if self.base:
            self.load_city(self.base)

    # ---- background work ---------------------------------------------------
    def _busy(self, msg):
        self.statusBar().showMessage(msg)
        for b in (self.btn_day, self.btn_opt):
            b.setEnabled(False)

    def _idle(self, msg="Ready"):
        self.statusBar().showMessage(msg, 8000)
        for b in (self.btn_day, self.btn_opt):
            b.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def _start(self, fn, on_done, on_progress=None):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Busy", "Wait for the current calculation to finish.")
            return
        self.worker = Worker(fn)
        self.worker.done.connect(lambda r: (self._idle(), on_done(r)))
        self.worker.failed.connect(self._failed)
        if on_progress:
            self.worker.progress.connect(on_progress)
        self.worker.start()

    def _failed(self, tb):
        self._idle("Failed")
        QMessageBox.critical(self, "Something went wrong", tb[-3000:])

    # ---- model ---------------------------------------------------------
    def run_model(self):
        if not self.city:
            return
        self._busy("Running the transport model (demand → traffic equilibrium)…")
        city, ev = self.city, self.ev
        # "resilience" re-runs the model once per critical road, so it only runs when the optimiser asks for it
        names = list(DEFAULT_WEIGHTS)

        def job(cb):
            run = ev.run(city, progress=lambda i, g: cb(("assign", i, g)))
            res = {}
            for n in names:
                cb(("metric", n))
                res[n] = get("metric", n)().evaluate(city, ev)
            return run, res

        def prog(p):
            if p[0] == "assign":
                self.statusBar().showMessage(f"Traffic assignment: iteration {p[1]}, gap {p[2]:.1e}")
            else:
                self.statusBar().showMessage(f"Measuring: {p[1]}")
        self._start(job, self._model_done, prog)

    def _model_done(self, r):
        self.run, self.metrics = r
        if not self.start_metrics:
            self.start_metrics = {k: v.value for k, v in self.metrics.items()}
        a = self.run.assignment
        self.map.road_values["vc"] = self.run.road_values(a.vc, "max")
        self.map.road_values["flow"] = self.run.road_values(a.flow, "sum")
        self.map.road_values["risk"] = self.metrics["road_safety"].per_road
        self.map.recolour()
        self._fill_scores()
        self._update_summary()
        tol = getattr(self.ev.sim, "gap_tol", 1e-4)
        warn = "" if a.gap <= tol else f"  WARNING: did not reach the {tol:.0e} accuracy target"
        self.statusBar().showMessage(f"Model done: equilibrium gap {a.gap:.1e} after {a.iterations} iterations{warn}")

    def _fill_scores(self):
        self.scores.setRowCount(0)
        metrics = available("metric")
        for n, r in self.metrics.items():
            row = self.scores.rowCount(); self.scores.insertRow(row)
            it = QTableWidgetItem(getattr(metrics[n], "label", n)); it.setData(Qt.UserRole, n)
            self.scores.setItem(row, 0, it)
            self.scores.setItem(row, 1, QTableWidgetItem(f"{r.value:,.1f} {r.unit}"))
            s = self.start_metrics.get(n, r.value)
            pct = (r.value - s) / abs(s) * 100 if abs(s) > 1e-9 else 0.0
            good = (pct < 0) == (r.better == "lower")
            cell = QTableWidgetItem("—" if abs(pct) < 0.005 else f"{pct:+.2f}%")
            if abs(pct) >= 0.005:
                cell.setForeground(QColor("#1f8a4c" if good else "#c0392b"))
            self.scores.setItem(row, 2, cell)

    def on_score_row(self):
        rows = self.scores.selectionModel().selectedRows()
        if rows:
            n = self.scores.item(rows[0].row(), 0).data(Qt.UserRole)
            r = self.metrics[n]
            self.score_text.setHtml(f"<b>{self.scores.item(rows[0].row(), 0).text()}</b><p>{r.explanation}</p>"
                                    f"<p><i>{'Lower' if r.better == 'lower' else 'Higher'} is better.</i></p>")

    # ---- day simulation ----------------------------------------------------
    def run_day(self):
        if not self.city:
            return
        self._busy("Simulating a day…")
        city, ev, events = self.city, self.ev, list(self.events)
        sim = DaySimulation(ev, events)
        self._start(lambda cb: sim.run(city, progress=lambda k, n, h: cb((k, n, h))), self._day_done,
                    lambda p: self.statusBar().showMessage(f"Simulating {hhmm(p[2])} ({p[0]}/{p[1]})"))

    def _day_done(self, day):
        self.day = day
        self.day_chart.set_series([("delay per trip", [(h.hour, h.mean_delay_min) for h in day.hours])], self.hour)
        self.on_hour(self.slider.value())
        if self.map.layer not in ("vc", "flow"):
            for b in self.layer_group.buttons():
                if b.property("key") == "vc":
                    b.setChecked(True)

    def on_hour(self, h):
        self.hour = h
        self.hour_label.setText(hhmm(h))
        if not self.day:
            return
        r = self.day.at(h)
        if not r:
            return
        self.map.road_values["vc"] = r.road_vc
        self.map.road_values["flow"] = r.road_flow
        self.map.recolour()
        busiest = sum(1 for v in r.road_vc.values() if v > 1.0)
        ev = ("Active: " + "; ".join(r.active_events)) if r.active_events else "No roadworks active."
        self.hour_info.setText(f"<b>{hhmm(h)}</b> — {r.od_scale:.0%} of peak-hour traffic. "
                               f"Average delay {r.mean_delay_min:.1f} min per trip, {r.vehicle_hours:,.0f} vehicle-hours, "
                               f"{busiest} road segments over capacity. {ev}")
        self.day_chart.marker_x = h; self.day_chart.update()

    def on_play(self, on):
        self.btn_play.setText("⏸ Pause" if on else "▶ Play")
        self.timer.start() if on else self.timer.stop()

    def _tick(self):
        v = self.slider.value() + 1
        self.slider.setValue(v if v <= self.slider.maximum() else self.slider.minimum())

    def add_roadworks(self):
        if not self.map.selected or self.map.selected[0] != "road":
            QMessageBox.information(self, "Pick a road", "Click a road on the map first.")
            return
        rid = self.map.selected[1]
        rw = Roadworks(road_id=rid, capacity_factor=self.rw_cap.value() / 100,
                       start_h=self.rw_start.value(), end_h=self.rw_end.value())
        if rw.capacity_factor == 0:
            rw.capacity_factor = 0.01   # effectively closed; keeps the maths finite
        self.events.append(rw)
        self.rw_list.addItem(rw.describe(self.city))
        self.statusBar().showMessage("Roadworks added. Run 'Simulate a day' to see the effect.", 8000)

    def remove_roadworks(self):
        k = self.rw_list.currentRow()
        if k >= 0:
            self.events.pop(k); self.rw_list.takeItem(k)

    # ---- optimiser ---------------------------------------------------------
    def run_optimise(self):
        if not self.city:
            return
        weights = {}
        for r in range(self.weights.rowCount()):
            try:
                w = float(self.weights.item(r, 1).text())
            except ValueError:
                w = 0.0
            if w:
                weights[self.weights.item(r, 0).data(Qt.UserRole)] = w
        obj = Objective(weights=weights, budget_nzd=self.o_budget.value() * 1e6)
        opt = get("optimiser", "annealing")(iterations=self.o_iter.value(), seed=self.o_seed.value(),
                                            moves=BOLD_MOVES if self.o_bold.isChecked() else None)
        self.optimiser = opt
        city = self.city
        # a looser equilibrium gap while searching; the final plan is re-checked at full accuracy
        search_ev = Evaluator.for_city(city, gap_tol=1e-3)
        trace = []
        self._busy("Optimising…")
        self.btn_stop.setEnabled(True)
        self.progress.setRange(0, self.o_iter.value())

        def prog(p):
            it, n, cur, best = p
            trace.append((it, cur, best))
            self.progress.setValue(it)
            if it % 2 == 0 or it == n:
                self.opt_chart.set_series([("current", [(a, b) for a, b, _ in trace]),
                                           ("best", [(a, c) for a, _, c in trace])])
            self.statusBar().showMessage(f"Optimising: attempt {it}/{n}, best score {best:.3f}")

        self._start(lambda cb: opt.run(city, obj, search_ev, progress=lambda *a: cb(a)), self._opt_done, prog)

    def stop_optimise(self):
        if self.optimiser:
            self.optimiser.stop_requested = True
            self.statusBar().showMessage("Stopping after this attempt, then tidying up the plan…")

    def _opt_done(self, res):
        self.opt = res
        self.progress.setValue(self.progress.maximum())
        self.kept.clear()
        self.map.changed.clear()
        for s in res.kept:
            self.kept.addItem(QListWidgetItem(f"{s.description}   (${s.cost_nzd/1e6:,.2f}M)"))
            ch = s.change
            if isinstance(ch, AddRoad):
                self.map.changed[ch.road_id] = "add"
            elif isinstance(ch, SetLanes):
                self.map.changed[ch.road_id] = "lanes"
            elif isinstance(ch, SetSpeed):
                self.map.changed[ch.road_id] = "speed"
        self.map.rebuild()
        for b in self.layer_group.buttons():
            if b.property("key") == "changes":
                b.setChecked(True)
        cost = sum(s.cost_nzd for s in res.kept)
        self.inspector.setHtml(
            f"<h2>Optimised plan</h2><p>{len(res.kept)} changes kept out of {len(res.log)} tried and accepted "
            f"along the way, after {res.iterations} attempts in {res.seconds/60:.1f} minutes.</p>"
            f"<p>Score went from <b>0.000</b> (the start city) to <b>{res.best.total:.3f}</b>. Total cost "
            f"<b>${cost/1e6:,.1f}M</b>{' — over budget' if res.best.over_budget else ''}.</p>"
            + "".join(f"<p>{_metric_line(n, v)}</p>" for n, v in res.best.pct_change.items())
            + "<p>Click a change in the list to see it on the map and why it was kept. "
              "Scores are being re-checked at full accuracy now.</p>")
        self.run_model()   # full-accuracy re-check of the final plan

    def on_kept(self, k):
        if not self.opt or not 0 <= k < len(self.opt.kept):
            return
        s = self.opt.kept[k]
        t = s.change.targets()
        if t.get("roads"):
            self.map.select("road", t["roads"][0], centre=True)
        elif t.get("zones"):
            self.map.select("zone", t["zones"][-1], centre=True)
        self.inspector.setHtml(f"<h2>{s.description}</h2><p>{s.reason}</p>"
                               f"<p>Cost: ${s.cost_nzd/1e6:,.2f}M. Tried at attempt {s.iteration}.</p>")
        self.right_tabs.setCurrentIndex(0)

    # ---- selection -----------------------------------------------------
    def on_layer(self, btn, checked):
        if checked:
            self.map.set_layer(btn.property("key"))
            self._update_legend()

    def _update_legend(self):
        key = self.map.layer
        label, items = LAYERS[key]
        html = "".join(f"<div><span style='color:{c}; font-size:16px'>■</span> {t}</div>" for c, t in items)
        extra = {"vc": "<p>Morning peak, or the timeline hour after a day simulation.</p>",
                 "risk": "<p>Estimated deaths and serious injuries per year on each road, from traffic volume and speed.</p>",
                 "flow": "<p>Vehicles per hour, both directions added together.</p>"}.get(key, "")
        self.legend.setText(html + extra)

    def on_road(self, rid):
        self.map.select("road", rid)
        r = self.city.network.roads[rid]
        h = [f"<h2>{r.name or r.kind.title() + ' road'}</h2>",
             f"<p><b>{r.kind.title()}</b>, {r.lanes} lane{'s' if r.lanes != 1 else ''} "
             f"{'one way' if r.oneway else 'each way'}, {r.speed_kph:.0f} km/h, {r.length_m:,.0f} m long.<br>"
             f"Capacity about {r.capacity_vph:,.0f} vehicles per hour per direction.</p>"]
        vc = self.map.road_values.get("vc", {}).get(rid)
        fl = self.map.road_values.get("flow", {}).get(rid)
        when = hhmm(self.hour) if self.day else "the morning peak"
        if vc is not None and fl is not None and r.drive:
            ff = r.free_flow_s
            t = ff * (1 + 0.15 * vc ** 4)
            h.append(f"<p>At <b>{when}</b> it carries <b>{fl:,.0f} vehicles an hour</b> (both ways). "
                     f"The busier direction is at <b>{vc:.0%}</b> of capacity, so driving it takes about "
                     f"{t:,.0f} s instead of {ff:,.0f} s when empty.</p>")
            h.append("<p>" + _vc_words(vc) + "</p>")
        risk = self.map.road_values.get("risk", {}).get(rid)
        if risk:
            h.append(f"<p>Estimated {risk:.2f} deaths and serious injuries a year on this segment.</p>")
        if self.opt:
            for s in self.opt.kept:
                if rid in s.change.targets().get("roads", []):
                    h.append(f"<p><b>Optimiser:</b> {s.description}. {s.reason}</p>")
        if r.source:
            h.append(f"<p style='color:gray'>Source: {r.source}</p>")
        h.append("<p><a href='traffic'>How traffic is modelled</a></p>")
        self.inspector.setHtml("".join(h))
        self.right_tabs.setCurrentIndex(0)

    def on_zone(self, zid):
        self.map.select("zone", zid)
        z = self.city.zones[zid]
        h = [f"<h2>{z.name}</h2>",
             f"<p>{z.population:,.0f} residents and {z.jobs:,.0f} jobs on {z.area_m2/1e4:,.0f} ha "
             f"({z.density_pph:,.0f} people per hectare; cap {z.max_density_pph:,.0f}).</p>"
             f"<p>Land use: {z.land_use}. Data: {z.source}.</p>"]
        for n, label in (("job_access_car", "jobs reachable within 30 min by car"),
                         ("job_access_walk", "jobs reachable within a 20 min walk")):
            v = self.metrics.get(n)
            if v and zid in v.per_zone:
                h.append(f"<p>From here, <b>{v.per_zone[zid]:,.0f}</b> {label}.</p>")
        if z.source.startswith("estimate"):
            h.append("<p style='color:#b0581f'>These numbers are estimated from street length, not census data. "
                     "Load a Stats NZ zones file for real figures.</p>")
        h.append("<p><a href='data'>Where the data comes from</a></p>")
        self.inspector.setHtml("".join(h))
        self.right_tabs.setCurrentIndex(0)

    def _update_summary(self):
        if not self.city:
            return
        t = self.city.totals()
        txt = (f"<b>{self.city.name}</b><br>{t['population']:,.0f} residents · {t['jobs']:,.0f} jobs<br>"
               f"{t['zones']} zones · {t['roads']:,} road segments")
        if self.run:
            a = self.run.assignment
            txt += (f"<br>{self.run.demand.od.sum():,.0f} car trips in the peak hour<br>"
                    f"Equilibrium gap {a.gap:.1e}")
        self.summary.setText(txt)

    def _welcome(self):
        return ("<h2>Welcome to Redrawn</h2><p>This app models how a city works and searches for better "
                "layouts, from single roads to whole suburbs.</p><ul>"
                "<li><b>Click a road or zone</b> to see what it does and why.</li>"
                "<li><b>Layers</b> (left) colour the map by congestion, crash risk and more.</li>"
                "<li><b>Simulate a day</b> to scrub through traffic hour by hour, and add roadworks.</li>"
                "<li><b>Optimise</b> to let it try thousands of changes and keep the ones that help.</li></ul>"
                "<p>Press <b>F1</b> for a full explanation of every method used.</p>")


def _vc_words(vc):
    if vc < 0.6:
        return "Traffic flows freely."
    if vc < 0.85:
        return "Busy but moving. Small disruptions cause noticeable slowdowns."
    if vc < 1.0:
        return "Close to capacity. Expect queues at junctions."
    return "Over capacity: in reality queues would form and spread to nearby roads."


def _metric_line(name, pct):
    m = available("metric").get(name)
    label = getattr(m, "label", name)
    better = getattr(m, "better", "lower")
    good = (pct < 0) == (better == "lower")
    if abs(pct) < 0.005:
        return f"{label}: no change"
    return f"{label}: <b style='color:{'#1f8a4c' if good else '#c0392b'}'>{pct:+.2f}%</b>"


def main(city_path: str | None = None):
    load_plugins()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Redrawn")
    city = City.load(city_path) if city_path else get("importer", "synthetic")()
    w = MainWindow(city)
    w.show()
    return app.exec()
