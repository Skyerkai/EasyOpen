import json
import os
import statistics
import time
import zipfile

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from utils.runtime_paths import indexes_dir, logs_dir


class PerformancePanelDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Performance Metrics")
        self.resize(980, 620)
        self._setup_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(2000)
        self.refresh()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)

        log_page = QWidget()
        log_layout = QVBoxLayout(log_page)
        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(["Time", "Metric", "Elapsed ms", "Count", "Path/Query", "Details"])
        self.table.setSortingEnabled(True)
        log_layout.addWidget(self.table, 1)
        self.tabs.addTab(log_page, "日志")

        summary_page = QWidget()
        summary_layout = QVBoxLayout(summary_page)
        self.summary_table = QTableWidget(0, 5, self)
        self.summary_table.setHorizontalHeaderLabels(["Metric", "Count", "P50 ms", "P95 ms", "Max ms"])
        summary_layout.addWidget(self.summary_table)
        self.tabs.addTab(summary_page, "P50/P95")

        slow_page = QWidget()
        slow_layout = QVBoxLayout(slow_page)
        self.slow_table = QTableWidget(0, 4, self)
        self.slow_table.setHorizontalHeaderLabels(["Metric", "Elapsed ms", "Count", "Path/Query"])
        slow_layout.addWidget(self.slow_table)
        self.tabs.addTab(slow_page, "慢路径")

        layout.addWidget(self.tabs, 1)

        row = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear_metrics)
        self.export_button = QPushButton("导出诊断包")
        self.export_button.clicked.connect(self.export_diagnostics)
        self.auto_refresh_check = QCheckBox("自动刷新")
        self.auto_refresh_check.setChecked(True)
        self.auto_refresh_check.toggled.connect(lambda checked: self._timer.start(2000) if checked else self._timer.stop())
        row.addWidget(self.refresh_button)
        row.addWidget(self.clear_button)
        row.addWidget(self.export_button)
        row.addWidget(self.auto_refresh_check)
        row.addStretch(1)
        layout.addLayout(row)

    def _metric_path(self):
        return logs_dir() / "performance_metrics.jsonl"

    def refresh(self):
        rows = self._read_metrics(limit=1000)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for payload in reversed(rows):
            self._append_row(payload)
        self.table.resizeColumnsToContents()
        self.table.setSortingEnabled(True)
        self._refresh_summary(rows)
        self._refresh_slow_paths(rows)

    def _read_metrics(self, limit=None):
        rows = []
        path = self._metric_path()
        if not path.exists():
            return rows
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            if limit:
                lines = lines[-limit:]
            for line in lines:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        except Exception:
            return []
        return rows

    def _append_row(self, payload: dict):
        row = self.table.rowCount()
        self.table.insertRow(row)
        ts = payload.get("ts", 0)
        ts_text = time.strftime("%H:%M:%S", time.localtime(ts)) if ts else ""
        details = {
            key: value
            for key, value in payload.items()
            if key not in {"ts", "metric", "elapsed_ms", "count", "path", "query"}
        }
        values = [
            ts_text,
            str(payload.get("metric", "")),
            f"{float(payload.get('elapsed_ms', 0)):.1f}" if "elapsed_ms" in payload else "",
            str(payload.get("count", "")),
            str(payload.get("path") or payload.get("query") or ""),
            json.dumps(details, ensure_ascii=False),
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if self._is_slow(payload):
                item.setBackground(QColor("#ffd9d9"))
            self.table.setItem(row, column, item)

    def _threshold_for(self, metric: str) -> float:
        thresholds = {
            "directory_first_paint": 300.0,
            "large_directory_10k_ready": 1200.0,
            "search_response": 250.0,
            "navigation_expand": 300.0,
            "startup": 2000.0,
        }
        return thresholds.get(metric, 500.0)

    def _is_slow(self, payload: dict) -> bool:
        if "elapsed_ms" not in payload:
            return False
        return float(payload.get("elapsed_ms", 0)) > self._threshold_for(str(payload.get("metric", "")))

    def _percentile(self, values, ratio: float):
        if not values:
            return 0.0
        ordered = sorted(float(v) for v in values)
        index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * ratio)))
        return ordered[index]

    def _refresh_summary(self, rows):
        grouped = {}
        for payload in rows:
            if "elapsed_ms" not in payload:
                continue
            grouped.setdefault(payload.get("metric", ""), []).append(float(payload.get("elapsed_ms", 0)))
        self.summary_table.setRowCount(0)
        for metric, values in sorted(grouped.items()):
            row = self.summary_table.rowCount()
            self.summary_table.insertRow(row)
            cells = [
                metric,
                str(len(values)),
                f"{statistics.median(values):.1f}",
                f"{self._percentile(values, 0.95):.1f}",
                f"{max(values):.1f}",
            ]
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if column in (3, 4) and float(cells[column]) > self._threshold_for(metric):
                    item.setBackground(QColor("#ffd9d9"))
                self.summary_table.setItem(row, column, item)
        self.summary_table.resizeColumnsToContents()

    def _refresh_slow_paths(self, rows):
        candidates = [
            payload for payload in rows
            if "elapsed_ms" in payload and (payload.get("path") or payload.get("query"))
        ]
        candidates.sort(key=lambda item: float(item.get("elapsed_ms", 0)), reverse=True)
        self.slow_table.setRowCount(0)
        for payload in candidates[:100]:
            row = self.slow_table.rowCount()
            self.slow_table.insertRow(row)
            cells = [
                str(payload.get("metric", "")),
                f"{float(payload.get('elapsed_ms', 0)):.1f}",
                str(payload.get("count", "")),
                str(payload.get("path") or payload.get("query") or ""),
            ]
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if self._is_slow(payload):
                    item.setBackground(QColor("#ffd9d9"))
                self.slow_table.setItem(row, column, item)
        self.slow_table.resizeColumnsToContents()

    def clear_metrics(self):
        try:
            self._metric_path().write_text("", encoding="utf-8")
        except Exception:
            pass
        self.refresh()

    def export_diagnostics(self):
        default_name = logs_dir() / f"openlm_diagnostics_{time.strftime('%Y%m%d_%H%M%S')}.zip"
        target, _ = QFileDialog.getSaveFileName(self, "导出诊断包", str(default_name), "Zip files (*.zip)")
        if not target:
            return
        try:
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                metric_path = self._metric_path()
                if metric_path.exists():
                    zf.write(metric_path, "performance_metrics.jsonl")
                index_summary = []
                for path in indexes_dir().glob("*.db"):
                    try:
                        index_summary.append({"name": path.name, "size": os.path.getsize(path)})
                    except OSError:
                        pass
                zf.writestr("index_summary.json", json.dumps(index_summary, ensure_ascii=False, indent=2))
                zf.writestr("exported_at.txt", time.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
