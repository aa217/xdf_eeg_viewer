"""XDF Viewer - a desktop app for browsing XDF (LSL) recordings.

Run:
    python xdf_viewer.py [file.xdf]

Features:
    * Open files through a normal file-explorer dialog (or drag and drop).
    * Stacked traces with a user-definable number of channels per screen and a
      vertical scrollbar for recordings with more channels than fit on screen.
    * Per-trace amplitude ticks in the stream's own unit (e.g. microvolts).
    * Metadata panel exposing everything the XDF file carries: stream header,
      channel table (label / unit / type / location), footer, clock offsets,
      segments and derived statistics.
    * Marker streams drawn as annotated vertical lines over the signal.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# This code uses PyQt6-only APIs (e.g. QtGui.QAction), so don't let pyqtgraph pick PyQt5.
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PyQt6")

import numpy as np
import pyqtgraph as pg
import pyxdf
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

APP_NAME = "XDF Viewer"

SCROLLBAR_QSS = """
QScrollBar:vertical   { background: #eceff2; width: 16px; margin: 0; border: 1px solid #c8ccd2; }
QScrollBar:horizontal { background: #eceff2; height: 16px; margin: 0; border: 1px solid #c8ccd2; }
QScrollBar::handle { background: #8a929c; border-radius: 4px; }
QScrollBar::handle:hover { background: #5f6873; }
QScrollBar::handle:vertical   { min-height: 24px; margin: 2px; }
QScrollBar::handle:horizontal { min-width: 24px;  margin: 2px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:disabled { background: #f5f6f7; }
QScrollBar::handle:disabled { background: #d5d8dc; }
"""


def _tolerate_float_sample_count():
    """pyxdf 1.17.5 calls int() on the footer's <sample_count>; some writers emit '101587.0'."""
    original = getattr(pyxdf.pyxdf, "_truncate_corrupted_offsets", None)
    if original is None:
        return

    def normalise(value):
        try:
            return str(int(float(value)))
        except (TypeError, ValueError):
            return value

    def patched(temp, streams):
        for stream in streams.values():
            info = (stream.get("footer") or {}).get("info") or {}
            if info.get("sample_count"):
                info["sample_count"] = [normalise(v) for v in info["sample_count"]]
        return original(temp, streams)

    pyxdf.pyxdf._truncate_corrupted_offsets = patched


_tolerate_float_sample_count()


# --------------------------------------------------------------------------- #
# XDF helpers
# --------------------------------------------------------------------------- #
def first(value, default=""):
    """XDF metadata values are wrapped in single-element lists."""
    while isinstance(value, list):
        if not value:
            return default
        value = value[0]
    return default if value is None else value


def _channel_nodes(stream):
    try:
        return stream["info"]["desc"][0]["channels"][0]["channel"]
    except (TypeError, KeyError, IndexError):
        return []


def channel_table(stream):
    """One dict per channel; always exactly channel_count rows."""
    try:
        n = int(float(first(stream["info"]["channel_count"], 0) or 0))
    except (TypeError, ValueError):
        n = 0
    rows = []
    for i, node in enumerate(_channel_nodes(stream)):
        if not isinstance(node, dict):
            continue
        loc = first(node.get("location"), None)
        location = ""
        if isinstance(loc, dict):
            location = ", ".join(
                f"{axis}={first(loc.get(axis))}" for axis in ("X", "Y", "Z") if loc.get(axis)
            )
        rows.append(
            {
                "label": str(first(node.get("label"), f"ch{i + 1}")),
                "unit": str(first(node.get("unit"), "")),
                "type": str(first(node.get("type"), "")),
                "location": location,
            }
        )
    while len(rows) < n:
        rows.append({"label": f"ch{len(rows) + 1}", "unit": "", "type": "", "location": ""})
    return rows[:n] if n else rows


def stream_unit(stream):
    units = {row["unit"] for row in channel_table(stream) if row["unit"]}
    return units.pop() if len(units) == 1 else "a.u."


def is_numeric(stream):
    data = np.asarray(stream["time_series"])
    return data.ndim == 2 and data.dtype.kind in "fiub" and data.size > 0


def describe(stream):
    info = stream["info"]
    n_samples = np.shape(stream["time_series"])[0]
    return (
        f"{first(info['name'])} [{first(info['type'])}] "
        f"{first(info['channel_count'])} ch @ {first(info['nominal_srate'])} Hz "
        f"({n_samples} samples)"
    )


# --------------------------------------------------------------------------- #
# Axes
# --------------------------------------------------------------------------- #
class ChannelAxis(pg.AxisItem):
    """Left axis: one channel label sitting on that channel's baseline."""

    def __init__(self):
        super().__init__(orientation="left")
        self.entries: list[tuple[float, str]] = []

    def set_entries(self, entries):
        self.entries = [(float(y), str(text)) for y, text in entries]
        self.picture = None
        self.update()

    def tickValues(self, minVal, maxVal, size):
        lo, hi = min(minVal, maxVal), max(minVal, maxVal)
        return [(1.0, [y for y, _ in self.entries if lo <= y <= hi])]

    def tickStrings(self, values, scale, spacing):
        lookup = {round(y, 6): text for y, text in self.entries}
        return [lookup.get(round(v, 6), "") for v in values]


class AmplitudeAxis(pg.AxisItem):
    """Right axis: amplitude ticks in stream units around each channel baseline."""

    def __init__(self):
        super().__init__(orientation="right")
        self.baselines = np.zeros(0)
        self.step = 1.0

    def configure(self, baselines, step):
        self.baselines = np.asarray(baselines, dtype=float)
        self.step = float(step) or 1.0
        self.picture = None
        self.update()

    def tickValues(self, minVal, maxVal, size):
        lo, hi = min(minVal, maxVal), max(minVal, maxVal)
        ticks = [
            base + k * self.step
            for base in self.baselines
            for k in (-1, 0, 1)
            if lo <= base + k * self.step <= hi
        ]
        return [(1.0, ticks)]

    def tickStrings(self, values, scale, spacing):
        if self.baselines.size == 0:
            return ["" for _ in values]
        out = []
        for value in values:
            nearest = self.baselines[int(np.argmin(np.abs(self.baselines - value)))]
            delta = value - nearest
            out.append("0" if abs(delta) < self.step * 1e-6 else f"{delta:+.4g}")
        return out


# --------------------------------------------------------------------------- #
# Plot panel
# --------------------------------------------------------------------------- #
class TracePanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.data = np.zeros((0, 0), dtype=np.float32)
        self.times = np.zeros(0)
        self.labels: list[str] = []
        self.unit = "a.u."
        self.markers: list[tuple[float, str]] = []

        self.window = 10.0
        self.start = 0.0
        self.duration = 0.0
        self.spacing = 1.0
        self.per_page = 8
        self.top_channel = 0

        self.channel_axis = ChannelAxis()
        self.amplitude_axis = AmplitudeAxis()
        self.plot = pg.PlotWidget(
            axisItems={"left": self.channel_axis, "right": self.amplitude_axis}
        )
        self.plot.setBackground("w")
        self.plot.showGrid(x=True, y=False, alpha=0.25)
        self.plot.setLabel("bottom", "time", units="s")
        self.plot.setMenuEnabled(False)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.hideButtons()
        self.plot.showAxis("right")

        self.vscroll = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Vertical)
        self.vscroll.valueChanged.connect(self._on_vscroll)
        self.hscroll = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Horizontal)
        self.hscroll.valueChanged.connect(self._on_hscroll)
        # the native Windows 11 scrollbar is nearly invisible until hovered
        for bar in (self.vscroll, self.hscroll):
            bar.setStyleSheet(SCROLLBAR_QSS)
        self.vscroll.setToolTip("Scroll through channels")
        self.hscroll.setToolTip("Scroll through time")
        self.readout = QtWidgets.QLabel("--")

        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.addWidget(self.plot, 0, 0)
        grid.addWidget(self.vscroll, 0, 1)
        grid.addWidget(self.hscroll, 1, 0)
        grid.addWidget(self.readout, 2, 0, 1, 2)

        self.curves: list[pg.PlotDataItem] = []
        self.marker_items: list[pg.InfiniteLine] = []
        self._suppress = False

    # -- data ------------------------------------------------------------- #
    def set_stream(self, stream, markers=(), remove_dc=True):
        raw = np.asarray(stream["time_series"], dtype=np.float32)
        self.data = (raw - np.median(raw, axis=0)) if remove_dc else raw
        stamps = np.asarray(stream["time_stamps"], dtype=float)
        origin = float(stamps[0]) if stamps.size else 0.0
        self.times = stamps - origin
        self.labels = [row["label"] for row in channel_table(stream)]
        self.unit = stream_unit(stream)
        self.duration = float(self.times[-1]) if self.times.size else 0.0
        self.markers = [(t - origin, text) for t, text in markers]

        self.plot.setLabel("right", f"amplitude about each baseline ({self.unit})")
        self.start = 0.0
        self.top_channel = 0
        self.spacing = self.auto_spacing()
        self._rebuild_items()
        self._sync_scrollbars()
        self.redraw()

    def auto_spacing(self):
        if self.data.size == 0:
            return 1.0
        spread = float(np.median(np.abs(self.data)))
        return 8.0 * spread if spread > 0 else 1.0

    def _rebuild_items(self):
        for item in self.curves + self.marker_items:
            self.plot.removeItem(item)
        self.curves, self.marker_items = [], []

        for i in range(self.n_channels):
            curve = self.plot.plot(pen=pg.mkPen(pg.intColor(i, hues=9, values=2, maxValue=190)))
            curve.setDownsampling(auto=True, method="peak")
            curve.setClipToView(True)
            self.curves.append(curve)

        # cap the overlay so a marker-heavy file cannot stall the scene graph
        for i, (t, text) in enumerate(self.markers[:2000]):
            line = pg.InfiniteLine(
                pos=t,
                angle=90,
                pen=pg.mkPen((200, 60, 60), style=QtCore.Qt.PenStyle.DashLine),
                label=text,
                # stagger heights so labels of closely spaced events stay readable
                labelOpts={
                    "position": 0.97 - 0.06 * (i % 4),
                    "color": (160, 40, 40),
                    "movable": False,
                },
            )
            self.plot.addItem(line)
            self.marker_items.append(line)

    @property
    def n_channels(self):
        return int(self.data.shape[1]) if self.data.ndim == 2 else 0

    @property
    def visible_count(self):
        return max(1, min(self.per_page, self.n_channels))

    # -- controls --------------------------------------------------------- #
    def set_per_page(self, value):
        self.per_page = max(1, int(value))
        self.top_channel = min(self.top_channel, max(0, self.n_channels - self.visible_count))
        self._sync_scrollbars()
        self.redraw()

    def set_window(self, seconds):
        self.window = max(0.05, float(seconds))
        self.start = min(self.start, max(0.0, self.duration - self.window))
        self._sync_scrollbars()
        self.redraw()

    def set_spacing(self, value):
        self.spacing = max(1e-9, float(value))
        self.redraw()

    def scale_spacing(self, factor):
        self.set_spacing(self.spacing * factor)

    def set_start(self, seconds):
        self.start = float(np.clip(seconds, 0.0, max(0.0, self.duration - self.window)))
        self._sync_scrollbars()
        self.redraw()

    def _sync_scrollbars(self):
        self._suppress = True
        max_top = max(0, self.n_channels - self.visible_count)
        self.vscroll.setRange(0, max_top)
        self.vscroll.setPageStep(self.visible_count)
        self.vscroll.setValue(min(self.top_channel, max_top))
        self.vscroll.setEnabled(max_top > 0)

        # 100 steps per second keeps sub-second precision on an integer scrollbar
        span = max(0.0, self.duration - self.window)
        self.hscroll.setRange(0, int(round(span * 100)))
        self.hscroll.setPageStep(max(1, int(self.window * 100)))
        self.hscroll.setSingleStep(max(1, int(self.window * 10)))
        self.hscroll.setValue(int(round(self.start * 100)))
        self.hscroll.setEnabled(span > 0)
        self._suppress = False

    def _on_vscroll(self, value):
        if not self._suppress:
            self.top_channel = int(value)
            self.redraw()

    def _on_hscroll(self, value):
        if not self._suppress:
            self.start = float(np.clip(value / 100.0, 0.0, max(0.0, self.duration - self.window)))
            self.redraw()

    # -- drawing ---------------------------------------------------------- #
    def redraw(self):
        if self.n_channels == 0:
            return
        lo, hi = np.searchsorted(self.times, [self.start, self.start + self.window])
        lo, hi = int(lo), int(min(hi + 1, self.times.size))
        t = self.times[lo:hi]
        chunk = self.data[lo:hi]

        top, count = self.top_channel, self.visible_count
        baselines = -np.arange(top, top + count, dtype=float) * self.spacing

        for i, curve in enumerate(self.curves):
            visible = top <= i < top + count
            curve.setVisible(visible)
            if visible:
                curve.setData(t, chunk[:, i] - i * self.spacing)

        self.plot.setXRange(self.start, self.start + self.window, padding=0)
        self.plot.setYRange(
            baselines[-1] - 0.6 * self.spacing, baselines[0] + 0.6 * self.spacing, padding=0
        )
        self.channel_axis.set_entries(zip(baselines, self.labels[top : top + count]))
        self.amplitude_axis.configure(baselines, self.spacing / 4.0)
        self.readout.setText(
            f"t = {self.start:.2f} – {self.start + self.window:.2f} s of {self.duration:.2f} s"
            f"   |   channels {top + 1}–{top + count} of {self.n_channels}"
            f"   |   amplitude tick = {self.spacing / 4.0:.4g} {self.unit}"
        )


# --------------------------------------------------------------------------- #
# Metadata panel
# --------------------------------------------------------------------------- #
class MetadataPanel(QtWidgets.QTabWidget):
    def __init__(self):
        super().__init__()
        self.summary = QtWidgets.QTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setLineWrapMode(QtWidgets.QTextEdit.LineWrapMode.NoWrap)
        self.summary.setFont(QtGui.QFont("Consolas", 9))

        self.channels = QtWidgets.QTableWidget(0, 5)
        self.channels.setHorizontalHeaderLabels(["#", "label", "unit", "type", "location"])
        self.channels.verticalHeader().setVisible(False)
        self.channels.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)

        self.raw = QtWidgets.QTreeWidget()
        self.raw.setHeaderLabels(["field", "value"])

        self.addTab(self.summary, "Summary")
        self.addTab(self.channels, "Channels")
        self.addTab(self.raw, "All metadata")

    def update_for(self, path, header, streams, stream):
        self._fill_summary(path, header, streams, stream)
        self._fill_channels(stream)
        self._fill_raw(header, streams)

    def _fill_summary(self, path, header, streams, stream):
        info = stream["info"]
        data = np.asarray(stream["time_series"])
        stamps = np.asarray(stream["time_stamps"], dtype=float)
        duration = float(stamps[-1] - stamps[0]) if stamps.size > 1 else 0.0
        nominal = float(first(info.get("nominal_srate"), 0) or 0)
        effective = float(info.get("effective_srate") or 0) or (
            data.shape[0] / duration if duration else 0.0
        )
        footer = (stream.get("footer") or {}).get("info", {})
        offset_block = footer.get("clock_offsets") or [{}]
        offsets = offset_block[0].get("offset", []) if isinstance(offset_block[0], dict) else []
        segments = info.get("segments") or []

        file_info = header.get("info", {})
        rows = [
            ("File", str(path)),
            ("Recorded", first(file_info.get("datetime"), "?")),
            ("XDF version", first(file_info.get("version"), "?")),
            ("Streams in file", str(len(streams))),
            ("", ""),
            ("Stream name", first(info.get("name"))),
            ("Stream type", first(info.get("type"))),
            ("Stream id", str(info.get("stream_id", ""))),
            ("Source id", first(info.get("source_id"))),
            ("UID", first(info.get("uid"))),
            ("Hostname", first(info.get("hostname"))),
            ("Session id", first(info.get("session_id"))),
            ("Created at", first(info.get("created_at"))),
            ("", ""),
            ("Channel count", first(info.get("channel_count"))),
            ("Channel format", first(info.get("channel_format"))),
            ("Channel unit", stream_unit(stream)),
            ("Nominal sampling rate", f"{nominal:g} Hz"),
            ("Effective sampling rate", f"{effective:.4f} Hz"),
            ("Samples", str(data.shape[0])),
            ("Duration", f"{duration:.3f} s"),
            ("First timestamp", first(footer.get("first_timestamp"), "")),
            ("Last timestamp", first(footer.get("last_timestamp"), "")),
            ("Contiguous segments", str(len(segments))),
            ("Clock-offset measurements", str(len(offsets))),
        ]
        if stamps.size > 1:
            gaps = np.diff(stamps)
            rows += [
                ("Median sample interval", f"{np.median(gaps) * 1000:.4f} ms"),
                ("Largest gap", f"{gaps.max() * 1000:.4f} ms"),
            ]
        if data.size:
            rows += [
                ("Value range", f"{data.min():.6g} .. {data.max():.6g} {stream_unit(stream)}"),
            ]

        width = max(len(key) for key, _ in rows)
        text = "\n".join(f"{key.ljust(width)}  {value}" if key else "" for key, value in rows)
        text += "\n\nAll streams in file\n" + "\n".join(
            f"  [{i}] {describe(s)}" for i, s in enumerate(streams)
        )
        self.summary.setPlainText(text)

    def _fill_channels(self, stream):
        rows = channel_table(stream)
        self.channels.setRowCount(len(rows))
        for r, row in enumerate(rows):
            values = [str(r + 1), row["label"], row["unit"], row["type"], row["location"]]
            for c, value in enumerate(values):
                self.channels.setItem(r, c, QtWidgets.QTableWidgetItem(value))
        self.channels.resizeColumnsToContents()

    def _fill_raw(self, header, streams):
        self.raw.clear()
        root = QtWidgets.QTreeWidgetItem(["file header", ""])
        self._add_node(root, header)
        self.raw.addTopLevelItem(root)
        for i, stream in enumerate(streams):
            node = QtWidgets.QTreeWidgetItem([f"stream {i}: {first(stream['info']['name'])}", ""])
            self._add_node(node, {"info": stream["info"], "footer": stream.get("footer")})
            self.raw.addTopLevelItem(node)
        self.raw.expandToDepth(1)
        self.raw.resizeColumnToContents(0)

    def _add_node(self, parent, value, depth=0):
        if depth > 8:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(child, list) and len(child) == 1 and not isinstance(child[0], (dict, list)):
                    parent.addChild(QtWidgets.QTreeWidgetItem([str(key), str(child[0])]))
                elif isinstance(child, (dict, list)):
                    node = QtWidgets.QTreeWidgetItem([str(key), ""])
                    parent.addChild(node)
                    self._add_node(node, child, depth + 1)
                else:
                    parent.addChild(QtWidgets.QTreeWidgetItem([str(key), str(child)]))
        elif isinstance(value, list):
            if len(value) > 200:
                parent.addChild(QtWidgets.QTreeWidgetItem([f"({len(value)} items)", "truncated"]))
                value = value[:200]
            for i, child in enumerate(value):
                if isinstance(child, (dict, list)):
                    node = QtWidgets.QTreeWidgetItem([f"[{i}]", ""])
                    parent.addChild(node)
                    self._add_node(node, child, depth + 1)
                else:
                    parent.addChild(QtWidgets.QTreeWidgetItem([f"[{i}]", str(child)]))
        else:
            parent.addChild(QtWidgets.QTreeWidgetItem(["", str(value)]))


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, path=None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 860)
        self.setAcceptDrops(True)

        self.streams: list[dict] = []
        self.header: dict = {}
        self.path: Path | None = None

        self.panel = TracePanel()
        self.metadata = MetadataPanel()
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        splitter.addWidget(self.panel)
        splitter.addWidget(self.metadata)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([1000, 440])
        self.setCentralWidget(splitter)

        self._build_menu()
        self._build_toolbar()
        self.statusBar().showMessage("Open an XDF file to begin (File > Open, or drag one in)")

        if path:
            self.load(Path(path))

    # -- ui --------------------------------------------------------------- #
    def _build_toolbar(self):
        bar = self.addToolBar("controls")
        bar.setMovable(False)
        bar.addAction(self.act_open)
        bar.addSeparator()

        bar.addWidget(QtWidgets.QLabel(" Stream: "))
        self.stream_box = QtWidgets.QComboBox()
        self.stream_box.setMinimumWidth(260)
        self.stream_box.currentIndexChanged.connect(lambda _: self._show_current_stream())
        bar.addWidget(self.stream_box)
        bar.addSeparator()

        bar.addWidget(QtWidgets.QLabel(" Channels/screen: "))
        self.per_page_box = QtWidgets.QSpinBox()
        self.per_page_box.setRange(1, 512)
        self.per_page_box.setValue(8)
        self.per_page_box.valueChanged.connect(self.panel.set_per_page)
        bar.addWidget(self.per_page_box)
        bar.addSeparator()

        bar.addWidget(QtWidgets.QLabel(" Window (s): "))
        self.window_box = QtWidgets.QDoubleSpinBox()
        self.window_box.setRange(0.05, 100000.0)
        self.window_box.setDecimals(2)
        self.window_box.setValue(10.0)
        self.window_box.valueChanged.connect(self.panel.set_window)
        bar.addWidget(self.window_box)
        bar.addSeparator()

        bar.addWidget(QtWidgets.QLabel(" Spacing: "))
        self.spacing_box = QtWidgets.QDoubleSpinBox()
        self.spacing_box.setRange(1e-6, 1e9)
        self.spacing_box.setDecimals(4)
        self.spacing_box.setValue(1.0)
        self.spacing_box.valueChanged.connect(self.panel.set_spacing)
        bar.addWidget(self.spacing_box)
        self.spacing_unit = QtWidgets.QLabel(" a.u. ")
        bar.addWidget(self.spacing_unit)

        auto = QtGui.QAction("Auto scale", self)
        auto.triggered.connect(self._auto_scale)
        bar.addAction(auto)
        bar.addSeparator()

        self.dc_box = QtWidgets.QCheckBox("Remove DC")
        self.dc_box.setChecked(True)
        self.dc_box.toggled.connect(lambda _: self._show_current_stream(keep_view=True))
        bar.addWidget(self.dc_box)

    def _build_menu(self):
        self.act_open = QtGui.QAction("&Open XDF…", self)
        self.act_open.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.act_open.triggered.connect(self.browse)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.act_open)
        file_menu.addSeparator()
        quit_action = file_menu.addAction("E&xit")
        quit_action.setShortcut(QtGui.QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)

        help_menu = self.menuBar().addMenu("&Help")
        help_menu.addAction("Keyboard shortcuts").triggered.connect(self._show_help)

    def _show_help(self):
        QtWidgets.QMessageBox.information(
            self,
            "Keyboard shortcuts",
            "Left / Right\tscroll time by half a window\n"
            "Page Up / Down\tscroll through channels\n"
            "Up / Down\tincrease / decrease amplitude\n"
            "+ / -\tlengthen / shorten the time window\n"
            "Ctrl+O\topen a file\n\n"
            "The scrollbars on the right and bottom edges move through channels and time.",
        )

    # -- file handling ---------------------------------------------------- #
    def browse(self):
        start_dir = str(self.path.parent) if self.path else str(Path.home())
        name, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open XDF recording", start_dir, "XDF recordings (*.xdf *.xdfz);;All files (*)"
        )
        if name:
            self.load(Path(name))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            self.load(Path(urls[0].toLocalFile()))

    def load(self, path: Path):
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            streams, header = pyxdf.load_xdf(str(path))
        except Exception as exc:  # surfaced to the user rather than crashing the app
            QtWidgets.QMessageBox.critical(self, APP_NAME, f"Could not read {path.name}:\n\n{exc}")
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self.path, self.header, self.streams = path, header, streams
        self.setWindowTitle(f"{APP_NAME} - {path.name}")

        numeric = [i for i, s in enumerate(streams) if is_numeric(s)]
        if not numeric:
            QtWidgets.QMessageBox.warning(self, APP_NAME, "This file has no numeric streams to plot.")
            return

        self.stream_box.blockSignals(True)
        self.stream_box.clear()
        for i in numeric:
            self.stream_box.addItem(describe(streams[i]), i)
        self.stream_box.setCurrentIndex(0)
        self.stream_box.blockSignals(False)
        self._show_current_stream()

    def _marker_events(self):
        events = []
        for stream in self.streams:
            if is_numeric(stream):
                continue
            stamps = np.asarray(stream["time_stamps"], dtype=float)
            for t, value in zip(stamps, stream["time_series"]):
                events.append((float(t), str(first(value, ""))))
        return events

    def _show_current_stream(self, keep_view=False):
        index = self.stream_box.currentData()
        if index is None or not self.streams:
            return
        stream = self.streams[index]
        start, top, spacing = self.panel.start, self.panel.top_channel, self.panel.spacing

        self.panel.per_page = self.per_page_box.value()
        self.panel.window = self.window_box.value()
        self.panel.set_stream(stream, self._marker_events(), remove_dc=self.dc_box.isChecked())

        if keep_view:
            self.panel.top_channel = min(top, max(0, self.panel.n_channels - self.panel.visible_count))
            self.panel.set_spacing(spacing)
            self.panel.set_start(start)
        self.spacing_unit.setText(f" {self.panel.unit} ")
        self._sync_spacing_box()
        self.metadata.update_for(self.path, self.header, self.streams, stream)
        self.statusBar().showMessage(f"{self.path.name}  |  {describe(stream)}")

    def _auto_scale(self):
        self.panel.set_spacing(self.panel.auto_spacing())
        self._sync_spacing_box()

    def _sync_spacing_box(self):
        self.spacing_box.blockSignals(True)
        self.spacing_box.setValue(self.panel.spacing)
        self.spacing_box.blockSignals(False)

    # -- keyboard --------------------------------------------------------- #
    def keyPressEvent(self, event):
        key = event.key()
        panel = self.panel
        if key == QtCore.Qt.Key.Key_Right:
            panel.set_start(panel.start + panel.window / 2)
        elif key == QtCore.Qt.Key.Key_Left:
            panel.set_start(panel.start - panel.window / 2)
        elif key == QtCore.Qt.Key.Key_Up:
            panel.scale_spacing(1 / 1.25)
            self._sync_spacing_box()
        elif key == QtCore.Qt.Key.Key_Down:
            panel.scale_spacing(1.25)
            self._sync_spacing_box()
        elif key == QtCore.Qt.Key.Key_PageDown:
            panel.vscroll.setValue(panel.vscroll.value() + panel.visible_count)
        elif key == QtCore.Qt.Key.Key_PageUp:
            panel.vscroll.setValue(panel.vscroll.value() - panel.visible_count)
        elif key in (QtCore.Qt.Key.Key_Plus, QtCore.Qt.Key.Key_Equal):
            self.window_box.setValue(min(panel.window * 1.5, max(panel.duration, 0.05)))
        elif key == QtCore.Qt.Key.Key_Minus:
            self.window_box.setValue(panel.window / 1.5)
        else:
            super().keyPressEvent(event)


def main():
    pg.setConfigOptions(antialias=False)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = MainWindow(sys.argv[1] if len(sys.argv) > 1 else None)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
