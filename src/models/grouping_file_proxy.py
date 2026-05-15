# -*- coding: utf-8 -*-
from __future__ import annotations

from PySide6.QtCore import QAbstractProxyModel, QModelIndex, Qt


GROUP_HEADER_ROLE = Qt.UserRole + 2201


class GroupingProxyModel(QAbstractProxyModel):
    """Lightweight passthrough proxy reserved for future group-header rows.

    当前阶段用于提供稳定 API：后续可在不改调用侧的情况下接入真正的分组锚点行实现。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._group_counts = {}
        self._grouping_enabled = True
        self._degraded = False

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid() or self.sourceModel() is None:
            return 0
        return self.sourceModel().rowCount()

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self.sourceModel() is None:
            return 0
        return self.sourceModel().columnCount(parent)

    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        if parent.isValid():
            return QModelIndex()
        return self.createIndex(row, column)

    def parent(self, child: QModelIndex) -> QModelIndex:
        _ = child
        return QModelIndex()

    def mapToSource(self, proxyIndex: QModelIndex) -> QModelIndex:
        if self.sourceModel() is None or not proxyIndex.isValid():
            return QModelIndex()
        return self.sourceModel().index(proxyIndex.row(), proxyIndex.column())

    def mapFromSource(self, sourceIndex: QModelIndex) -> QModelIndex:
        if not sourceIndex.isValid():
            return QModelIndex()
        return self.createIndex(sourceIndex.row(), sourceIndex.column())

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if self.sourceModel() is None or not index.isValid():
            return None
        if index.row() == 0:
            self._refresh_group_state()
        if role == GROUP_HEADER_ROLE:
            return False
        return self.sourceModel().data(self.mapToSource(index), role)

    def flags(self, index: QModelIndex):
        if self.sourceModel() is None or not index.isValid():
            return Qt.NoItemFlags
        return self.sourceModel().flags(self.mapToSource(index))

    def _refresh_group_state(self):
        sm = self.sourceModel()
        if sm is None:
            return
        total = sm.rowCount()
        self._degraded = total >= 50000
        if self._degraded:
            self._group_counts.clear()
