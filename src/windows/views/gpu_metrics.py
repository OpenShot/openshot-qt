# SPDX-FileCopyrightText: 2026 OpenShot Studios, LLC
# SPDX-License-Identifier: GPL-3.0-or-later
"""One four-segment visualization for live preview and frozen export reports."""
import textwrap

from qt_api import (Qt, QWidget, QPainter, QColor, QRectF, QTimer, QVBoxLayout, QGridLayout,
                    QHBoxLayout, QLabel, QPushButton, QDockWidget, QFrame, QScrollArea, QPalette, QMainWindow)
from classes.gpu_metrics import N_, stages


class GpuSegments(QWidget):
    def __init__(self, translate=lambda text: text, parent=None, exporting=False):
        super().__init__(parent)
        self.translate, self.exporting, self.raw = translate, exporting, {}
        self.setFixedSize(62, 16)
        self.setAccessibleName(translate('GPU pipeline measurements'))
        self.set_snapshot({})

    def set_snapshot(self, raw):
        self.raw = dict(raw)
        self.rows = stages(self.raw, self.exporting)
        _ = self.translate
        labels = [_('Read'), _('Process'), _('Copy-free'),
                  _('Encode') if self.exporting else _('Display')]
        values = ['—' if row['percent'] is None else '%g%%' % round(row['percent'], 1)
                  for row in self.rows]
        if self.raw.get('native_available') is False:
            summary = _('GPU measurements are unavailable.')
        else:
            summary = ' · '.join('%s %s' % pair for pair in zip(labels, values))
        lines = [_('GPU acceleration'), summary,
                 _('Green: GPU · Amber: CPU involved · Gray: not measured')]
        if self.raw.get('device'):
            lines.insert(1, _('GPU: %s') % self.raw['device'])
        text = '\n'.join(lines)
        if self.raw.get('upload_failures'):
            text += '\n' + _('Some GPU work could not be completed.')
        self.setToolTip(text)
        self.setAccessibleDescription(text)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        for index, row in enumerate(self.rows):
            color = self.palette().color(QPalette.WindowText)
            color.setAlpha(64)
            if row['percent'] is not None:
                color = QColor('#2fbf71' if row['percent'] > 75 else '#d99b36')
            painter.setBrush(color)
            width = (self.width() - 12) / 4
            painter.drawRoundedRect(QRectF(index * (width + 4), 4, width, 8), 2, 2)
        painter.end()


class GpuWorkBar(QWidget):
    """A proportional work bar, without retaining per-frame history."""
    def __init__(self, parent=None, readback=False):
        super().__init__(parent)
        self.readback = readback
        self.percent = None
        self.setFixedHeight(7)
        self.setMinimumWidth(80)

    def set_percent(self, value):
        self.percent = value
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        bounds = QRectF(0, 0, self.width(), 7)
        track = self.palette().color(QPalette.WindowText)
        track.setAlpha(64)
        painter.setBrush(track if self.percent is None or self.readback else QColor('#d99b36'))
        painter.drawRoundedRect(bounds, 3, 3)
        if self.percent is not None and self.percent > 0:
            painter.setClipRect(QRectF(0, 0, self.width() * self.percent / 100, 7))
            painter.setBrush(QColor('#d99b36' if self.readback else '#2fbf71'))
            painter.drawRoundedRect(bounds, 3, 3)
        painter.end()


class GpuStageRow(QWidget):
    def __init__(self, translate, parent=None):
        super().__init__(parent)
        self.translate = translate
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        heading = QHBoxLayout()
        self.name = QLabel(self)
        self.value = QLabel(self)
        self.value.setStyleSheet('font-size: 17px; font-weight: 600;')
        heading.addWidget(self.name)
        heading.addStretch()
        heading.addWidget(self.value)
        layout.addLayout(heading)
        self.bar = GpuWorkBar(self)
        layout.addWidget(self.bar)
        self.caption = QLabel(self)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet('color: palette(mid); font-size: 11px;')
        layout.addWidget(self.caption)

    def set_stage(self, row):
        _ = self.translate
        self.name.setText(_(row['label']))
        self.value.setText('—' if row['percent'] is None else '%g%%' % round(row['percent'], 1))
        if row['warming']:
            self.caption.setText(_('Warming up: %s of %s %s') % (row['total'], row['warmup'], _(row['unit'])))
        elif row['percent'] is None:
            self.caption.setText(_('No measured work yet'))
        else:
            self.caption.setText('%s / %s %s' % (row['gpu'], row['total'], _(row['unit'])))
        self.bar.set_percent(row['percent'])
        self.setToolTip(textwrap.fill('%s: %s' % (_(row['label']), self.caption.text()), width=48))


class GpuMetricsDock(QDockWidget):
    def __init__(self, measurements, translate, parent=None):
        super().__init__(translate('GPU Inspector'), parent)
        self.setObjectName('dockGpuInspector')
        self.setToolTip(translate('GPU Inspector'))
        self.measurements, self.translate = measurements, translate
        surface = QWidget(self)
        surface.setObjectName('dockGpuInspectorContents')
        surface.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(surface)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QWidget(surface)
        self.panel = panel
        panel.setObjectName('gpuMetricsPanel')
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 18, 20, 20)
        layout.setSpacing(15)
        self.device = QLabel(panel)
        self.device.setWordWrap(True)
        self.device.setTextFormat(Qt.PlainText)
        self.device.setStyleSheet('font-weight: 600;')
        self.device.setToolTip(translate('The GPU that OpenShot uses through Vulkan'))
        layout.addWidget(self.device)
        top = QHBoxLayout()
        subtitle = QLabel(translate('Observed GPU work'), panel)
        subtitle.setStyleSheet('color: palette(mid); font-size: 11px;')
        top.addWidget(subtitle)
        top.addStretch()
        reset = QPushButton(translate('Reset'), panel)
        reset.setToolTip(translate('Reset measurements'))
        reset.clicked.connect(self.reset)
        top.addWidget(reset)
        layout.addLayout(top)
        self.notice = QLabel(panel)
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet('color: #d99b36; font-size: 11px;')
        layout.addWidget(self.notice)
        self.stage_rows = [GpuStageRow(translate, panel) for _ in range(4)]
        for row in self.stage_rows:
            layout.addWidget(row)
        self.encode_row = GpuStageRow(translate, panel)
        layout.addWidget(self.encode_row)
        divider = QFrame(panel)
        divider.setFrameShape(QFrame.HLine)
        layout.addWidget(divider)
        transfer_title = QLabel(translate('CPU transfers'), panel)
        transfer_title.setToolTip(translate('Memory transfers'))
        layout.addWidget(transfer_title)
        # Two columns, so translated captions fit a narrow dock.
        transfers = QGridLayout()
        transfers.setHorizontalSpacing(15)
        self.transfer_values = {}
        for index, (key, title, hint) in enumerate([
                ('readbacks', N_('Readbacks'), N_('Images copied from GPU to RAM')),
                ('uploads', N_('Uploads'), N_('Images copied from RAM to GPU')),
                ('upload_failures', N_('Upload failures'), N_('Images that could not upload to GPU')),
                ('image_sources', N_('Image requests'), N_('Frames requested from still images'))]):
            column = QVBoxLayout()
            number = QLabel('—', panel)
            number.setStyleSheet('font-size: 19px; font-weight: 600;')
            caption = QLabel(translate(title), panel)
            caption.setWordWrap(True)
            caption.setStyleSheet('color: palette(mid); font-size: 11px;')
            tooltip = textwrap.fill(translate(hint), width=48)
            number.setToolTip(tooltip)
            caption.setToolTip(tooltip)
            column.addWidget(number)
            column.addWidget(caption)
            transfers.addLayout(column, index // 2, index % 2)
            self.transfer_values[key] = number
        layout.addLayout(transfers)
        self.details = QLabel(panel)
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.PlainText)
        self.details.setStyleSheet('color: palette(mid); font-size: 11px;')
        layout.addWidget(self.details)
        self.reason_bars = []
        for _ in range(5):
            row = QWidget(panel)
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            label = QLabel(row)
            label.setWordWrap(True)
            label.setStyleSheet('font-size: 11px;')
            bar = GpuWorkBar(row, readback=True)
            row_layout.addWidget(label)
            row_layout.addWidget(bar)
            layout.addWidget(row)
            self.reason_bars.append((row, label, bar))
        layout.addStretch()
        scroll = QScrollArea(self)
        scroll.setObjectName('gpuMetricsScroll')
        scroll.setAutoFillBackground(False)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        # Content wraps to the dock's width; it never scrolls sideways.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(surface)
        self.scroll = scroll
        scroll.viewport().setAutoFillBackground(False)
        surface.setAutoFillBackground(False)
        panel.setAutoFillBackground(False)
        self.setWidget(scroll)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.visibilityChanged.connect(self._visibility_changed)
        self.refresh()

    def ensure_attached(self):
        window = self.parentWidget()
        if isinstance(window, QMainWindow) and window.dockWidgetArea(self) == Qt.NoDockWidgetArea:
            # Built-in views remove optional docks. Showing an orphaned dock
            # directly can paint it over the central widgets instead of docking.
            window.addDockWidget(Qt.RightDockWidgetArea, self)
            if self.isFloating():
                self.setFloating(False)
            style_docks = getattr(window, 'style_dock_widgets', None)
            if callable(style_docks):
                style_docks()

    def _visibility_changed(self, visible):
        if visible:
            self.ensure_attached()
            self.timer.start()
        else:
            self.timer.stop()

    def reset(self):
        self.measurements.reset()
        self.refresh()

    def refresh(self):
        raw = self.measurements.snapshot()
        available = raw.get('native_available', True)
        self.notice.setText(self.translate('Native work counters are unavailable in the loaded library. Rebuild libopenshot and restart OpenShot. Display measurements remain available.'))
        self.notice.setVisible(not available)
        self.device.setText(raw.get('device') or '')
        self.device.setVisible(bool(raw.get('device')))
        for widget, row in zip(self.stage_rows, stages(raw)):
            widget.set_stage(row)
        self.encode_row.set_stage(stages(raw, exporting=True)[3])
        self.encode_row.setVisible(bool(raw.get('encode_gpu', 0) or raw.get('encode_cpu', 0)))
        for key, label in self.transfer_values.items():
            label.setText(str(raw.get(key, 0)) if available else '—')
        reasons = sorted(((reason, count) for reason, count in raw.get('readback_reasons', {}).items() if count),
                         key=lambda item: -item[1])
        for index, (widget, label, bar) in enumerate(self.reason_bars):
            widget.setVisible(index < len(reasons))
            if index < len(reasons):
                reason, count = reasons[index]
                label.setText('%s: %s' % (self.translate(reason), count))
                bar.set_percent(100 * count / max(1, raw.get('readbacks', count)))
        self.details.setText(self.translate('Image sources are expected CPU-origin work, not GPU decode failures.') if available else '')
        if reasons:
            self.details.setText(self.details.text() + '\n' + self.translate('Readback causes'))
        self.panel.setToolTip('\n'.join(textwrap.fill(self.translate(line), width=48) for line in (
            'Green: GPU · Amber: CPU involved',
            'Copy-free: no GPU-to-CPU transfer.',
        )))
        # Never narrower than the content, which wraps instead of scrolling sideways.
        self.scroll.setMinimumWidth(self.scroll.widget().minimumSizeHint().width()
                                    + self.scroll.verticalScrollBar().sizeHint().width())


class GpuPreviewSegments(GpuSegments):
    def __init__(self, measurements, translate, window, parent=None):
        super().__init__(translate, parent)
        self.measurements, self.window = measurements, window
        self.setCursor(Qt.PointingHandCursor)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        self.set_snapshot(self.measurements.snapshot())
        self.setAccessibleDescription(self.toolTip() + '\n' + self.translate('Click to toggle GPU Inspector.'))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            # Opening or closing a dock resizes the timeline; preserve its range.
            begin_layout = getattr(getattr(self.window, 'timeline', None), 'begin_properties_layout_change', None)
            if begin_layout:
                begin_layout()
            dock = getattr(self.window, 'gpuMetricsDock', None)
            if dock is not None and not dock.isHidden():
                dock.hide()
            else:
                if dock is None:
                    dock = self.window.gpuMetricsDock = GpuMetricsDock(self.measurements, self.translate, self.window)
                dock.ensure_attached()
                dock.show()
                dock.raise_()
        super().mouseReleaseEvent(event)
