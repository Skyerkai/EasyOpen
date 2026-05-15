import base64
import binascii
import json
import math
import os
import struct
import subprocess
import time
import urllib.parse
import uuid
import zlib
from html import escape, unescape
from xml.etree import ElementTree as ET

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDrag,
    QImage,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QCheckBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QDoubleSpinBox,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from utils.icon_provider import IconProvider
from utils.icon_theme import get_icon_theme_manager
from widgets.preview_dialog import PreviewDialog


DEFAULT_RELATION_TYPES = {
    "依赖": "#667085",
    "输入": "#1d7f4e",
    "输出": "#b54708",
    "参考": "#1f6feb",
    "派生": "#8250df",
}

LINE_STYLES = {
    "实线": Qt.PenStyle.SolidLine,
    "虚线": Qt.PenStyle.DashLine,
    "点线": Qt.PenStyle.DotLine,
    "点划线": Qt.PenStyle.DashDotLine,
}

GRAPH_SCHEMA_VERSION = 3
NODE_SHAPES = [
    "矩形",
    "圆角矩形",
    "椭圆",
    "菱形",
    "文本",
    "泳道",
    "容器",
    "平行四边形",
    "圆柱",
    "文档",
    "云",
    "六边形",
    "三角形",
    "人形",
    "图片",
]
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"}
TEXT_PREVIEW_EXTENSIONS = {".txt", ".md", ".markdown", ".py", ".json", ".csv", ".log", ".xml", ".html", ".css", ".js", ".ts"}
GRID_SIZE = 20
GRAPH_FOLDER_NAME = "图谱"
DEFAULT_GRAPH_STEM = "项目图谱"
_INVALID_GRAPH_STEM_CHARS = set('\\/:*?"<>|')
DRAWIO_SHAPE_STYLE_MAP = {
    "矩形": "rounded=0",
    "圆角矩形": "rounded=1",
    "椭圆": "ellipse",
    "菱形": "rhombus",
    "文本": "text;html=1;strokeColor=none;fillColor=none",
    "泳道": "swimlane",
    "容器": "rounded=1;dashed=1;container=1;collapsible=0",
    "平行四边形": "shape=parallelogram",
    "圆柱": "shape=cylinder3d;boundedLbl=1;backgroundOutline=1;size=15",
    "文档": "shape=document;whiteSpace=wrap;boundedLbl=1",
    "云": "ellipse;shape=cloud",
    "六边形": "shape=hexagon;perimeter=hexagonPerimeter2",
    "三角形": "triangle",
    "人形": "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top",
    "图片": "shape=image;verticalLabelPosition=bottom;verticalAlign=top;imageAspect=1",
}
DRAWIO_LIBRARY_PREFIXES_AS_IMAGE = (
    "mxgraph.aws",
    "mxgraph.azure",
    "mxgraph.gcp",
    "mxgraph.networks",
    "mxgraph.cisco",
    "mxgraph.office",
    "mxgraph.kubernetes",
    "mxgraph.rack",
)


class GraphNodeItem(QGraphicsItem):
    def __init__(
        self,
        window,
        node_id: str,
        path: str = "",
        title: str = "节点",
        color: str = "#e8f1ff",
        shape_type: str = "圆角矩形",
        bundle_mark: bool = False,
        width: float = 210,
        height: float = 76,
        group_id: str = "",
        layer: int = 0,
        rotation: float = 0.0,
        stroke_color: str = "#3b6ea8",
        stroke_width: float = 1.0,
        fill_enabled: bool = True,
        stroke_enabled: bool = True,
        text_color: str = "#111827",
        font_size: int = 12,
        font_bold: bool = False,
        font_italic: bool = False,
        text_align: str = "居中",
        opacity_percent: int = 100,
        shadow: bool = False,
        locked: bool = False,
        content_preview: bool = False,
    ):
        super().__init__()
        self.window = window
        self.node_id = node_id
        self.path = path
        self.title = title or "节点"
        self.color = color or "#e8f1ff"
        self.stroke_color = stroke_color or "#3b6ea8"
        self.stroke_width = float(stroke_width or 1.0)
        self.fill_enabled = bool(fill_enabled)
        self.stroke_enabled = bool(stroke_enabled)
        self.text_color = text_color or "#111827"
        self.font_size = int(font_size or 12)
        self.font_bold = bool(font_bold)
        self.font_italic = bool(font_italic)
        self.text_align = text_align or "居中"
        self.style_opacity = max(10, min(100, int(opacity_percent or 100)))
        self.shadow = bool(shadow)
        self.locked = bool(locked)
        self.content_preview = bool(content_preview)
        self.shape_type = shape_type if shape_type in NODE_SHAPES else "圆角矩形"
        self.bundle_mark = bundle_mark
        self.group_id = group_id
        self.layer = int(layer)
        self.rotation_angle = float(rotation or 0.0)
        self.edges = []
        self._rect = QRectF(0, 0, max(80, width), max(44, height))
        self._resizing = False
        self._resize_handle = ""
        self._rotating = False
        self._resize_origin = QPointF()
        self._resize_rect = QRectF()
        self._resize_pos = QPointF()
        self._rotate_start_angle = 0.0
        self._rotate_origin_angle = 0.0
        self._undo_captured = False

        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, not self.locked)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setAcceptHoverEvents(True)
        self.setToolTip(path or self.title)
        self.setTransformOriginPoint(self._rect.center())
        self.setRotation(self.rotation_angle)
        self.setZValue(self.layer)

    def boundingRect(self):
        return self._rect.adjusted(-12, -42, 12, 12)

    def scene_center(self):
        return self.sceneBoundingRect().center()

    def set_title(self, title: str):
        self.title = title or "节点"
        self.setToolTip(self.path or self.title)
        self.update()

    def set_color(self, color: str):
        self.color = color or "#e8f1ff"
        self.update()

    def set_stroke(self, color: str = None, width: float = None):
        if color:
            self.stroke_color = color
        if width is not None:
            self.stroke_width = max(0.5, float(width))
        self.update()

    def set_text_style(
        self,
        color: str = None,
        font_size: int = None,
        bold: bool = None,
        italic: bool = None,
        align: str = None,
    ):
        if color:
            self.text_color = color
        if font_size is not None:
            self.font_size = max(8, int(font_size))
        if bold is not None:
            self.font_bold = bool(bold)
        if italic is not None:
            self.font_italic = bool(italic)
        if align:
            self.text_align = align
        self.update()

    def set_locked(self, locked: bool):
        self.locked = bool(locked)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, not self.locked)
        self.update()

    def set_shape_type(self, shape_type: str):
        self.shape_type = shape_type if shape_type in NODE_SHAPES else "圆角矩形"
        self.update()

    def bind_path(self, path: str):
        self.path = os.path.abspath(path)
        self.title = self.window._display_name(self.path)
        self.bundle_mark = self.window._has_bundle(self.path)
        if os.path.splitext(self.path)[1].lower() in IMAGE_EXTENSIONS:
            self.shape_type = "图片"
            self.content_preview = True
            if self._rect.height() < 150:
                self.set_size(max(self._rect.width(), 230), 180)
        self.setToolTip(self.path)
        self.update()

    def set_size(self, width: float, height: float):
        self.prepareGeometryChange()
        self._rect = QRectF(0, 0, max(80, width), max(44, height))
        self.setTransformOriginPoint(self._rect.center())
        self.update_edges()
        self.update()

    def set_rotation_angle(self, angle: float):
        self.rotation_angle = angle % 360
        self.setTransformOriginPoint(self._rect.center())
        self.setRotation(self.rotation_angle)
        self.update_edges()
        self.update()

    def update_edges(self):
        for edge in list(self.edges):
            edge.update_position()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.window.snap_enabled:
            value = self.window.snap_point(value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.shape_type == "容器":
            self.window.move_container_children(self, value - self.pos())
            return value
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.update_edges()
        return super().itemChange(change, value)

    def _anchor_points(self):
        r = self._rect
        return [
            QPointF(r.center().x(), r.top()),
            QPointF(r.right(), r.center().y()),
            QPointF(r.center().x(), r.bottom()),
            QPointF(r.left(), r.center().y()),
        ]

    def _resize_handles(self):
        r = self._rect
        size = 10
        half = size / 2
        points = {
            "nw": QPointF(r.left(), r.top()),
            "n": QPointF(r.center().x(), r.top()),
            "ne": QPointF(r.right(), r.top()),
            "e": QPointF(r.right(), r.center().y()),
            "se": QPointF(r.right(), r.bottom()),
            "s": QPointF(r.center().x(), r.bottom()),
            "sw": QPointF(r.left(), r.bottom()),
            "w": QPointF(r.left(), r.center().y()),
        }
        return {name: QRectF(p.x() - half, p.y() - half, size, size) for name, p in points.items()}

    def _rotate_handle_rect(self):
        center = self._rect.center()
        return QRectF(center.x() - 6, self._rect.top() - 34, 12, 12)

    def _is_on_resize_handle(self, pos: QPointF):
        return bool(self._handle_at(pos))

    def _handle_at(self, pos: QPointF):
        if not self.isSelected():
            return ""
        for name, rect in self._resize_handles().items():
            if rect.contains(pos):
                return name
        return ""

    def _is_on_rotate_handle(self, pos: QPointF):
        return self.isSelected() and self._rotate_handle_rect().contains(pos)

    def hoverMoveEvent(self, event):
        handle = self._handle_at(event.pos())
        if self._is_on_rotate_handle(event.pos()):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif handle in ("nw", "se"):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif handle in ("ne", "sw"):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif handle in ("n", "s"):
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif handle in ("e", "w"):
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.capture_undo_once()
            self._undo_captured = True
            if self._is_on_rotate_handle(event.pos()):
                self._rotating = True
                center = self.mapToScene(self._rect.center())
                vector = event.scenePos() - center
                self._rotate_start_angle = math.degrees(math.atan2(vector.y(), vector.x()))
                self._rotate_origin_angle = self.rotation_angle
                event.accept()
                return
            handle = self._handle_at(event.pos())
            if handle:
                self._resizing = True
                self._resize_handle = handle
                self._resize_origin = event.pos()
                self._resize_rect = QRectF(self._rect)
                self._resize_pos = QPointF(self.pos())
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._rotating:
            center = self.mapToScene(self._rect.center())
            vector = event.scenePos() - center
            current = math.degrees(math.atan2(vector.y(), vector.x()))
            angle = self._rotate_origin_angle + current - self._rotate_start_angle
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                angle = round(angle / 15) * 15
            self.set_rotation_angle(angle)
            event.accept()
            return
        if self._resizing:
            delta = event.pos() - self._resize_origin
            handle = self._resize_handle
            new_width = self._resize_rect.width()
            new_height = self._resize_rect.height()
            move_local = QPointF(0, 0)
            if "e" in handle:
                new_width += delta.x()
            if "s" in handle:
                new_height += delta.y()
            if "w" in handle:
                new_width -= delta.x()
                move_local.setX(delta.x())
            if "n" in handle:
                new_height -= delta.y()
                move_local.setY(delta.y())
            new_width = max(80, new_width)
            new_height = max(44, new_height)
            scene_delta = self.mapToScene(move_local) - self.mapToScene(QPointF(0, 0))
            if move_local.x() or move_local.y():
                self.setPos(self._resize_pos + scene_delta)
            self.set_size(new_width, new_height)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._rotating:
            self._rotating = False
            self.window._undo_capture_armed = False
            event.accept()
            return
        if self._resizing:
            self._resizing = False
            self._resize_handle = ""
            self.window._undo_capture_armed = False
            self.window.update_container_membership(self)
            event.accept()
            return
        self.window._undo_capture_armed = False
        self.window.update_container_membership(self)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.edit_node_text(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _draw_shape(self, painter: QPainter, rect: QRectF):
        if self.shape_type == "矩形":
            painter.drawRect(rect)
        elif self.shape_type == "椭圆":
            painter.drawEllipse(rect)
        elif self.shape_type == "菱形":
            painter.drawPolygon(QPolygonF([
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.right(), rect.center().y()),
                QPointF(rect.center().x(), rect.bottom()),
                QPointF(rect.left(), rect.center().y()),
            ]))
        elif self.shape_type == "平行四边形":
            offset = rect.width() * 0.18
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left() + offset, rect.top()),
                QPointF(rect.right(), rect.top()),
                QPointF(rect.right() - offset, rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
        elif self.shape_type == "圆柱":
            top = QRectF(rect.left(), rect.top(), rect.width(), min(24, rect.height() * 0.28))
            painter.drawRoundedRect(rect, 8, 8)
            painter.drawEllipse(top)
            painter.drawArc(rect.left(), rect.bottom() - top.height(), rect.width(), top.height(), 0, -180 * 16)
        elif self.shape_type == "文档":
            fold = min(22, rect.width() * 0.2)
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left(), rect.top()),
                QPointF(rect.right() - fold, rect.top()),
                QPointF(rect.right(), rect.top() + fold),
                QPointF(rect.right(), rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
            painter.drawLine(QPointF(rect.right() - fold, rect.top()), QPointF(rect.right() - fold, rect.top() + fold))
            painter.drawLine(QPointF(rect.right() - fold, rect.top() + fold), QPointF(rect.right(), rect.top() + fold))
        elif self.shape_type == "云":
            path = QPainterPath()
            path.moveTo(rect.left() + rect.width() * 0.23, rect.bottom() - rect.height() * 0.28)
            path.cubicTo(rect.left() - rect.width() * 0.02, rect.bottom() - rect.height() * 0.32, rect.left() + rect.width() * 0.05, rect.top() + rect.height() * 0.28, rect.left() + rect.width() * 0.32, rect.top() + rect.height() * 0.35)
            path.cubicTo(rect.left() + rect.width() * 0.38, rect.top() - rect.height() * 0.04, rect.left() + rect.width() * 0.72, rect.top(), rect.left() + rect.width() * 0.72, rect.top() + rect.height() * 0.35)
            path.cubicTo(rect.right() + rect.width() * 0.06, rect.top() + rect.height() * 0.35, rect.right(), rect.bottom() - rect.height() * 0.24, rect.right() - rect.width() * 0.23, rect.bottom() - rect.height() * 0.24)
            path.closeSubpath()
            painter.drawPath(path)
        elif self.shape_type == "六边形":
            w = rect.width()
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left() + w * 0.22, rect.top()),
                QPointF(rect.right() - w * 0.22, rect.top()),
                QPointF(rect.right(), rect.center().y()),
                QPointF(rect.right() - w * 0.22, rect.bottom()),
                QPointF(rect.left() + w * 0.22, rect.bottom()),
                QPointF(rect.left(), rect.center().y()),
            ]))
        elif self.shape_type == "三角形":
            painter.drawPolygon(QPolygonF([
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.right(), rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
        elif self.shape_type == "人形":
            head = QRectF(rect.center().x() - 13, rect.top() + 3, 26, 26)
            painter.drawEllipse(head)
            painter.drawLine(QPointF(rect.center().x(), head.bottom()), QPointF(rect.center().x(), rect.bottom() - 12))
            painter.drawLine(QPointF(rect.left() + 12, rect.top() + rect.height() * 0.55), QPointF(rect.right() - 12, rect.top() + rect.height() * 0.55))
            painter.drawLine(QPointF(rect.center().x(), rect.bottom() - 12), QPointF(rect.left() + 14, rect.bottom()))
            painter.drawLine(QPointF(rect.center().x(), rect.bottom() - 12), QPointF(rect.right() - 14, rect.bottom()))
        elif self.shape_type == "图片":
            painter.drawRoundedRect(rect, 4, 4)
            painter.drawLine(rect.bottomLeft(), QPointF(rect.left() + rect.width() * 0.38, rect.top() + rect.height() * 0.55))
            painter.drawLine(QPointF(rect.left() + rect.width() * 0.38, rect.top() + rect.height() * 0.55), QPointF(rect.left() + rect.width() * 0.62, rect.bottom()))
            painter.drawEllipse(QRectF(rect.right() - 26, rect.top() + 8, 12, 12))
        elif self.shape_type == "文本":
            painter.drawRoundedRect(rect, 4, 4)
        elif self.shape_type == "泳道":
            painter.drawRoundedRect(rect, 8, 8)
            painter.drawLine(rect.left(), rect.top() + 30, rect.right(), rect.top() + 30)
        elif self.shape_type == "容器":
            painter.drawRoundedRect(rect, 12, 12)
            old_pen = painter.pen()
            painter.setPen(QPen(QColor("#94a3b8"), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(8, 8, -8, -8), 8, 8)
            painter.setPen(old_pen)
        else:
            painter.drawRoundedRect(rect, 8, 8)

    def paint(self, painter: QPainter, option, widget=None):
        if not getattr(self.window, "large_graph_mode", False):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self._rect
        selected = self.isSelected()
        fill = QColor(self.color)
        fill.setAlphaF(self.style_opacity / 100)
        stroke = QColor("#2563eb" if selected else self.stroke_color)
        stroke.setAlphaF(self.style_opacity / 100)

        if self.shadow and self.shape_type != "文本":
            painter.setBrush(QBrush(QColor(0, 0, 0, 32)))
            painter.setPen(Qt.PenStyle.NoPen)
            self._draw_shape(painter, rect.translated(4, 4))

        painter.setBrush(Qt.BrushStyle.NoBrush if self.shape_type == "文本" or not self.fill_enabled else QBrush(fill))
        if self.stroke_enabled or selected:
            painter.setPen(QPen(stroke, max(1.0, self.stroke_width + (0.5 if selected else 0))))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        if self.shape_type == "文本" and self.stroke_enabled:
            painter.setPen(QPen(QColor(self.stroke_color), max(1.0, self.stroke_width), Qt.PenStyle.DotLine))
        self._draw_shape(painter, rect)

        if self.group_id:
            painter.setPen(QPen(QColor("#7c3aed"), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 8, 8)

        content_rect = rect.adjusted(10, 8, -10, -8)
        icon_size = 22 if self.path else 0
        if self.path:
            icon = IconProvider().get_folder_icon() if os.path.isdir(self.path) else IconProvider().get_file_icon(self.path)
            icon_x = content_rect.center().x() - icon_size / 2
            icon_y = content_rect.top() + 2
            icon.paint(painter, int(icon_x), int(icon_y), icon_size, icon_size)
            content_rect.setTop(content_rect.top() + icon_size + 5)

        font = painter.font()
        font.setPointSize(self.font_size)
        font.setBold(self.font_bold)
        font.setItalic(self.font_italic)
        painter.setFont(font)
        align_map = {
            "左对齐": Qt.AlignmentFlag.AlignLeft,
            "居中": Qt.AlignmentFlag.AlignHCenter,
            "右对齐": Qt.AlignmentFlag.AlignRight,
        }
        painter.setPen(QColor(self.text_color))
        painter.drawText(
            content_rect,
            align_map.get(self.text_align, Qt.AlignmentFlag.AlignHCenter)
            | Qt.AlignmentFlag.AlignVCenter
            | Qt.TextFlag.TextWordWrap,
            self.title,
        )

        if self.content_preview and self.path:
            preview_rect = rect.adjusted(10, max(36, rect.height() * 0.36), -10, -10)
            painter.save()
            painter.setClipRect(preview_rect)
            if os.path.splitext(self.path)[1].lower() in IMAGE_EXTENSIONS:
                pixmap = self.window.inline_image_preview(self.path)
                if not pixmap.isNull():
                    scaled = pixmap.scaled(
                        int(preview_rect.width()),
                        int(preview_rect.height()),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    x = preview_rect.left() + (preview_rect.width() - scaled.width()) / 2
                    y = preview_rect.top() + (preview_rect.height() - scaled.height()) / 2
                    painter.drawPixmap(int(x), int(y), scaled)
            else:
                text = self.window.inline_text_preview(self.path)
                if text:
                    small_font = painter.font()
                    small_font.setPointSize(max(8, min(10, self.font_size - 1)))
                    painter.setFont(small_font)
                    painter.setPen(QColor("#475569"))
                    painter.drawText(preview_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, text)
            painter.restore()

        if self.bundle_mark:
            badge = QRectF(rect.right() - 34, rect.bottom() - 24, 26, 18)
            painter.setBrush(QBrush(QColor("#fef3c7")))
            painter.setPen(QPen(QColor("#d97706"), 1))
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(QColor("#92400e"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, "包")

        if selected:
            painter.setBrush(QBrush(QColor("#ffffff")))
            painter.setPen(QPen(QColor("#2563eb"), 1))
            for point in self._anchor_points():
                painter.drawEllipse(point, 3.5, 3.5)
            painter.drawLine(
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.center().x(), rect.top() - 22),
            )
            painter.drawEllipse(self._rotate_handle_rect())
            for handle_rect in self._resize_handles().values():
                painter.drawRect(handle_rect)


class GraphEdgeItem(QGraphicsLineItem):
    def __init__(
        self,
        source: GraphNodeItem,
        target: GraphNodeItem,
        relation: str,
        color: str,
        line_style: str = "实线",
        caption: str = "",
        stroke_width: float = 2.0,
        manual_points=None,
    ):
        super().__init__()
        self.source = source
        self.target = target
        self.relation = relation or "参考"
        self.color = color or "#667085"
        self.line_style = line_style if line_style in LINE_STYLES else "实线"
        self.caption = caption or ""
        self.stroke_width = max(0.5, float(stroke_width or 2.0))
        self.manual_points = [QPointF(float(p[0]), float(p[1])) for p in (manual_points or []) if len(p) >= 2]
        self._points = []
        self._drag_point_index = -1
        self._drag_endpoint = ""
        self._drag_endpoint_pos = QPointF()
        self.label = QGraphicsSimpleLabel(self.relation, self.color)
        self.caption_label = QGraphicsSimpleLabel(self.caption, "#111827")
        self.caption_label.setVisible(bool(self.caption))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setAcceptHoverEvents(True)
        self.setZValue(-2)
        source.edges.append(self)
        target.edges.append(self)
        self._apply_pen()
        self.update_position()

    def boundingRect(self):
        return self._path().boundingRect().adjusted(-18, -18, 18, 18)

    def shape(self):
        stroker = QPainterPathStroker()
        stroker.setWidth(14)
        return stroker.createStroke(self._path())

    def _apply_pen(self):
        self.setPen(QPen(QColor(self.color), self.stroke_width, LINE_STYLES.get(self.line_style, Qt.PenStyle.SolidLine)))

    def attach_label(self, scene: QGraphicsScene):
        scene.addItem(self.label)
        scene.addItem(self.caption_label)
        self.update_position()

    def update_relation(self, relation: str, color: str, line_style: str = None):
        self.relation = relation or "参考"
        self.color = color or "#667085"
        if line_style:
            self.line_style = line_style if line_style in LINE_STYLES else "实线"
        self.label.set_text(self.relation)
        self.label.set_color(self.color)
        self._apply_pen()
        self.update_position()

    def set_caption(self, caption: str):
        self.caption = caption or ""
        self.caption_label.set_text(self.caption)
        self.caption_label.setVisible(bool(self.caption))
        self.update_position()

    def set_stroke_width(self, width: float):
        self.stroke_width = max(0.5, float(width or 2.0))
        self._apply_pen()
        self.update()

    def _path(self):
        path = QPainterPath()
        points = self._points or [self.line().p1(), self.line().p2()]
        if not points:
            return path
        path.moveTo(points[0])
        for point in points[1:]:
            path.lineTo(point)
        return path

    def _control_handle_rects(self):
        if len(self._points) <= 2:
            return []
        return [QRectF(point.x() - 5, point.y() - 5, 10, 10) for point in self._points[1:-1]]

    def _endpoint_handle_rects(self):
        if len(self._points) < 2:
            return {}
        return {
            "source": QRectF(self._points[0].x() - 6, self._points[0].y() - 6, 12, 12),
            "target": QRectF(self._points[-1].x() - 6, self._points[-1].y() - 6, 12, 12),
        }

    def _anchor_for(self, node: GraphNodeItem, toward: QPointF):
        points = [node.mapToScene(point) for point in node._anchor_points()]
        if not points:
            return node.scene_center()
        return min(points, key=lambda point: (point.x() - toward.x()) ** 2 + (point.y() - toward.y()) ** 2)

    def _orthogonal_points(self, start: QPointF, end: QPointF):
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        if abs(dx) < 8 or abs(dy) < 8:
            return [start, end]
        if abs(dx) >= abs(dy):
            mid_x = start.x() + dx / 2
            return [start, QPointF(mid_x, start.y()), QPointF(mid_x, end.y()), end]
        mid_y = start.y() + dy / 2
        return [start, QPointF(start.x(), mid_y), QPointF(end.x(), mid_y), end]

    def _middle_point(self):
        points = self._points or [self.line().p1(), self.line().p2()]
        if len(points) < 2:
            return QPointF(0, 0)
        lengths = []
        total = 0.0
        for a, b in zip(points, points[1:]):
            length = math.hypot(b.x() - a.x(), b.y() - a.y())
            lengths.append(length)
            total += length
        target = total / 2
        passed = 0.0
        for (a, b), length in zip(zip(points, points[1:]), lengths):
            if passed + length >= target and length:
                ratio = (target - passed) / length
                return QPointF(a.x() + (b.x() - a.x()) * ratio, a.y() + (b.y() - a.y()) * ratio)
            passed += length
        return points[-1]

    def update_position(self):
        s = self._anchor_for(self.source, self.target.scene_center())
        t = self._anchor_for(self.target, self.source.scene_center())
        self.prepareGeometryChange()
        self.setLine(s.x(), s.y(), t.x(), t.y())
        self._points = [s] + list(self.manual_points) + [t] if self.manual_points else self._orthogonal_points(s, t)
        mid = self._middle_point()
        self.label.setPos(mid.x() + 8, mid.y() - 28)
        self.caption_label.setPos(mid.x() + 8, mid.y() + 4)

    def paint(self, painter: QPainter, option, widget=None):
        if not getattr(self.source.window, "large_graph_mode", False):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self.pen())
        painter.drawPath(self._path())
        self._paint_arrow(painter)
        if self.isSelected():
            painter.setPen(QPen(QColor("#2563eb"), 1, Qt.PenStyle.DashLine))
            painter.drawPath(self._path())
            painter.setBrush(QBrush(QColor("#ffffff")))
            painter.setPen(QPen(QColor("#2563eb"), 1))
            for rect in self._endpoint_handle_rects().values():
                painter.drawEllipse(rect)
            for rect in self._control_handle_rects():
                painter.drawRect(rect)

    def _paint_arrow(self, painter: QPainter):
        points = self._points or [self.line().p1(), self.line().p2()]
        if len(points) < 2:
            return
        previous = points[-2]
        target = points[-1]
        dx = target.x() - previous.x()
        dy = target.y() - previous.y()
        if abs(dx) + abs(dy) < 1:
            return
        angle = math.atan2(-dy, dx)
        arrow_size = 12
        p1 = target + QPointF(-arrow_size * math.cos(angle - math.pi / 6), arrow_size * math.sin(angle - math.pi / 6))
        p2 = target + QPointF(-arrow_size * math.cos(angle + math.pi / 6), arrow_size * math.sin(angle + math.pi / 6))
        painter.setBrush(QBrush(QColor(self.color)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([target, p1, p2]))

    def hoverMoveEvent(self, event):
        if any(rect.contains(event.pos()) for rect in self._endpoint_handle_rects().values()):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif any(rect.contains(event.pos()) for rect in self._control_handle_rects()):
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSelected():
            for endpoint, rect in self._endpoint_handle_rects().items():
                if rect.contains(event.pos()):
                    self.source.window.capture_undo_once()
                    self._drag_endpoint = endpoint
                    self._drag_endpoint_pos = event.pos()
                    event.accept()
                    return
            for index, rect in enumerate(self._control_handle_rects(), start=1):
                if rect.contains(event.pos()):
                    self.source.window.capture_undo_once()
                    if not self.manual_points:
                        self.manual_points = list(self._points[1:-1])
                    self._drag_point_index = index - 1
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_endpoint:
            points = list(self._points or [self.line().p1(), self.line().p2()])
            if points:
                if self._drag_endpoint == "source":
                    points[0] = event.pos()
                else:
                    points[-1] = event.pos()
                self._points = points
                self.update()
            event.accept()
            return
        if self._drag_point_index >= 0:
            point = event.pos()
            if self.source.window.snap_enabled:
                point = self.source.window.snap_point(point)
            if 0 <= self._drag_point_index < len(self.manual_points):
                self.manual_points[self._drag_point_index] = point
                self.update_position()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_endpoint:
            self._rebind_endpoint(event.scenePos())
            self._drag_endpoint = ""
            self.source.window._undo_capture_armed = False
            event.accept()
            return
        if self._drag_point_index >= 0:
            self._drag_point_index = -1
            self.source.window._undo_capture_armed = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _rebind_endpoint(self, scene_pos: QPointF):
        window = self.source.window
        scene = self.scene()
        if scene is None:
            self.update_position()
            return
        candidates = [item for item in scene.items(scene_pos) if isinstance(item, GraphNodeItem)]
        if not candidates:
            self.update_position()
            return
        node = candidates[0]
        if self._drag_endpoint == "source" and node is not self.target:
            if self in self.source.edges:
                self.source.edges.remove(self)
            self.source = node
            if self not in node.edges:
                node.edges.append(self)
        elif self._drag_endpoint == "target" and node is not self.source:
            if self in self.target.edges:
                self.target.edges.remove(self)
            self.target = node
            if self not in node.edges:
                node.edges.append(self)
        self.manual_points = list(self._points[1:-1]) if len(self._points) > 2 else []
        self.update_position()
        window.hint.setText("连线端点已重新绑定。")


class QGraphicsSimpleLabel(QGraphicsItem):
    def __init__(self, text: str, color: str):
        super().__init__()
        self.text = text
        self.color = color
        self.setZValue(-1)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)

    def boundingRect(self):
        return QRectF(0, 0, max(56, len(self.text) * 14), 22)

    def set_text(self, text: str):
        self.prepareGeometryChange()
        self.text = text or ""
        self.update()

    def set_color(self, color: str):
        self.color = color or "#111827"
        self.update()

    def paint(self, painter: QPainter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(QColor("#ffffff")))
        painter.setPen(QPen(QColor("#d1d5db"), 1))
        painter.drawRoundedRect(self.boundingRect(), 4, 4)
        painter.setPen(QColor(self.color))
        painter.drawText(self.boundingRect(), Qt.AlignmentFlag.AlignCenter, self.text)


class ShapeTile(QPushButton):
    MIME_PREFIX = "graph-shape:"

    def __init__(self, shape: str, parent=None):
        super().__init__(parent)
        self.shape = shape
        self._press_pos = QPoint()
        self.setToolTip(shape)
        self.setFixedSize(44, 34)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.pos() - self._press_pos).manhattanLength() < 6:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setText(f"{self.MIME_PREFIX}{self.shape}")
        drag.setMimeData(mime)
        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(10, 8, self.width() - 20, self.height() - 16)
        painter.setBrush(QBrush(QColor("#ffffff")))
        painter.setPen(QPen(QColor("#374151"), 1.2))
        if self.shape == "矩形":
            painter.drawRect(rect)
        elif self.shape == "圆角矩形":
            painter.drawRoundedRect(rect, 4, 4)
        elif self.shape == "椭圆":
            painter.drawEllipse(rect)
        elif self.shape == "菱形":
            painter.drawPolygon(QPolygonF([
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.right(), rect.center().y()),
                QPointF(rect.center().x(), rect.bottom()),
                QPointF(rect.left(), rect.center().y()),
            ]))
        elif self.shape == "平行四边形":
            offset = rect.width() * 0.2
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left() + offset, rect.top()),
                QPointF(rect.right(), rect.top()),
                QPointF(rect.right() - offset, rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
        elif self.shape == "圆柱":
            painter.drawRoundedRect(rect, 4, 4)
            painter.drawEllipse(QRectF(rect.left(), rect.top(), rect.width(), 10))
        elif self.shape == "文档":
            fold = 8
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left(), rect.top()),
                QPointF(rect.right() - fold, rect.top()),
                QPointF(rect.right(), rect.top() + fold),
                QPointF(rect.right(), rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
        elif self.shape == "云":
            path = QPainterPath()
            path.addEllipse(QRectF(rect.left(), rect.center().y() - 5, rect.width() * 0.45, 12))
            path.addEllipse(QRectF(rect.left() + rect.width() * 0.25, rect.top(), rect.width() * 0.45, rect.height()))
            path.addEllipse(QRectF(rect.left() + rect.width() * 0.55, rect.center().y() - 7, rect.width() * 0.4, 14))
            painter.drawPath(path)
        elif self.shape == "六边形":
            w = rect.width()
            painter.drawPolygon(QPolygonF([
                QPointF(rect.left() + w * 0.22, rect.top()),
                QPointF(rect.right() - w * 0.22, rect.top()),
                QPointF(rect.right(), rect.center().y()),
                QPointF(rect.right() - w * 0.22, rect.bottom()),
                QPointF(rect.left() + w * 0.22, rect.bottom()),
                QPointF(rect.left(), rect.center().y()),
            ]))
        elif self.shape == "三角形":
            painter.drawPolygon(QPolygonF([
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.right(), rect.bottom()),
                QPointF(rect.left(), rect.bottom()),
            ]))
        elif self.shape == "人形":
            painter.drawEllipse(QRectF(rect.center().x() - 5, rect.top(), 10, 10))
            painter.drawLine(rect.center(), QPointF(rect.center().x(), rect.bottom()))
            painter.drawLine(QPointF(rect.left() + 4, rect.center().y()), QPointF(rect.right() - 4, rect.center().y()))
        elif self.shape == "图片":
            painter.drawRoundedRect(rect, 3, 3)
            painter.drawLine(rect.bottomLeft(), rect.center())
            painter.drawLine(rect.center(), QPointF(rect.right(), rect.bottom()))
        elif self.shape == "文本":
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "T")
        elif self.shape == "泳道":
            painter.drawRoundedRect(rect, 3, 3)
            painter.drawLine(rect.left(), rect.top() + 8, rect.right(), rect.top() + 8)
        elif self.shape == "容器":
            painter.drawRoundedRect(rect, 5, 5)
            painter.setPen(QPen(QColor("#6b7280"), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(4, 4, -4, -4), 3, 3)
        else:
            painter.drawRoundedRect(rect, 4, 4)


class MiniMapWidget(QWidget):
    def __init__(self, view: QGraphicsView):
        super().__init__(view.viewport())
        self.view = view
        self._moving = False
        self._resizing = False
        self._manual_geometry = False
        self._drag_offset = QPoint()
        self.setGeometry(16, 16, 220, 150)
        self.setMinimumSize(140, 95)
        self.setMaximumSize(420, 300)
        self.setMouseTracking(True)
        self.setStyleSheet("background: rgba(255, 255, 255, 230); border: 1px solid #cbd5e1;")
        self.raise_()

    def place_default(self):
        parent_rect = self.parentWidget().rect()
        margin = 18
        self.move(parent_rect.right() - self.width() - margin, parent_rect.bottom() - self.height() - margin)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(255, 255, 255, 235))
        painter.setPen(QPen(QColor("#94a3b8"), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.fillRect(QRectF(0, 0, self.width(), 20), QColor("#f1f5f9"))
        painter.setPen(QColor("#475569"))
        painter.drawText(QRectF(8, 2, self.width() - 16, 18), Qt.AlignmentFlag.AlignVCenter, "导航")

        scene = self.view.scene()
        if scene is None:
            return
        source = scene.itemsBoundingRect().adjusted(-80, -80, 80, 80)
        if source.isNull():
            return
        target = QRectF(8, 26, self.width() - 16, self.height() - 34)
        scene.render(painter, target, source)

        visible_poly = self.view.mapToScene(self.view.viewport().rect())
        visible = visible_poly.boundingRect()
        scale_x = target.width() / source.width()
        scale_y = target.height() / source.height()
        mini = QRectF(
            target.left() + (visible.left() - source.left()) * scale_x,
            target.top() + (visible.top() - source.top()) * scale_y,
            visible.width() * scale_x,
            visible.height() * scale_y,
        )
        painter.setPen(QPen(QColor("#2563eb"), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(mini)
        painter.setBrush(QBrush(QColor("#94a3b8")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(QRectF(self.width() - 14, self.height() - 14, 10, 10))

    def _scene_pos_from_event(self, pos: QPoint):
        scene = self.view.scene()
        if scene is None:
            return QPointF()
        source = scene.itemsBoundingRect().adjusted(-80, -80, 80, 80)
        target = QRectF(8, 26, self.width() - 16, self.height() - 34)
        if source.isNull() or not target.contains(pos):
            return QPointF()
        x = source.left() + (pos.x() - target.left()) / target.width() * source.width()
        y = source.top() + (pos.y() - target.top()) / target.height() * source.height()
        return QPointF(x, y)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if event.pos().x() > self.width() - 18 and event.pos().y() > self.height() - 18:
            self._resizing = True
            self._manual_geometry = True
        elif event.pos().y() <= 22:
            self._moving = True
            self._manual_geometry = True
            self._drag_offset = event.pos()
        else:
            scene_pos = self._scene_pos_from_event(event.pos())
            if not scene_pos.isNull():
                self.view.centerOn(scene_pos)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._moving:
            self.move(self.mapToParent(event.pos() - self._drag_offset))
            event.accept()
            return
        if self._resizing:
            self.resize(max(self.minimumWidth(), event.pos().x()), max(self.minimumHeight(), event.pos().y()))
            self.update()
            event.accept()
            return
        if event.buttons() & Qt.MouseButton.LeftButton:
            scene_pos = self._scene_pos_from_event(event.pos())
            if not scene_pos.isNull():
                self.view.centerOn(scene_pos)
                self.update()
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._moving = False
        self._resizing = False
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        self._manual_geometry = True
        delta = 20 if event.angleDelta().y() > 0 else -20
        self.resize(max(self.minimumWidth(), self.width() + delta), max(self.minimumHeight(), self.height() + int(delta * 0.65)))
        self.update()
        event.accept()


class RibbonGroupFrame(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self._press_pos = QPoint()
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        delta = event.pos().x() - self._press_pos.x()
        if abs(delta) < 48:
            super().mouseMoveEvent(event)
            return
        layout = getattr(self, "_ribbon_layout", None) or (self.parentWidget().layout() if self.parentWidget() is not None else None)
        if layout is None:
            return
        current = layout.indexOf(self)
        target = current + (1 if delta > 0 else -1)
        if current < 0 or target < 0 or target >= layout.count() - 1:
            return
        item = layout.takeAt(current)
        layout.insertWidget(target, item.widget())
        self._press_pos = event.pos()
        event.accept()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class SearchableActionDialog(QDialog):
    def __init__(self, title: str, actions, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(360, 420)
        self.actions = list(actions)
        self.selected_action = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索命令或节点类型...")
        layout.addWidget(self.search_edit)
        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget, 1)

        self.search_edit.textChanged.connect(self._refresh)
        self.search_edit.returnPressed.connect(self._accept_current)
        self.list_widget.itemDoubleClicked.connect(lambda item: self._accept_current())
        self._refresh("")
        self.search_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _refresh(self, text: str):
        text = (text or "").strip().lower()
        self.list_widget.clear()
        for label, callback, keywords in self.actions:
            haystack = " ".join([label, keywords or ""]).lower()
            if not text or text in haystack:
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, callback)
                self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)

    def _accept_current(self):
        item = self.list_widget.currentItem()
        if item is None:
            return
        self.selected_action = item.data(Qt.ItemDataRole.UserRole)
        self.accept()


class GraphView(QGraphicsView):
    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self._connect_source = None
        self._connect_source_anchor = QPointF()
        self._connect_preview = None
        self._hover_node = None
        self._panning = False
        self._alt_down = False
        self._last_pan_pos = QPoint()
        self._zoom = 1.0
        self.setAcceptDrops(True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate)
        self.setOptimizationFlag(QGraphicsView.OptimizationFlag.DontSavePainterState, True)
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setBackgroundBrush(QBrush(QColor("#f8fafc")))
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def drawBackground(self, painter: QPainter, rect: QRectF):
        painter.fillRect(rect, QColor("#f8fafc"))
        if not self.window.grid_visible:
            return
        left = int(math.floor(rect.left() / GRID_SIZE) * GRID_SIZE)
        top = int(math.floor(rect.top() / GRID_SIZE) * GRID_SIZE)
        painter.setPen(QPen(QColor("#e5e7eb"), 0))
        x = left
        while x < rect.right():
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x += GRID_SIZE
        y = top
        while y < rect.bottom():
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y += GRID_SIZE

    def drawForeground(self, painter: QPainter, rect: QRectF):
        guides = self.window.alignment_guides()
        if guides:
            painter.setPen(QPen(QColor("#ef4444"), 0, Qt.PenStyle.DashLine))
            for orientation, value in guides:
                if orientation == "v":
                    painter.drawLine(QPointF(value, rect.top()), QPointF(value, rect.bottom()))
                else:
                    painter.drawLine(QPointF(rect.left(), value), QPointF(rect.right(), value))
        if self.window.current_tool == "connect" and self._hover_node is not None:
            painter.setBrush(QBrush(QColor("#dbeafe")))
            painter.setPen(QPen(QColor("#2563eb"), 1))
            for point in self._hover_node._anchor_points():
                scene_point = self._hover_node.mapToScene(point)
                painter.drawEllipse(scene_point, 5, 5)

    def _node_from_item(self, item):
        while item is not None:
            if isinstance(item, GraphNodeItem):
                return item
            item = item.parentItem()
        return None

    def _edge_from_item(self, item):
        if isinstance(item, GraphEdgeItem):
            return item
        for edge in self.window.edges:
            if item in (edge.label, edge.caption_label):
                return edge
        return None

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        path = ""
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    path = url.toLocalFile()
                    break
        if not path and event.mimeData().hasText():
            text = event.mimeData().text().strip()
            if text.startswith(ShapeTile.MIME_PREFIX):
                shape = text[len(ShapeTile.MIME_PREFIX):]
                if shape in NODE_SHAPES:
                    self.window.add_shape_node(shape, self.mapToScene(event.position().toPoint()))
                    event.acceptProposedAction()
                    return
            path = text
        if path and os.path.exists(path):
            target_node = self._node_from_item(self.itemAt(event.position().toPoint()))
            if target_node is not None:
                self.window.bind_path_to_node(target_node, path)
            else:
                self.window.add_path_node(path, self.mapToScene(event.position().toPoint()))
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def set_zoom(self, zoom: float):
        zoom = max(0.20, min(4.0, zoom))
        factor = zoom / self._zoom
        if abs(factor - 1.0) < 0.001:
            return
        self._zoom = zoom
        self.scale(factor, factor)
        self.window.update_zoom_hint()

    def zoom_by(self, factor: float):
        self.set_zoom(self._zoom * factor)

    def reset_zoom(self):
        self.resetTransform()
        self._zoom = 1.0
        self.window.update_zoom_hint()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        minimap = getattr(self.window, "minimap", None)
        if minimap is not None:
            if not getattr(minimap, "_manual_geometry", False):
                minimap.place_default()
            minimap.update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            self.zoom_by(1.12 if delta > 0 else 1 / 1.12)
            event.accept()
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - event.angleDelta().y())
            event.accept()
            return
        super().wheelEvent(event)

    def _start_pan(self, pos: QPoint):
        self._panning = True
        self._last_pan_pos = pos
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _pan_to(self, pos: QPoint):
        delta = pos - self._last_pan_pos
        self._last_pan_pos = pos
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())

    def _finish_pan(self):
        self._panning = False
        self.setCursor(Qt.CursorShape.OpenHandCursor if self._alt_down else Qt.CursorShape.ArrowCursor)

    def _nearest_anchor(self, node: GraphNodeItem, scene_pos: QPointF):
        points = [node.mapToScene(point) for point in node._anchor_points()]
        if not points:
            return node.scene_center()
        return min(points, key=lambda point: (point.x() - scene_pos.x()) ** 2 + (point.y() - scene_pos.y()) ** 2)

    def _path_from_points(self, points):
        path = QPainterPath()
        if not points:
            return path
        path.moveTo(points[0])
        for point in points[1:]:
            path.lineTo(point)
        return path

    def _orthogonal_preview_points(self, start: QPointF, end: QPointF):
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        if abs(dx) < 8 or abs(dy) < 8:
            return [start, end]
        if abs(dx) >= abs(dy):
            mid_x = start.x() + dx / 2
            return [start, QPointF(mid_x, start.y()), QPointF(mid_x, end.y()), end]
        mid_y = start.y() + dy / 2
        return [start, QPointF(start.x(), mid_y), QPointF(end.x(), mid_y), end]

    def _ensure_connect_preview(self):
        if self._connect_preview is None and self.scene() is not None:
            self._connect_preview = QGraphicsPathItem()
            self._connect_preview.setPen(QPen(QColor("#2563eb"), 1.5, Qt.PenStyle.DashLine))
            self._connect_preview.setZValue(50)
            self.scene().addItem(self._connect_preview)
        return self._connect_preview

    def _update_connect_preview(self, pos: QPoint):
        if self._connect_source is None:
            return
        scene_pos = self.mapToScene(pos)
        target = self._node_from_item(self.itemAt(pos))
        end = self._nearest_anchor(target, scene_pos) if target is not None else (
            self.window.snap_point(scene_pos) if self.window.snap_enabled else scene_pos
        )
        start = self._nearest_anchor(self._connect_source, end)
        preview = self._ensure_connect_preview()
        if preview is not None:
            preview.setPath(self._path_from_points(self._orthogonal_preview_points(start, end)))

    def _clear_connect_preview(self):
        if self._connect_preview is not None and self.scene() is not None:
            self.scene().removeItem(self._connect_preview)
        self._connect_preview = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and (self._alt_down or event.modifiers() & Qt.KeyboardModifier.AltModifier)
        ):
            self._start_pan(event.pos())
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            scene_pos = self.mapToScene(event.pos())
            node = self._node_from_item(self.itemAt(event.pos()))
            if self.window.current_tool == "connect" and node is not None:
                self._connect_source = node
                self._connect_source_anchor = self._nearest_anchor(node, scene_pos)
                self._update_connect_preview(event.pos())
                self.setCursor(Qt.CursorShape.CrossCursor)
                event.accept()
                return
            if self.window.current_tool == "cut":
                edge = self._edge_from_item(self.itemAt(event.pos()))
                if edge is not None:
                    self.window.cut_edge(edge)
                    event.accept()
                    return
            if self.window.current_tool in NODE_SHAPES and node is None:
                self.window.add_shape_node(self.window.current_tool, scene_pos)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._hover_node = self._node_from_item(self.itemAt(event.pos()))
        self.viewport().update()
        if self._panning:
            self._pan_to(event.pos())
            event.accept()
            return
        if self._connect_source is not None:
            self._update_connect_preview(event.pos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            edge = self._edge_from_item(self.itemAt(event.pos()))
            if edge is not None:
                self.window.edit_edge_text(edge)
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton and self.itemAt(event.pos()) is None:
            node = self.window.add_shape_node("文本", self.mapToScene(event.pos()))
            node.setSelected(True)
            self.window.edit_node_text(node)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning and event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton):
            self._finish_pan()
            event.accept()
            return
        if self.window.current_tool == "connect" and self._connect_source is not None:
            target = self._node_from_item(self.itemAt(event.pos()))
            if target is not None and target is not self._connect_source:
                self.window.create_edge(self._connect_source, target)
            self._connect_source = None
            self._clear_connect_preview()
            self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_context_menu(self, pos):
        item = self.itemAt(pos)
        node = self._node_from_item(item)
        edge = self._edge_from_item(item)
        menu = QMenu(self)
        if node is not None:
            preview_action = menu.addAction("预览")
            inline_action = menu.addAction("在画布中显示内容" if not node.content_preview else "隐藏画布内容")
            inline_action.setEnabled(bool(node.path and self.window._supports_inline_preview(node.path)))
            workbench_action = menu.addAction("在软件资源标签页打开")
            open_action = menu.addAction("系统默认打开")
            reveal_action = menu.addAction("在系统资源管理器中显示")
            bind_action = menu.addAction("绑定/替换本地文件")
            bind_folder_action = menu.addAction("绑定/替换本地文件夹")
            edit_text_action = menu.addAction("编辑文本")
            menu.addSeparator()
            copy_action = menu.addAction("复制节点")
            paste_action = menu.addAction("粘贴")
            duplicate_action = menu.addAction("复制为副本")
            menu.addSeparator()
            front_action = menu.addAction("置顶")
            back_action = menu.addAction("置底")
            group_action = menu.addAction("组合")
            ungroup_action = menu.addAction("取消组合")
            leave_container_action = menu.addAction("从容器移出")
            leave_container_action.setEnabled(bool(node.group_id and self.window.nodes.get(node.group_id) and self.window.nodes[node.group_id].shape_type == "容器"))
            menu.addSeparator()
            delete_action = menu.addAction("删除节点")
            action = menu.exec(self.mapToGlobal(pos))
            if action == preview_action:
                self.window.preview_node(node)
            elif action == inline_action and node.path:
                self.window._push_undo()
                node.content_preview = not node.content_preview
                if node.content_preview and node._rect.height() < 150:
                    node.set_size(max(node._rect.width(), 230), 180)
                node.update()
            elif action == workbench_action and node.path:
                self.window.open_path_in_workbench(node.path)
            elif action == open_action and node.path:
                os.startfile(node.path)
            elif action == reveal_action and node.path:
                subprocess.Popen(["explorer", f"/select,{node.path}"])
            elif action == bind_action:
                path, _ = QFileDialog.getOpenFileName(self, "绑定本地文件")
                if path:
                    self.window.bind_path_to_node(node, path)
            elif action == bind_folder_action:
                path = QFileDialog.getExistingDirectory(self, "绑定本地文件夹", self.window.project_root)
                if path:
                    self.window.bind_path_to_node(node, path)
            elif action == edit_text_action:
                self.window.edit_node_text(node)
            elif action == copy_action:
                node.setSelected(True)
                self.window.copy_selected()
            elif action == paste_action:
                self.window.paste()
            elif action == duplicate_action:
                self.scene().clearSelection()
                node.setSelected(True)
                self.window.copy_selected()
                self.window.paste()
            elif action == front_action:
                node.setSelected(True)
                self.window.adjust_layer(1)
            elif action == back_action:
                node.setSelected(True)
                self.window.adjust_layer(-1)
            elif action == group_action:
                self.window.group_selected()
            elif action == ungroup_action:
                node.setSelected(True)
                self.window.ungroup_selected()
            elif action == leave_container_action:
                self.window._push_undo()
                node.group_id = ""
                node.update()
            elif action == delete_action:
                node.setSelected(True)
                self.window.delete_selected()
        elif edge is not None:
            edit_action = menu.addAction("修改关系类型")
            text_action = menu.addAction("编辑连线说明")
            point_action = menu.addAction("添加控制点")
            cut_action = menu.addAction("切断连线")
            delete_action = menu.addAction("删除关系")
            action = menu.exec(self.mapToGlobal(pos))
            if action == edit_action:
                self.window.edit_edge_relation(edge)
            elif action == text_action:
                self.window.edit_edge_text(edge)
            elif action == point_action:
                self.window.add_edge_control_point(edge, self.mapToScene(pos))
            elif action == cut_action:
                self.window.cut_edge(edge)
            elif action == delete_action:
                edge.setSelected(True)
                self.window.delete_selected()
        else:
            add_type_action = menu.addAction("新增关系类型")
            auto_action = menu.addAction("自动布局")
            action = menu.exec(self.mapToGlobal(pos))
            if action == add_type_action:
                self.window.add_relation_type()
            elif action == auto_action:
                self.window.auto_layout()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.window.copy_selected()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.window.paste()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Undo):
            self.window.undo()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self.window.redo()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Delete:
            self.window.delete_selected()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.window.set_tool("select")
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.zoom_in()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Minus and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.zoom_out()
            event.accept()
            return
        if event.key() == Qt.Key.Key_0 and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.reset_zoom()
            event.accept()
            return
        if event.key() == Qt.Key.Key_P and event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.window.open_command_panel()
            event.accept()
            return
        if event.key() == Qt.Key.Key_K and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.window.open_command_panel()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Tab:
            self.window.open_quick_create_node()
            event.accept()
            return
        if event.key() == Qt.Key.Key_G and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.window.ungroup_selected()
            else:
                self.window.group_selected()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
            self._alt_down = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.window.show_bundle_popup()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.window.hide_bundle_popup()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
            self._alt_down = False
            if self._panning:
                self._finish_pan()
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().keyReleaseEvent(event)


class GraphMapWindow(QDialog):
    def __init__(self, project_root: str, metadata_service=None, parent=None):
        super().__init__(parent)
        self.project_root = os.path.abspath(project_root)
        self.metadata_service = metadata_service
        self.nodes = {}
        self.edges = []
        self.relation_types = dict(DEFAULT_RELATION_TYPES)
        self.pages = []
        self.current_page_index = 0
        self.current_tool = "select"
        self.snap_enabled = True
        self.grid_visible = True
        self._bundle_popup = None
        self._undo_stack = []
        self._redo_stack = []
        self._clipboard_nodes = []
        self._undo_capture_armed = False
        self._syncing_group = False
        self._syncing_panel = False
        self._moving_container_children = False
        self._live_undo_armed = False
        self._live_apply_timer = QTimer(self)
        self._live_apply_timer.setSingleShot(True)
        self._live_apply_timer.timeout.connect(self._apply_live_properties)
        self._batch_color = "#e8f1ff"
        self._inline_image_cache = {}
        self._inline_text_cache = {}
        self._migrated_from_version = GRAPH_SCHEMA_VERSION
        self.large_graph_mode = False
        self.graph_bundle_dir = os.path.join(self.project_root, GRAPH_FOLDER_NAME)
        os.makedirs(self.graph_bundle_dir, exist_ok=True)
        self.graph_stem = self._resolve_initial_graph_stem()
        self._loaded_from_legacy_paths = False
        self._sync_graph_paths()
        os.makedirs(self.version_dir, exist_ok=True)
        self.resize(1360, 840)
        self._minimap_update_timer = QTimer(self)
        self._minimap_update_timer.setSingleShot(True)
        self._minimap_update_timer.timeout.connect(self._update_minimap)
        self._setup_ui()
        self._load()

    def _sync_graph_paths(self):
        self.drawio_path = os.path.join(self.graph_bundle_dir, f"{self.graph_stem}.drawio")
        self.storage_path = os.path.join(self.graph_bundle_dir, f"{self.graph_stem}.graph.json")
        self.version_dir = os.path.join(self.graph_bundle_dir, "graph_versions", self.graph_stem)

    def _sanitize_graph_stem(self, raw: str) -> str:
        s = (raw or "").strip()
        if not s or s in (".", ".."):
            return ""
        if any(ch in s for ch in _INVALID_GRAPH_STEM_CHARS):
            return ""
        return s

    def _resolve_initial_graph_stem(self) -> str:
        try:
            names = os.listdir(self.graph_bundle_dir)
        except OSError:
            return DEFAULT_GRAPH_STEM
        drawios = [n for n in names if n.lower().endswith(".drawio")]
        if not drawios:
            return DEFAULT_GRAPH_STEM
        if len(drawios) == 1:
            return os.path.splitext(drawios[0])[0]
        pairs = [(os.path.join(self.graph_bundle_dir, n), os.path.splitext(n)[0]) for n in drawios]
        pairs.sort(key=lambda x: os.path.getmtime(x[0]) if os.path.exists(x[0]) else 0, reverse=True)
        labels = [p[1] for p in pairs]
        selected, ok = QInputDialog.getItem(
            self,
            "选择图谱",
            "「图谱」文件夹中有多个 .drawio 文件，请选择要打开的一个：",
            labels,
            0,
            False,
        )
        if ok and selected:
            return selected
        return pairs[0][1]

    def _project_display_name(self) -> str:
        if self.metadata_service:
            try:
                return self.metadata_service.get_display_name(self.project_root)
            except Exception:
                pass
        return os.path.basename(self.project_root)

    def _refresh_graph_identity_banner(self):
        if not hasattr(self, "_identity_banner") or self._identity_banner is None:
            return
        name = self._project_display_name()
        file_label = f"{self.graph_stem}.drawio"
        self._identity_banner.setText(f"{name} · {file_label}")
        self.setWindowTitle(f"项目图谱 - {name} - {self.graph_stem}")

    def rename_current_graph_bundle(self):
        name, ok = QInputDialog.getText(
            self,
            "重命名图谱",
            "新的图谱名称（不含扩展名）:",
            text=self.graph_stem,
        )
        if not ok:
            return
        stem = self._sanitize_graph_stem(name)
        if not stem:
            self.hint.setText("名称无效，请勿使用 \\ / : * ? \" < > | 等字符。")
            return
        if stem == self.graph_stem:
            return
        new_drawio = os.path.join(self.graph_bundle_dir, f"{stem}.drawio")
        new_json = os.path.join(self.graph_bundle_dir, f"{stem}.graph.json")
        new_ver = os.path.join(self.graph_bundle_dir, "graph_versions", stem)
        if os.path.exists(new_drawio) or os.path.exists(new_json) or os.path.exists(new_ver):
            self.hint.setText("已存在同名图谱文件或版本目录。")
            return
        old_drawio, old_json = self.drawio_path, self.storage_path
        old_ver = os.path.join(self.graph_bundle_dir, "graph_versions", self.graph_stem)
        try:
            if os.path.exists(old_drawio):
                os.rename(old_drawio, new_drawio)
            if os.path.exists(old_json):
                os.rename(old_json, new_json)
            if os.path.isdir(old_ver):
                os.rename(old_ver, new_ver)
        except OSError as exc:
            self.hint.setText(f"重命名失败：{exc}")
            return
        self.graph_stem = stem
        self._sync_graph_paths()
        os.makedirs(self.version_dir, exist_ok=True)
        self._refresh_graph_identity_banner()
        self.hint.setText("图谱文件已重命名。")

    def _default_page(self, name: str = "第 1 页"):
        return {"id": uuid.uuid4().hex, "name": name, "nodes": [], "edges": []}

    def _normalize_page(self, page: dict, index: int = 0):
        page = dict(page or {})
        page.setdefault("id", uuid.uuid4().hex)
        page.setdefault("name", f"第 {index + 1} 页")
        page.setdefault("nodes", [])
        page.setdefault("edges", [])
        return page

    def _ensure_pages(self):
        if not self.pages:
            self.pages = [self._default_page()]
            self.current_page_index = 0
        self.pages = [self._normalize_page(page, index) for index, page in enumerate(self.pages)]
        self.current_page_index = max(0, min(self.current_page_index, len(self.pages) - 1))

    def _capture_current_page(self):
        if not hasattr(self, "scene"):
            return
        self._ensure_pages()
        page = self.pages[self.current_page_index]
        page.update(self._serialize_scene())

    def _refresh_page_combo(self):
        combo = getattr(self, "page_combo", None)
        if combo is None:
            return
        self._ensure_pages()
        combo.blockSignals(True)
        combo.clear()
        for page in self.pages:
            combo.addItem(page.get("name", "画布页"), page.get("id", ""))
        combo.setCurrentIndex(self.current_page_index)
        combo.blockSignals(False)

    def _on_page_changed(self, index: int):
        if index < 0 or index >= len(self.pages) or index == self.current_page_index:
            return
        self._capture_current_page()
        self.current_page_index = index
        self._load_page_scene(self.pages[index])
        self.hint.setText(f"已切换画布页：{self.pages[index].get('name', '')}")

    def add_page(self):
        self._push_undo()
        self._capture_current_page()
        page = self._default_page(f"第 {len(self.pages) + 1} 页")
        self.pages.append(page)
        self.current_page_index = len(self.pages) - 1
        self._refresh_page_combo()
        self._load_page_scene(page)
        self.hint.setText("已新增画布页。")

    def rename_page(self):
        self._ensure_pages()
        page = self.pages[self.current_page_index]
        name, ok = QInputDialog.getText(self, "重命名画布页", "名称:", text=page.get("name", "画布页"))
        if not ok or not name.strip():
            return
        self._push_undo()
        page["name"] = name.strip()
        self._refresh_page_combo()
        self.hint.setText("画布页已重命名。")

    def delete_page(self):
        self._ensure_pages()
        if len(self.pages) <= 1:
            self.hint.setText("至少需要保留一个画布页。")
            return
        self._push_undo()
        self.pages.pop(self.current_page_index)
        self.current_page_index = max(0, min(self.current_page_index, len(self.pages) - 1))
        self._refresh_page_combo()
        self._load_page_scene(self.pages[self.current_page_index])
        self.hint.setText("画布页已删除。")

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self._identity_banner = QLabel("")
        self._identity_banner.setObjectName("graphIdentityBanner")
        self._identity_banner.setWordWrap(True)
        self._identity_banner.setStyleSheet(
            "#graphIdentityBanner { font-size: 13px; font-weight: 600; color: #0f172a; padding: 6px 10px; "
            "background: #e0f2fe; border: 1px solid #bae6fd; border-radius: 6px; }"
        )
        layout.addWidget(self._identity_banner)

        layout.addWidget(self._build_top_toolbar())

        body = QSplitter(Qt.Orientation.Horizontal, self)
        layout.addWidget(body, 1)
        body.addWidget(self._build_palette())

        self.scene = QGraphicsScene(self)
        self.scene.setSceneRect(-3000, -3000, 6000, 6000)
        self.scene.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.BspTreeIndex)
        self.scene.selectionChanged.connect(self._sync_property_panel)
        self.view = GraphView(self)
        self.view.setScene(self.scene)
        body.addWidget(self.view)
        self.minimap = MiniMapWidget(self.view)
        self.minimap.place_default()
        self.scene.changed.connect(lambda *_: self.schedule_minimap_update())

        body.addWidget(self._build_property_panel())
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setStretchFactor(2, 0)
        body.setSizes([160, 920, 280])
        layout.addWidget(self._build_page_bar())
        self._refresh_graph_identity_banner()

    def _build_top_toolbar(self):
        panel = QWidget()
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        main_row = QHBoxLayout()
        main_row.setSpacing(6)
        self.hint = QLabel("当前工具：选择")
        self.hint.setMinimumWidth(130)
        main_row.addWidget(self.hint)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索节点...")
        self.search_edit.setMaximumWidth(220)
        self.search_edit.textChanged.connect(self.search_nodes)
        main_row.addWidget(self.search_edit)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setMinimumWidth(48)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        main_row.addWidget(self.zoom_label)
        main_row.addStretch(1)
        outer.addLayout(main_row)

        ribbon_row = QHBoxLayout()
        ribbon_row.setSpacing(8)
        self._add_ribbon_group(ribbon_row, "工具", [
            ("graph_select.svg", "选择", lambda: self.set_tool("select"), "选择/框选，按住 Alt 拖动画布"),
            ("graph_connect.svg", "连线", lambda: self.set_tool("connect"), "连接两个节点"),
            ("graph_cut.svg", "切断", lambda: self.set_tool("cut"), "点击连线即可切断"),
            ("graph_command.svg", "命令", self.open_command_panel, "命令面板 Ctrl+Shift+P"),
        ])
        self._add_ribbon_group(ribbon_row, "编辑", [
            ("graph_undo.svg", "撤销", self.undo, "撤销 Ctrl+Z"),
            ("graph_redo.svg", "重做", self.redo, "重做 Ctrl+Y"),
            ("copy.svg", "复制", self.copy_selected, "复制 Ctrl+C"),
            ("paste.svg", "粘贴", self.paste, "粘贴 Ctrl+V"),
            ("delete.svg", "删除", self.delete_selected, "删除选中 Del"),
        ])
        self._add_ribbon_group(ribbon_row, "排列", [
            ("graph_group.svg", "组合", self.group_selected, "组合 Ctrl+G"),
            ("graph_ungroup.svg", "解组", self.ungroup_selected, "取消组合 Ctrl+Shift+G"),
            ("graph_align_left.svg", "左齐", lambda: self.align_selected("left"), "左对齐"),
            ("graph_align_top.svg", "顶齐", lambda: self.align_selected("top"), "顶部对齐"),
            ("graph_layout.svg", "布局", self.auto_layout, "自动布局"),
        ])
        self._add_ribbon_group(ribbon_row, "视图", [
            ("graph_zoom_in.svg", "放大", self.zoom_in, "放大"),
            ("graph_zoom_out.svg", "缩小", self.zoom_out, "缩小"),
            ("graph_fit.svg", "适应", self.fit_content, "适应内容"),
            ("graph_grid.svg", "网格", self.toggle_grid, "显示/隐藏网格"),
            ("graph_snap.svg", "吸附", self.toggle_snap, "开启/关闭吸附"),
        ])
        self._add_ribbon_group(ribbon_row, "文件", [
            ("graph_template.svg", "模板", lambda: self.add_template(None), "插入节点模板"),
            ("graph_relation.svg", "关系", self.add_relation_type, "新增关系类型"),
            ("graph_import.svg", "导入", self.import_drawio_file, "导入 draw.io/XML/SVG/PNG 图谱"),
            ("graph_export.svg", "导出", self.export_image, "导出 PNG/SVG/draw.io 图谱"),
            ("graph_history.svg", "历史", self.open_version_history, "版本历史"),
            ("save.svg", "保存", self.save, "保存当前图谱"),
            ("rename.svg", "重命名", self.rename_current_graph_bundle, "重命名当前图谱文件（.drawio / .graph.json）"),
        ])
        ribbon_row.addStretch(1)
        outer.addLayout(ribbon_row)

        self.batch_shape_combo = QComboBox(panel)
        self.batch_shape_combo.addItems(NODE_SHAPES)
        self.batch_shape_combo.hide()
        self.batch_color_button = QPushButton("颜色", panel)
        self.batch_color_button.clicked.connect(self.choose_batch_color)
        self.batch_color_button.hide()
        self.batch_relation_combo = QComboBox(panel)
        for name in self.relation_types:
            self.batch_relation_combo.addItem(name)
        self.batch_relation_combo.hide()
        self.batch_line_style_combo = QComboBox(panel)
        self.batch_line_style_combo.addItems(LINE_STYLES.keys())
        self.batch_line_style_combo.hide()
        return panel

    def _graph_icon(self, icon_name: str):
        return get_icon_theme_manager().icon(icon_name)

    def _add_ribbon_group(self, layout, title: str, buttons):
        frame = RibbonGroupFrame(title)
        frame._ribbon_layout = layout
        frame.setObjectName("graphRibbonGroup")
        frame.setStyleSheet(
            "#graphRibbonGroup { background: #ffffff; border: 1px solid #d1d5db; border-radius: 6px; }"
            "#graphRibbonGroup QToolButton { border: 0; padding: 3px; }"
            "#graphRibbonGroup QToolButton:hover { background: #e0f2fe; border-radius: 4px; }"
        )
        group_layout = QVBoxLayout(frame)
        group_layout.setContentsMargins(5, 4, 5, 3)
        group_layout.setSpacing(2)
        button_row = QHBoxLayout()
        button_row.setSpacing(2)
        for icon_name, text, slot, tooltip in buttons:
            self._add_ribbon_button(button_row, icon_name, text, slot, tooltip)
        group_layout.addLayout(button_row)
        label = QLabel(title)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("color: #64748b; font-size: 10px;")
        group_layout.addWidget(label)
        layout.addWidget(frame)
        return frame

    def _add_ribbon_button(self, layout, icon_name: str, text: str, slot, tooltip: str = ""):
        button = QToolButton()
        button.setIcon(self._graph_icon(icon_name))
        button.setIconSize(QSize(20, 20))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setToolTip(tooltip or text)
        button.setAccessibleName(text)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def _build_page_bar(self):
        panel = QFrame()
        panel.setObjectName("graphPageBar")
        panel.setStyleSheet(
            "#graphPageBar { background: #f8fafc; border-top: 1px solid #d1d5db; }"
            "#graphPageBar QPushButton { min-width: 58px; }"
        )
        page_row = QHBoxLayout(panel)
        page_row.setContentsMargins(6, 4, 6, 4)
        page_row.setSpacing(6)
        page_row.addWidget(QLabel("画布页"))
        self.page_combo = QComboBox()
        self.page_combo.setMinimumWidth(180)
        self.page_combo.currentIndexChanged.connect(self._on_page_changed)
        page_row.addWidget(self.page_combo)
        self._add_toolbar_button(page_row, "新增页", self.add_page, "新增画布页")
        self._add_toolbar_button(page_row, "重命名", self.rename_page, "重命名当前画布页")
        self._add_toolbar_button(page_row, "删除页", self.delete_page, "删除当前画布页")
        page_row.addStretch(1)
        return panel

    def _add_toolbar_button(self, layout, text: str, slot, tooltip: str = ""):
        button = QPushButton(text)
        button.setMinimumWidth(58)
        button.setToolTip(tooltip or text)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def _add_menu_button(self, layout, text: str, actions):
        button = QToolButton()
        button.setText(text)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setToolTip(text)
        menu = QMenu(button)
        for item in actions:
            if item is None:
                menu.addSeparator()
                continue
            label, callback = item
            action = QAction(label, menu)
            action.triggered.connect(lambda checked=False, cb=callback: cb())
            menu.addAction(action)
        button.setMenu(menu)
        layout.addWidget(button)
        return button

    def _build_palette(self):
        panel = QWidget()
        panel.setFixedWidth(190)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)
        self._add_collapsible_shape_section(layout, "通用", NODE_SHAPES)
        self._add_collapsible_button_section(layout, "工具", [
            ("选择", lambda: self.set_tool("select")),
            ("连线", lambda: self.set_tool("connect")),
            ("切断", lambda: self.set_tool("cut")),
        ])
        self._add_collapsible_button_section(layout, "节点模板", [
            ("文件处理流", lambda: self.add_template("file_flow")),
            ("输入输出链", lambda: self.add_template("io_chain")),
            ("论文结构", lambda: self.add_template("paper")),
            ("自定义模板", lambda: self.add_template("custom")),
        ])
        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        return panel

    def _add_collapsible_shape_section(self, layout, title: str, shapes):
        header = QToolButton()
        header.setText(title)
        header.setCheckable(True)
        header.setChecked(True)
        header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        header.setArrowType(Qt.ArrowType.DownArrow)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setSpacing(4)
        for index, shape in enumerate(shapes):
            tile = ShapeTile(shape)
            tile.clicked.connect(lambda checked=False, s=shape: self.set_tool(s))
            grid.addWidget(tile, index // 3, index % 3)
        header.toggled.connect(lambda checked, b=body, h=header: (b.setVisible(checked), h.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)))
        layout.addWidget(header)
        layout.addWidget(body)

    def _add_collapsible_button_section(self, layout, title: str, buttons):
        header = QToolButton()
        header.setText(title)
        header.setCheckable(True)
        header.setChecked(True)
        header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        header.setArrowType(Qt.ArrowType.DownArrow)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(2, 2, 2, 2)
        body_layout.setSpacing(4)
        for label, callback in buttons:
            button = QPushButton(label)
            button.clicked.connect(callback)
            body_layout.addWidget(button)
        header.toggled.connect(lambda checked, b=body, h=header: (b.setVisible(checked), h.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)))
        layout.addWidget(header)
        layout.addWidget(body)

    def _build_property_panel(self):
        panel = QWidget()
        panel.setFixedWidth(300)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        style_tab = QWidget()
        style_layout = QVBoxLayout(style_tab)
        style_layout.setContentsMargins(8, 8, 8, 8)
        style_layout.setSpacing(8)
        self._add_section_label(style_layout, "预设颜色")
        self._add_color_swatches(style_layout, ["#ffffff", "#f8fafc", "#dbeafe", "#dcfce7", "#ffedd5", "#fef3c7", "#fecaca", "#e9d5ff"])
        self.fill_check = QCheckBox("填充")
        self.fill_check.setChecked(True)
        self.node_color_button = QPushButton("填充颜色")
        self.node_color_button.clicked.connect(self.choose_node_color)
        fill_row = QHBoxLayout()
        fill_row.addWidget(self.fill_check)
        fill_row.addWidget(self.node_color_button, 1)
        style_layout.addLayout(fill_row)
        self.stroke_check = QCheckBox("线条")
        self.stroke_check.setChecked(True)
        self.stroke_color_button = QPushButton("线条颜色")
        self.stroke_color_button.clicked.connect(self.choose_stroke_color)
        stroke_row = QHBoxLayout()
        stroke_row.addWidget(self.stroke_check)
        stroke_row.addWidget(self.stroke_color_button, 1)
        style_layout.addLayout(stroke_row)
        style_form = QFormLayout()
        self.line_width_spin = QDoubleSpinBox()
        self.line_width_spin.setRange(0.5, 16.0)
        self.line_width_spin.setSingleStep(0.5)
        self.line_width_spin.setSuffix(" pt")
        self.line_width_spin.setValue(1.0)
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(10, 100)
        self.opacity_spin.setSuffix(" %")
        self.opacity_spin.setValue(100)
        style_form.addRow("线宽", self.line_width_spin)
        style_form.addRow("不透明度", self.opacity_spin)
        style_layout.addLayout(style_form)
        self.shadow_check = QCheckBox("阴影")
        style_layout.addWidget(self.shadow_check)
        self.apply_style_button = QPushButton("应用样式")
        self.apply_style_button.clicked.connect(self.apply_selected_properties)
        style_layout.addWidget(self.apply_style_button)

        self._add_section_label(style_layout, "连线")
        edge_form = QFormLayout()
        self.relation_combo = QComboBox()
        self.line_style_combo = QComboBox()
        self.line_style_combo.addItems(LINE_STYLES.keys())
        self.edge_caption_edit = QLineEdit()
        self.edge_caption_edit.setPlaceholderText("双击连线也可编辑")
        edge_form.addRow("关系", self.relation_combo)
        edge_form.addRow("线型", self.line_style_combo)
        edge_form.addRow("说明", self.edge_caption_edit)
        style_layout.addLayout(edge_form)
        self.apply_edge_button = QPushButton("应用连线")
        self.apply_edge_button.clicked.connect(self.apply_edge_properties)
        style_layout.addWidget(self.apply_edge_button)
        style_layout.addStretch(1)
        tabs.addTab(style_tab, "样式")

        text_tab = QWidget()
        text_layout = QVBoxLayout(text_tab)
        text_layout.setContentsMargins(8, 8, 8, 8)
        text_layout.setSpacing(8)
        text_form = QFormLayout()
        self.node_name_edit = QLineEdit()
        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(8, 48)
        self.font_size_spin.setSuffix(" px")
        self.font_size_spin.setValue(12)
        self.text_align_combo = QComboBox()
        self.text_align_combo.addItems(["左对齐", "居中", "右对齐"])
        text_form.addRow("文本", self.node_name_edit)
        text_form.addRow("字号", self.font_size_spin)
        text_form.addRow("位置", self.text_align_combo)
        text_layout.addLayout(text_form)
        text_flags = QHBoxLayout()
        self.font_bold_check = QCheckBox("加粗")
        self.font_italic_check = QCheckBox("斜体")
        self.text_color_button = QPushButton("字体颜色")
        self.text_color_button.clicked.connect(self.choose_text_color)
        text_flags.addWidget(self.font_bold_check)
        text_flags.addWidget(self.font_italic_check)
        text_layout.addLayout(text_flags)
        text_layout.addWidget(self.text_color_button)
        self.apply_text_button = QPushButton("应用文本")
        self.apply_text_button.clicked.connect(self.apply_node_properties)
        text_layout.addWidget(self.apply_text_button)
        self.node_path_label = QLabel("-")
        self.node_path_label.setWordWrap(True)
        text_layout.addWidget(QLabel("绑定路径"))
        text_layout.addWidget(self.node_path_label)
        text_layout.addStretch(1)
        tabs.addTab(text_tab, "文本")

        arrange_tab = QWidget()
        arrange_layout = QVBoxLayout(arrange_tab)
        arrange_layout.setContentsMargins(8, 8, 8, 8)
        arrange_layout.setSpacing(8)
        arrange_form = QFormLayout()
        self.node_shape_combo = QComboBox()
        self.node_shape_combo.addItems(NODE_SHAPES)
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(20, 2000)
        self.width_spin.setSuffix(" pt")
        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(20, 2000)
        self.height_spin.setSuffix(" pt")
        self.x_spin = QDoubleSpinBox()
        self.x_spin.setRange(-100000, 100000)
        self.x_spin.setSuffix(" pt")
        self.y_spin = QDoubleSpinBox()
        self.y_spin.setRange(-100000, 100000)
        self.y_spin.setSuffix(" pt")
        self.angle_spin = QDoubleSpinBox()
        self.angle_spin.setRange(0, 359)
        self.angle_spin.setSuffix("°")
        arrange_form.addRow("形状", self.node_shape_combo)
        arrange_form.addRow("宽", self.width_spin)
        arrange_form.addRow("高", self.height_spin)
        arrange_form.addRow("左", self.x_spin)
        arrange_form.addRow("上", self.y_spin)
        arrange_form.addRow("角度", self.angle_spin)
        arrange_layout.addLayout(arrange_form)
        arrange_buttons = QHBoxLayout()
        rotate_left = QPushButton("左转")
        rotate_left.clicked.connect(lambda: self.rotate_selected(-15))
        rotate_right = QPushButton("右转")
        rotate_right.clicked.connect(lambda: self.rotate_selected(15))
        arrange_buttons.addWidget(rotate_left)
        arrange_buttons.addWidget(rotate_right)
        arrange_layout.addLayout(arrange_buttons)
        self.lock_check = QCheckBox("锁定")
        arrange_layout.addWidget(self.lock_check)
        self.apply_arrange_button = QPushButton("应用排列")
        self.apply_arrange_button.clicked.connect(self.apply_node_properties)
        arrange_layout.addWidget(self.apply_arrange_button)
        for text, slot in [
            ("移至最前", lambda: self.adjust_layer(1)),
            ("移至最后", lambda: self.adjust_layer(-1)),
            ("对齐到网格", self.align_to_grid),
            ("组合", self.group_selected),
            ("取消组合", self.ungroup_selected),
        ]:
            button = QPushButton(text)
            button.clicked.connect(slot)
            arrange_layout.addWidget(button)
        self._add_section_label(arrange_layout, "画布")
        for text, slot in [
            ("显示/隐藏网格", self.toggle_grid),
            ("开启/关闭吸附", self.toggle_snap),
            ("适应内容", self.fit_content),
        ]:
            button = QPushButton(text)
            button.clicked.connect(slot)
            arrange_layout.addWidget(button)
        self._add_section_label(arrange_layout, "图层")
        self.layer_list = QListWidget()
        self.layer_list.setMaximumHeight(160)
        self.layer_list.itemClicked.connect(self._select_layer_item)
        arrange_layout.addWidget(self.layer_list)
        arrange_layout.addStretch(1)
        tabs.addTab(arrange_tab, "排列")

        data_tab = QWidget()
        data_layout = QVBoxLayout(data_tab)
        data_layout.setContentsMargins(8, 8, 8, 8)
        data_layout.setSpacing(8)
        self._add_section_label(data_layout, "绑定数据")
        data_form = QFormLayout()
        self.binding_kind_label = QLabel("-")
        self.binding_kind_label.setWordWrap(True)
        self.binding_absolute_label = QLabel("-")
        self.binding_absolute_label.setWordWrap(True)
        self.binding_relative_label = QLabel("-")
        self.binding_relative_label.setWordWrap(True)
        self.binding_link_label = QLabel("-")
        self.binding_link_label.setWordWrap(True)
        data_form.addRow("类型", self.binding_kind_label)
        data_form.addRow("绝对路径", self.binding_absolute_label)
        data_form.addRow("项目相对路径", self.binding_relative_label)
        data_form.addRow("draw.io 链接", self.binding_link_label)
        data_layout.addLayout(data_form)
        self.rebind_file_button = QPushButton("绑定/替换文件")
        self.rebind_file_button.clicked.connect(self.bind_selected_file)
        self.rebind_folder_button = QPushButton("绑定/替换文件夹")
        self.rebind_folder_button.clicked.connect(self.bind_selected_folder)
        data_layout.addWidget(self.rebind_file_button)
        data_layout.addWidget(self.rebind_folder_button)
        data_layout.addStretch(1)
        tabs.addTab(data_tab, "数据")

        self._refresh_relation_combo()
        self._connect_live_property_controls()
        return panel

    def _add_section_label(self, layout, text: str):
        label = QLabel(text)
        label.setStyleSheet("font-weight: 600;")
        layout.addWidget(label)
        return label

    def _add_color_swatches(self, layout, colors):
        row = QHBoxLayout()
        row.setSpacing(4)
        for color in colors:
            button = QPushButton()
            button.setFixedSize(26, 22)
            button.setToolTip(color)
            button.setStyleSheet(f"QPushButton {{ background: {color}; border: 1px solid #94a3b8; }}")
            button.clicked.connect(lambda checked=False, c=color: self._apply_swatch_color(c))
            row.addWidget(button)
        layout.addLayout(row)

    def _apply_swatch_color(self, color: str):
        self.node_color_button.setProperty("selectedColor", color)
        self.node_color_button.setStyleSheet(f"QPushButton {{ background: {color}; }}")
        self._batch_color = color
        if hasattr(self, "batch_color_button"):
            self.batch_color_button.setStyleSheet(f"QPushButton {{ background: {color}; }}")
        self.schedule_live_apply()

    def _connect_live_property_controls(self):
        controls = [
            self.node_shape_combo,
            self.fill_check,
            self.stroke_check,
            self.line_width_spin,
            self.opacity_spin,
            self.shadow_check,
            self.font_size_spin,
            self.text_align_combo,
            self.font_bold_check,
            self.font_italic_check,
            self.width_spin,
            self.height_spin,
            self.x_spin,
            self.y_spin,
            self.angle_spin,
            self.lock_check,
            self.relation_combo,
            self.line_style_combo,
        ]
        for control in controls:
            if isinstance(control, QComboBox):
                control.currentTextChanged.connect(lambda *_: self.schedule_live_apply())
            elif isinstance(control, (QSpinBox, QDoubleSpinBox)):
                control.valueChanged.connect(lambda *_: self.schedule_live_apply())
            elif isinstance(control, QCheckBox):
                control.toggled.connect(lambda *_: self.schedule_live_apply())
        self.node_name_edit.textEdited.connect(lambda *_: self.schedule_live_apply())
        self.edge_caption_edit.textEdited.connect(lambda *_: self.schedule_live_apply())

    def schedule_live_apply(self):
        if self._syncing_panel:
            return
        if not self.scene.selectedItems():
            return
        if not self._live_undo_armed:
            self._push_undo()
            self._live_undo_armed = True
        self._live_apply_timer.start(180)

    def _apply_live_properties(self):
        if self._syncing_panel:
            return
        self.apply_node_properties(push_undo=False)
        self.apply_edge_properties(push_undo=False)

    def set_tool(self, tool: str):
        self.current_tool = tool
        display = {"select": "选择", "connect": "连线", "cut": "切断"}.get(tool, tool)
        self.hint.setText(f"当前工具：{display}")
        self.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag if tool == "select" else QGraphicsView.DragMode.NoDrag)

    def update_zoom_hint(self):
        if hasattr(self, "zoom_label"):
            self.zoom_label.setText(f"{int(self.view._zoom * 100)}%")

    def zoom_in(self):
        self.view.zoom_by(1.12)

    def zoom_out(self):
        self.view.zoom_by(1 / 1.12)

    def reset_zoom(self):
        self.view.reset_zoom()

    def fit_content(self):
        rect = self.scene.itemsBoundingRect()
        if rect.isNull():
            self.reset_zoom()
            return
        self.view.fitInView(rect.adjusted(-120, -120, 120, 120), Qt.AspectRatioMode.KeepAspectRatio)
        self.view._zoom = self.view.transform().m11()
        self.update_zoom_hint()

    def toggle_grid(self):
        self.grid_visible = not self.grid_visible
        self.view.viewport().update()

    def toggle_snap(self):
        self.snap_enabled = not self.snap_enabled
        self.hint.setText(f"吸附网格：{'开启' if self.snap_enabled else '关闭'}")

    def toggle_minimap(self):
        minimap = getattr(self, "minimap", None)
        if minimap is None:
            return
        minimap.setVisible(not minimap.isVisible())

    def schedule_minimap_update(self):
        if getattr(self, "minimap", None) is None:
            return
        if self.large_graph_mode and not self.minimap.isVisible():
            return
        self._minimap_update_timer.start(120 if self.large_graph_mode else 60)

    def _update_minimap(self):
        if getattr(self, "minimap", None) is not None and self.minimap.isVisible():
            self.minimap.update()

    def edit_node_text(self, node: GraphNodeItem):
        if node is None:
            return
        existing = getattr(self, "_text_editor", None)
        if existing is not None:
            existing.deleteLater()
            self._text_editor = None

        self._push_undo()
        scene_rect = node.sceneBoundingRect()
        view_rect = self.view.mapFromScene(scene_rect).boundingRect().adjusted(18, 18, -18, -18)
        if view_rect.width() < 120:
            view_rect.setWidth(120)
        if view_rect.height() < 28:
            view_rect.setHeight(28)

        editor = QLineEdit(self.view.viewport())
        editor.setText(node.title)
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        editor.setGeometry(view_rect)
        editor.setStyleSheet(
            "QLineEdit { background: #ffffff; border: 1px solid #2563eb; "
            "border-radius: 4px; padding: 2px 6px; }"
        )
        self._text_editor = editor

        def commit():
            if getattr(self, "_text_editor", None) is not editor:
                return
            text = editor.text().strip()
            if text:
                node.set_title(text)
                self._sync_property_panel()
            self._text_editor = None
            editor.deleteLater()

        editor.editingFinished.connect(commit)
        editor.show()
        editor.setFocus(Qt.FocusReason.MouseFocusReason)
        editor.selectAll()

    def edit_edge_text(self, edge: GraphEdgeItem):
        if edge is None:
            return
        existing = getattr(self, "_text_editor", None)
        if existing is not None:
            existing.deleteLater()
            self._text_editor = None

        self._push_undo()
        mid = edge._middle_point()
        point = self.view.mapFromScene(mid)
        editor = QLineEdit(self.view.viewport())
        editor.setText(edge.caption)
        editor.setPlaceholderText("连线说明")
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        editor.setGeometry(point.x() - 90, point.y() + 8, 180, 28)
        editor.setStyleSheet(
            "QLineEdit { background: #ffffff; border: 1px solid #2563eb; "
            "border-radius: 4px; padding: 2px 6px; }"
        )
        self._text_editor = editor

        def commit():
            if getattr(self, "_text_editor", None) is not editor:
                return
            edge.set_caption(editor.text().strip())
            if hasattr(self, "edge_caption_edit"):
                self.edge_caption_edit.setText(edge.caption)
            self._text_editor = None
            editor.deleteLater()

        editor.editingFinished.connect(commit)
        editor.show()
        editor.setFocus(Qt.FocusReason.MouseFocusReason)
        editor.selectAll()

    def snap_point(self, point: QPointF):
        return QPointF(round(point.x() / GRID_SIZE) * GRID_SIZE, round(point.y() / GRID_SIZE) * GRID_SIZE)

    def alignment_guides(self):
        selected = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if len(selected) != 1:
            return []
        current = selected[0]
        center = current.scene_center()
        guides = []
        for node in self.nodes.values():
            if node is current:
                continue
            other = node.scene_center()
            if abs(center.x() - other.x()) <= 6:
                guides.append(("v", other.x()))
            if abs(center.y() - other.y()) <= 6:
                guides.append(("h", other.y()))
        return guides

    def _refresh_relation_combo(self):
        for attr in ("relation_combo", "batch_relation_combo"):
            combo = getattr(self, attr, None)
            if combo is None:
                continue
            current = combo.currentText()
            combo.clear()
            for name in self.relation_types:
                combo.addItem(name)
            if current:
                idx = combo.findText(current)
                if idx >= 0:
                    combo.setCurrentIndex(idx)

    def _display_name(self, path: str):
        if self.metadata_service is not None:
            try:
                return self.metadata_service.get_display_name(path)
            except Exception:
                pass
        return os.path.basename(path) or path

    def inline_image_preview(self, path: str):
        path = os.path.abspath(path)
        mtime = os.path.getmtime(path) if os.path.exists(path) else 0
        cached = self._inline_image_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        pixmap = QPixmap(path)
        self._inline_image_cache[path] = (mtime, pixmap)
        return pixmap

    def inline_text_preview(self, path: str, max_chars: int = 320):
        path = os.path.abspath(path)
        mtime = os.path.getmtime(path) if os.path.exists(path) else 0
        cached = self._inline_text_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        text = ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read(max_chars).strip()
        except Exception:
            text = ""
        if len(text) >= max_chars:
            text += "..."
        self._inline_text_cache[path] = (mtime, text)
        return text

    def _supports_inline_preview(self, path: str):
        suffix = os.path.splitext(path or "")[1].lower()
        return suffix in IMAGE_EXTENSIONS or suffix in TEXT_PREVIEW_EXTENSIONS

    def _bundle_record(self, path: str):
        try:
            return self.metadata_service.get_record(path, create=False) if self.metadata_service else None
        except Exception:
            return None

    def _has_bundle(self, path: str) -> bool:
        record = self._bundle_record(path)
        return bool(record and record.bundle_enabled)

    def _find_workbench_container(self):
        widget = self.parentWidget()
        while widget is not None:
            container = getattr(widget, "workbench_container", None)
            if container is not None:
                return container
            widget = widget.parentWidget()
        app = QApplication.instance()
        if app is not None:
            for widget in app.topLevelWidgets():
                container = getattr(widget, "workbench_container", None)
                if container is not None:
                    return container
        return None

    def open_path_in_workbench(self, path: str):
        if not path:
            return
        path = os.path.abspath(path)
        container = self._find_workbench_container()
        if container is None:
            if os.path.exists(path):
                os.startfile(path if os.path.isdir(path) else os.path.dirname(path))
            self.hint.setText("未找到主工作面板，已回退到系统打开。")
            return
        target_dir = path if os.path.isdir(path) else os.path.dirname(path)
        if not target_dir or not os.path.isdir(target_dir):
            self.hint.setText("路径不存在，无法在软件资源标签页打开。")
            return
        pane = getattr(container, "active_pane", None)
        if pane is None and getattr(container, "panes", None):
            container.set_active_pane(container.panes[0])
            pane = container.active_pane
        if pane is not None and hasattr(pane, "_open_resource_tab"):
            pane._open_resource_tab(target_dir, select=True)
            if os.path.isfile(path) and hasattr(pane, "select_path"):
                pane.select_path(path)
        else:
            container.open_path_in_active_pane(target_dir)
            if os.path.isfile(path):
                container.select_in_active_pane(path)
        self.hint.setText("已在软件资源标签页打开。")

    def move_container_children(self, container: GraphNodeItem, delta: QPointF):
        if getattr(self, "_moving_container_children", False):
            return
        if abs(delta.x()) < 0.01 and abs(delta.y()) < 0.01:
            return
        self._moving_container_children = True
        try:
            for node in self.nodes.values():
                if node is not container and node.group_id == container.node_id:
                    node.setPos(node.pos() + delta)
        finally:
            self._moving_container_children = False

    def update_container_membership(self, node: GraphNodeItem):
        if node is None:
            return
        if node.shape_type == "容器":
            container_rect = node.sceneBoundingRect()
            for other in self.nodes.values():
                if other is node:
                    continue
                inside = container_rect.contains(other.scene_center())
                if inside:
                    other.group_id = node.node_id
                    other.update()
                elif other.group_id == node.node_id:
                    other.group_id = ""
                    other.update()
            return
        center = node.scene_center()
        containers = [
            candidate for candidate in self.nodes.values()
            if candidate is not node
            and candidate.shape_type == "容器"
            and candidate.sceneBoundingRect().contains(center)
        ]
        if containers:
            container = min(
                containers,
                key=lambda item: item.sceneBoundingRect().width() * item.sceneBoundingRect().height(),
            )
            node.group_id = container.node_id
            node.update()
            return
        current_container = self.nodes.get(node.group_id)
        if current_container is not None and current_container.shape_type == "容器":
            node.group_id = ""
            node.update()

    def capture_undo_once(self):
        if not self._undo_capture_armed:
            self._push_undo()
            self._undo_capture_armed = True

    def _push_undo(self):
        self._undo_stack.append(self._serialize())
        if len(self._undo_stack) > 60:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(self._serialize())
        self._load_data(self._undo_stack.pop())

    def redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(self._serialize())
        self._load_data(self._redo_stack.pop())

    def add_shape_node(self, shape_type: str, pos: QPointF = None):
        self._push_undo()
        title = "文本" if shape_type == "文本" else shape_type
        color = "#ffffff" if shape_type == "容器" else "#f8fafc"
        layer = -20 if shape_type == "容器" else 0
        node = GraphNodeItem(self, uuid.uuid4().hex, "", title, color=color, shape_type=shape_type, layer=layer)
        node.setPos(pos or QPointF(0, 0))
        node.setZValue(layer)
        self.scene.addItem(node)
        self.nodes[node.node_id] = node
        self._refresh_layer_panel()
        return node

    def add_path_node(self, path: str, pos: QPointF = None):
        path = os.path.abspath(path)
        for node in self.nodes.values():
            if node.path and os.path.abspath(node.path) == path:
                node.setSelected(True)
                self.view.centerOn(node)
                return node
        self._push_undo()
        color = "#e8f1ff" if os.path.isdir(path) else "#fff7ed"
        suffix = os.path.splitext(path)[1].lower()
        shape_type = "图片" if suffix in IMAGE_EXTENSIONS else "圆角矩形"
        inline = suffix in IMAGE_EXTENSIONS
        node = GraphNodeItem(
            self,
            uuid.uuid4().hex,
            path,
            self._display_name(path),
            color=color,
            shape_type=shape_type,
            bundle_mark=self._has_bundle(path),
            height=160 if inline else 76,
            content_preview=inline,
        )
        node.setPos(pos or QPointF(0, 0))
        self.scene.addItem(node)
        self.nodes[node.node_id] = node
        self._refresh_layer_panel()
        return node

    def bind_path_to_node(self, node: GraphNodeItem, path: str):
        if not node or not path or not os.path.exists(path):
            return
        self._push_undo()
        node.bind_path(path)
        self._sync_property_panel()

    def bind_selected_file(self):
        node = next((item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)), None)
        if node is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "绑定本地文件", self.project_root)
        if path:
            self.bind_path_to_node(node, path)

    def bind_selected_folder(self):
        node = next((item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)), None)
        if node is None:
            return
        path = QFileDialog.getExistingDirectory(self, "绑定本地文件夹", self.project_root)
        if path:
            self.bind_path_to_node(node, path)

    def _edge_color(self, relation: str):
        return self.relation_types.get(relation, "#667085")

    def create_edge(
        self,
        source: GraphNodeItem,
        target: GraphNodeItem,
        relation: str = None,
        line_style: str = None,
        push_undo: bool = True,
        caption: str = "",
        stroke_width: float = None,
        manual_points=None,
    ):
        if source is target:
            return None
        relation = relation or self.relation_combo.currentText() or "参考"
        line_style = line_style or self.line_style_combo.currentText() or "实线"
        for edge in self.edges:
            if edge.source is source and edge.target is target:
                if push_undo:
                    self._push_undo()
                edge.update_relation(relation, self._edge_color(relation), line_style)
                if caption:
                    edge.set_caption(caption)
                if stroke_width is not None:
                    edge.set_stroke_width(stroke_width)
                return edge
        if push_undo:
            self._push_undo()
        edge = GraphEdgeItem(
            source,
            target,
            relation,
            self._edge_color(relation),
            line_style,
            caption=caption,
            stroke_width=stroke_width or 2.0,
            manual_points=manual_points,
        )
        self.scene.addItem(edge)
        edge.attach_label(self.scene)
        self.edges.append(edge)
        return edge

    def add_relation_type(self):
        name, ok = QInputDialog.getText(self, "新增关系类型", "关系名称:")
        if not ok or not name.strip():
            return
        color = QColorDialog.getColor(QColor("#667085"), self, "关系颜色")
        self.relation_types[name.strip()] = color.name() if color.isValid() else "#667085"
        self._refresh_relation_combo()

    def edit_edge_relation(self, edge: GraphEdgeItem):
        relation, ok = QInputDialog.getItem(self, "修改关系类型", "关系:", list(self.relation_types.keys()), 0, False)
        if ok and relation:
            self._push_undo()
            edge.update_relation(relation, self._edge_color(relation), edge.line_style)

    def choose_node_color(self):
        color = QColorDialog.getColor(QColor("#e8f1ff"), self, "节点颜色")
        if color.isValid():
            self.node_color_button.setProperty("selectedColor", color.name())
            self.node_color_button.setStyleSheet(f"QPushButton {{ background: {color.name()}; }}")
            self.schedule_live_apply()

    def choose_stroke_color(self):
        color = QColorDialog.getColor(QColor("#3b6ea8"), self, "线条颜色")
        if color.isValid():
            self.stroke_color_button.setProperty("selectedColor", color.name())
            self.stroke_color_button.setStyleSheet(f"QPushButton {{ background: {color.name()}; }}")
            self.schedule_live_apply()

    def choose_text_color(self):
        color = QColorDialog.getColor(QColor("#111827"), self, "字体颜色")
        if color.isValid():
            self.text_color_button.setProperty("selectedColor", color.name())
            self.text_color_button.setStyleSheet(f"QPushButton {{ background: {color.name()}; }}")
            self.schedule_live_apply()

    def choose_batch_color(self):
        color = QColorDialog.getColor(QColor(self._batch_color), self, "批量样式颜色")
        if color.isValid():
            self._batch_color = color.name()
            self.batch_color_button.setStyleSheet(f"QPushButton {{ background: {self._batch_color}; }}")

    def rotate_selected(self, delta: float):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        self._push_undo()
        for node in nodes:
            node.set_rotation_angle(node.rotation_angle + delta)
        self._refresh_layer_panel()

    def apply_batch_style(self):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        edges = [item for item in self.scene.selectedItems() if isinstance(item, GraphEdgeItem)]
        if not nodes and not edges:
            self.hint.setText("请选择节点或连线后再应用批量样式。")
            return
        self._push_undo()
        for node in nodes:
            node.set_shape_type(self.batch_shape_combo.currentText())
            node.set_color(self._batch_color)
            node.set_stroke(width=self.line_width_spin.value())
            node.fill_enabled = self.fill_check.isChecked()
            node.stroke_enabled = self.stroke_check.isChecked()
            node.style_opacity = self.opacity_spin.value()
            node.shadow = self.shadow_check.isChecked()
        relation = self.batch_relation_combo.currentText() or "参考"
        line_style = self.batch_line_style_combo.currentText() or "实线"
        for edge in edges:
            edge.update_relation(relation, self._edge_color(relation), line_style)
            edge.set_stroke_width(self.line_width_spin.value())
        self._sync_property_panel()
        self.hint.setText(f"已应用样式：{len(nodes)} 个节点，{len(edges)} 条连线。")

    def apply_selected_properties(self):
        self._push_undo()
        self.apply_node_properties(push_undo=False)
        self.apply_edge_properties(push_undo=False)

    def align_to_grid(self):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        self._push_undo()
        for node in nodes:
            node.setPos(self.snap_point(node.pos()))
            node.set_size(
                round(node._rect.width() / GRID_SIZE) * GRID_SIZE,
                round(node._rect.height() / GRID_SIZE) * GRID_SIZE,
            )

    def apply_node_properties(self, push_undo: bool = True):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        if push_undo:
            self._push_undo()
        color = self.node_color_button.property("selectedColor")
        stroke_color = self.stroke_color_button.property("selectedColor")
        text_color = self.text_color_button.property("selectedColor")
        single = len(nodes) == 1
        for node in nodes:
            if single and self.node_name_edit.text().strip():
                node.set_title(self.node_name_edit.text().strip())
            node.set_shape_type(self.node_shape_combo.currentText())
            if color:
                node.set_color(color)
            if stroke_color:
                node.set_stroke(stroke_color, self.line_width_spin.value())
            else:
                node.set_stroke(width=self.line_width_spin.value())
            node.fill_enabled = self.fill_check.isChecked()
            node.stroke_enabled = self.stroke_check.isChecked()
            node.style_opacity = self.opacity_spin.value()
            node.shadow = self.shadow_check.isChecked()
            node.set_text_style(
                color=text_color,
                font_size=self.font_size_spin.value(),
                bold=self.font_bold_check.isChecked(),
                italic=self.font_italic_check.isChecked(),
                align=self.text_align_combo.currentText(),
            )
            if single:
                node.set_size(self.width_spin.value(), self.height_spin.value())
                node.setPos(QPointF(self.x_spin.value(), self.y_spin.value()))
                node.set_rotation_angle(self.angle_spin.value())
                node.set_locked(self.lock_check.isChecked())
            node.update()
        self._refresh_layer_panel()

    def apply_edge_properties(self, push_undo: bool = True):
        edges = [item for item in self.scene.selectedItems() if isinstance(item, GraphEdgeItem)]
        if not edges:
            return
        if push_undo:
            self._push_undo()
        relation = self.relation_combo.currentText() or "参考"
        line_style = self.line_style_combo.currentText() or "实线"
        for edge in edges:
            edge.update_relation(relation, self._edge_color(relation), line_style)
            edge.set_caption(self.edge_caption_edit.text().strip())
            edge.set_stroke_width(self.line_width_spin.value())

    def batch_set_relation(self):
        edges = [item for item in self.scene.selectedItems() if isinstance(item, GraphEdgeItem)]
        if not edges:
            self.hint.setText("请选择一条或多条连线后批量设置关系。")
            return
        self.apply_edge_properties()
        self.hint.setText(f"已批量设置 {len(edges)} 条连线。")

    def group_selected(self):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if len(nodes) < 2:
            self.hint.setText("请选择至少两个节点后组合。")
            return
        self._push_undo()
        group_id = uuid.uuid4().hex
        for node in nodes:
            node.group_id = group_id
            node.update()
        self.hint.setText(f"已组合 {len(nodes)} 个节点。")

    def ungroup_selected(self):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        self._push_undo()
        group_ids = {node.group_id for node in nodes if node.group_id}
        for node in self.nodes.values():
            if node.group_id in group_ids:
                node.group_id = ""
                node.update()

    def copy_selected(self):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        selected_ids = {node.node_id for node in nodes}
        edges = [
            edge for edge in self.edges
            if edge.source.node_id in selected_ids and edge.target.node_id in selected_ids
        ]
        self._clipboard_nodes = [
            {
                "nodes": [
                    {
                        "old_id": node.node_id,
                        "path": node.path,
                        "title": node.title,
                        "shape": node.shape_type,
                        "color": node.color,
                        "stroke_color": node.stroke_color,
                        "stroke_width": node.stroke_width,
                        "fill_enabled": node.fill_enabled,
                        "stroke_enabled": node.stroke_enabled,
                        "text_color": node.text_color,
                        "font_size": node.font_size,
                        "font_bold": node.font_bold,
                        "font_italic": node.font_italic,
                        "text_align": node.text_align,
                        "opacity_percent": node.style_opacity,
                        "shadow": node.shadow,
                        "locked": node.locked,
                        "content_preview": node.content_preview,
                        "x": node.pos().x(),
                        "y": node.pos().y(),
                        "width": node._rect.width(),
                        "height": node._rect.height(),
                        "group_id": node.group_id,
                        "layer": node.layer,
                        "rotation": node.rotation_angle,
                    }
                    for node in nodes
                ],
                "edges": [
                    {
                        "source": edge.source.node_id,
                        "target": edge.target.node_id,
                        "relation": edge.relation,
                        "line_style": edge.line_style,
                        "caption": edge.caption,
                        "stroke_width": edge.stroke_width,
                        "manual_points": [[p.x(), p.y()] for p in edge.manual_points],
                    }
                    for edge in edges
                ],
            }
        ]
        self.hint.setText(f"已复制 {len(nodes)} 个节点。")

    def paste(self):
        if not self._clipboard_nodes:
            return
        self._push_undo()
        payload = self._clipboard_nodes[-1]
        id_map = {}
        self.scene.clearSelection()
        for row in payload.get("nodes", []):
            node = GraphNodeItem(
                self,
                uuid.uuid4().hex,
                row.get("path", ""),
                row.get("title", "节点"),
                color=row.get("color", "#f8fafc"),
                shape_type=row.get("shape", "圆角矩形"),
                bundle_mark=self._has_bundle(row.get("path", "")) if row.get("path") else False,
                width=float(row.get("width", 210)),
                height=float(row.get("height", 76)),
                group_id=row.get("group_id", ""),
                layer=int(row.get("layer", 0)),
                rotation=float(row.get("rotation", 0)),
                stroke_color=row.get("stroke_color", "#3b6ea8"),
                stroke_width=float(row.get("stroke_width", 1.0)),
                fill_enabled=bool(row.get("fill_enabled", True)),
                stroke_enabled=bool(row.get("stroke_enabled", True)),
                text_color=row.get("text_color", "#111827"),
                font_size=int(row.get("font_size", 12)),
                font_bold=bool(row.get("font_bold", False)),
                font_italic=bool(row.get("font_italic", False)),
                text_align=row.get("text_align", "居中"),
                opacity_percent=int(row.get("opacity_percent", 100)),
                shadow=bool(row.get("shadow", False)),
                locked=bool(row.get("locked", False)),
                content_preview=bool(row.get("content_preview", False)),
            )
            node.setPos(QPointF(float(row.get("x", 0)) + 32, float(row.get("y", 0)) + 32))
            self.scene.addItem(node)
            self.nodes[node.node_id] = node
            id_map[row.get("old_id")] = node
            node.setSelected(True)
        for row in payload.get("edges", []):
            source = id_map.get(row.get("source"))
            target = id_map.get(row.get("target"))
            if source and target:
                self.create_edge(
                    source,
                    target,
                    row.get("relation", "参考"),
                    row.get("line_style", "实线"),
                    push_undo=False,
                    caption=row.get("caption", ""),
                    stroke_width=float(row.get("stroke_width", 2.0)),
                    manual_points=row.get("manual_points", []),
                )
        self._refresh_layer_panel()

    def align_selected(self, mode: str):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if len(nodes) < 2:
            return
        self._push_undo()
        if mode == "left":
            x = min(node.pos().x() for node in nodes)
            for node in nodes:
                node.setPos(x, node.pos().y())
        elif mode == "center":
            x = sum(node.scene_center().x() for node in nodes) / len(nodes)
            for node in nodes:
                node.setPos(x - node._rect.width() / 2, node.pos().y())
        elif mode == "top":
            y = min(node.pos().y() for node in nodes)
            for node in nodes:
                node.setPos(node.pos().x(), y)

    def distribute_selected(self, mode: str):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if len(nodes) < 3:
            return
        self._push_undo()
        if mode == "horizontal":
            nodes.sort(key=lambda n: n.pos().x())
            left = nodes[0].pos().x()
            right = nodes[-1].pos().x()
            step = (right - left) / (len(nodes) - 1)
            for index, node in enumerate(nodes):
                node.setPos(left + index * step, node.pos().y())
        else:
            nodes.sort(key=lambda n: n.pos().y())
            top = nodes[0].pos().y()
            bottom = nodes[-1].pos().y()
            step = (bottom - top) / (len(nodes) - 1)
            for index, node in enumerate(nodes):
                node.setPos(node.pos().x(), top + index * step)

    def adjust_layer(self, delta: int):
        nodes = [item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)]
        if not nodes:
            return
        self._push_undo()
        for node in nodes:
            node.layer += 10 if delta > 0 else -10
            node.setZValue(node.layer)
        self._refresh_layer_panel()

    def _refresh_layer_panel(self):
        layer_list = getattr(self, "layer_list", None)
        if layer_list is None:
            return
        layer_list.blockSignals(True)
        layer_list.clear()
        nodes = sorted(self.nodes.values(), key=lambda node: (node.layer, node.title), reverse=True)
        for node in nodes:
            text = f"{node.layer:>4}  {node.title}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, node.node_id)
            item.setSelected(node.isSelected())
            layer_list.addItem(item)
        layer_list.blockSignals(False)

    def _select_layer_item(self, item: QListWidgetItem):
        node_id = item.data(Qt.ItemDataRole.UserRole)
        node = self.nodes.get(node_id)
        if node is None:
            return
        self.scene.clearSelection()
        node.setSelected(True)
        self.view.centerOn(node)

    def open_command_panel(self):
        commands = [
            ("选择工具", lambda: self.set_tool("select"), "select cursor"),
            ("连线工具", lambda: self.set_tool("connect"), "connect edge line"),
            ("切断连线工具", lambda: self.set_tool("cut"), "cut edge disconnect"),
            ("快速创建节点", self.open_quick_create_node, "tab create node"),
            ("新增文本", lambda: self._quick_create_shape("文本"), "text label"),
            ("自动布局", self.auto_layout, "layout graph"),
            ("适应内容", self.fit_content, "fit zoom"),
            ("放大", self.zoom_in, "zoom in"),
            ("缩小", self.zoom_out, "zoom out"),
            ("100%", self.reset_zoom, "reset zoom"),
            ("显示/隐藏网格", self.toggle_grid, "grid"),
            ("开启/关闭吸附", self.toggle_snap, "snap"),
            ("批量应用样式", self.apply_batch_style, "style"),
            ("切断选中连线", self.cut_selected_edges, "cut selected edges"),
            ("左对齐", lambda: self.align_selected("left"), "align left"),
            ("顶部对齐", lambda: self.align_selected("top"), "align top"),
            ("横向分布", lambda: self.distribute_selected("horizontal"), "distribute horizontal"),
            ("纵向分布", lambda: self.distribute_selected("vertical"), "distribute vertical"),
            ("组合", self.group_selected, "group"),
            ("取消组合", self.ungroup_selected, "ungroup"),
            ("置顶", lambda: self.adjust_layer(1), "front"),
            ("置底", lambda: self.adjust_layer(-1), "back"),
            ("导出图谱", self.export_image, "export png svg drawio"),
            ("版本历史", self.open_version_history, "history versions"),
            ("保存", self.save, "save"),
        ]
        dialog = SearchableActionDialog("命令面板", commands, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_action:
            dialog.selected_action()

    def open_quick_create_node(self):
        actions = [(shape, lambda s=shape: self._quick_create_shape(s), f"shape {shape}") for shape in NODE_SHAPES]
        actions.extend([
            ("文件处理流模板", lambda: self.add_template("file_flow"), "template file flow"),
            ("输入输出链模板", lambda: self.add_template("io_chain"), "template input output"),
            ("论文结构模板", lambda: self.add_template("paper"), "template paper"),
            ("自定义模板", lambda: self.add_template("custom"), "template custom"),
        ])
        dialog = SearchableActionDialog("快速创建节点", actions, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_action:
            dialog.selected_action()

    def _quick_create_shape(self, shape: str):
        selected = next((item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)), None)
        if selected is not None:
            pos = selected.pos() + QPointF(selected._rect.width() + 140, 0)
            node = self.add_shape_node(shape, self.snap_point(pos))
            self.scene.clearSelection()
            node.setSelected(True)
            self.create_edge(selected, node, "参考", push_undo=False)
            return node
        center = self.view.mapToScene(self.view.viewport().rect().center())
        node = self.add_shape_node(shape, self.snap_point(center))
        node.setSelected(True)
        return node

    def cut_edge(self, edge: GraphEdgeItem):
        if edge is None:
            return
        self._push_undo()
        self._remove_edge(edge)
        self.hint.setText("已切断连线。")

    def cut_selected_edges(self):
        edges = [item for item in self.scene.selectedItems() if isinstance(item, GraphEdgeItem)]
        if not edges:
            self.hint.setText("请选择需要切断的连线。")
            return
        self._push_undo()
        for edge in list(edges):
            self._remove_edge(edge)
        self.hint.setText(f"已切断 {len(edges)} 条连线。")

    def add_edge_control_point(self, edge: GraphEdgeItem, scene_pos: QPointF):
        if edge is None:
            return
        self._push_undo()
        point = self.snap_point(scene_pos) if self.snap_enabled else scene_pos
        if not edge.manual_points:
            edge.manual_points = list(edge._points[1:-1])
        insert_at = len(edge.manual_points)
        best_distance = None
        points = edge._points or [edge.line().p1(), edge.line().p2()]
        for index, (a, b) in enumerate(zip(points, points[1:])):
            distance = self._distance_to_segment(point, a, b)
            if best_distance is None or distance < best_distance:
                best_distance = distance
                insert_at = max(0, index)
        edge.manual_points.insert(min(insert_at, len(edge.manual_points)), point)
        edge.update_position()
        edge.setSelected(True)
        self.hint.setText("已添加连线控制点，可直接拖拽调整。")

    def _distance_to_segment(self, point: QPointF, a: QPointF, b: QPointF):
        dx = b.x() - a.x()
        dy = b.y() - a.y()
        length_sq = dx * dx + dy * dy
        if length_sq <= 0:
            return math.hypot(point.x() - a.x(), point.y() - a.y())
        t = max(0.0, min(1.0, ((point.x() - a.x()) * dx + (point.y() - a.y()) * dy) / length_sq))
        proj = QPointF(a.x() + t * dx, a.y() + t * dy)
        return math.hypot(point.x() - proj.x(), point.y() - proj.y())

    def delete_selected(self):
        items = list(self.scene.selectedItems())
        if not items:
            return
        self._push_undo()
        for item in items:
            if isinstance(item, GraphEdgeItem):
                self._remove_edge(item)
            elif isinstance(item, GraphNodeItem):
                for edge in list(item.edges):
                    self._remove_edge(edge)
                self.nodes.pop(item.node_id, None)
                self.scene.removeItem(item)
        self._refresh_layer_panel()

    def _remove_edge(self, edge):
        if edge in self.edges:
            self.edges.remove(edge)
        if edge in edge.source.edges:
            edge.source.edges.remove(edge)
        if edge in edge.target.edges:
            edge.target.edges.remove(edge)
        self.scene.removeItem(edge.label)
        self.scene.removeItem(edge.caption_label)
        self.scene.removeItem(edge)

    def search_nodes(self, text: str):
        text = (text or "").strip().lower()
        for node in self.nodes.values():
            match = not text or text in node.title.lower() or text in node.path.lower()
            node.setOpacity(1.0 if match else 0.25)
        if text:
            first = next((node for node in self.nodes.values() if node.opacity() == 1.0), None)
            if first:
                self.view.centerOn(first)

    def auto_layout(self):
        if not self.nodes:
            return
        self._push_undo()
        nodes = list(self.nodes.values())
        if not self.edges:
            columns = max(1, int(math.ceil(math.sqrt(len(nodes)))))
            x_gap = 260
            y_gap = 140
            for index, node in enumerate(sorted(nodes, key=lambda n: n.title)):
                row = index // columns
                col = index % columns
                node.setPos(col * x_gap, row * y_gap)
            self.fit_content()
            return

        outgoing = {node.node_id: [] for node in nodes}
        indegree = {node.node_id: 0 for node in nodes}
        for edge in self.edges:
            outgoing[edge.source.node_id].append(edge.target.node_id)
            indegree[edge.target.node_id] = indegree.get(edge.target.node_id, 0) + 1

        levels = {}
        queue = [node_id for node_id, degree in indegree.items() if degree == 0]
        if not queue:
            queue = [nodes[0].node_id]
        for node_id in queue:
            levels[node_id] = 0
        visited = set()
        while queue:
            node_id = queue.pop(0)
            if node_id in visited:
                continue
            visited.add(node_id)
            for target_id in outgoing.get(node_id, []):
                levels[target_id] = max(levels.get(target_id, 0), levels.get(node_id, 0) + 1)
                indegree[target_id] -= 1
                if indegree[target_id] <= 0:
                    queue.append(target_id)
        for node in nodes:
            levels.setdefault(node.node_id, max(levels.values() or [0]) + 1)

        buckets = {}
        for node in nodes:
            buckets.setdefault(levels[node.node_id], []).append(node)
        x_gap = 280
        y_gap = 120
        for level, bucket in sorted(buckets.items()):
            bucket.sort(key=lambda node: node.title)
            total_height = (len(bucket) - 1) * y_gap
            for index, node in enumerate(bucket):
                node.setPos(level * x_gap, index * y_gap - total_height / 2)
        for edge in self.edges:
            edge.manual_points = []
            edge.update_position()
        self.fit_content()

    def add_template(self, template_id: str = None):
        if template_id is None or template_id is False:
            template_id, ok = QInputDialog.getItem(self, "节点模板", "选择模板:", ["文件处理流", "输入输出链", "论文结构", "自定义模板"], 0, False)
            if not ok:
                return
            template_id = {"文件处理流": "file_flow", "输入输出链": "io_chain", "论文结构": "paper", "自定义模板": "custom"}.get(template_id, "file_flow")
        self._push_undo()
        base = self.view.mapToScene(self.view.viewport().rect().center())
        if template_id == "custom":
            raw, ok = QInputDialog.getMultiLineText(
                self,
                "自定义模板",
                "每行一个节点名称，创建后可将文件/文件夹拖到节点上完成绑定：",
                "输入\n处理\n输出",
            )
            if not ok or not raw.strip():
                return
            names = [line.strip() for line in raw.splitlines() if line.strip()]
            spec = [(name, index * 220, 0) for index, name in enumerate(names)]
        elif template_id == "paper":
            spec = [("问题", -220, 0), ("方法", 0, 0), ("结果", 220, 0), ("讨论", 440, 0)]
        elif template_id == "io_chain":
            spec = [("输入", -180, 0), ("处理", 20, 0), ("输出", 220, 0)]
        else:
            spec = [("原始文件", -220, 0), ("清洗", 0, 0), ("分析", 220, 0), ("成果", 440, 0)]
        created = []
        for title, x, y in spec:
            node = GraphNodeItem(self, uuid.uuid4().hex, "", title, color="#f8fafc", shape_type="圆角矩形")
            node.setPos(self.snap_point(QPointF(base.x() + x, base.y() + y)))
            self.scene.addItem(node)
            self.nodes[node.node_id] = node
            created.append(node)
        for a, b in zip(created, created[1:]):
            self.create_edge(a, b, "输出", line_style="实线", push_undo=False)

    def import_drawio_file(self):
        target, _ = QFileDialog.getOpenFileName(
            self,
            "导入图谱文件",
            self.graph_bundle_dir,
            "Draw.io / diagrams.net (*.drawio *.xml *.svg *.png);;All Files (*.*)",
        )
        if not target:
            return
        try:
            data = self._load_drawio(target)
        except Exception as exc:
            self.hint.setText(f"导入失败：{exc}")
            return
        self._push_undo()
        self._load_data(data)
        self.save()
        self.hint.setText(f"已导入图谱：{os.path.basename(target)}")

    def _scene_render_rect(self):
        rect = self.scene.itemsBoundingRect()
        if rect.isNull():
            rect = QRectF(0, 0, 800, 600)
        return rect.adjusted(-40, -40, 40, 40)

    def _png_chunk(self, kind: bytes, payload: bytes):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)
        )

    def _embed_drawio_metadata_into_png(self, target: str, drawio_xml: str):
        try:
            with open(target, "rb") as f:
                data = f.read()
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                return
            payload = b"mxfile\x00\x00" + zlib.compress(drawio_xml.encode("utf-8"))
            metadata_chunk = self._png_chunk(b"zTXt", payload)
            iend = data.rfind(b"IEND")
            if iend <= 8:
                return
            insert_at = iend - 4
            with open(target, "wb") as f:
                f.write(data[:insert_at] + metadata_chunk + data[insert_at:])
        except Exception:
            pass

    def _export_png_with_metadata(self, target: str, drawio_xml: str):
        rect = self._scene_render_rect()
        image = QImage(max(1, int(rect.width())), max(1, int(rect.height())), QImage.Format.Format_ARGB32)
        image.fill(QColor("#ffffff"))
        painter = QPainter(image)
        self.scene.render(painter, QRectF(image.rect()), rect)
        painter.end()
        image.save(target)
        self._embed_drawio_metadata_into_png(target, drawio_xml)

    def _inject_svg_metadata(self, svg_text: str, drawio_xml: str):
        marker = "<svg"
        index = svg_text.find(marker)
        if index < 0:
            return svg_text
        end = svg_text.find(">", index)
        if end < 0:
            return svg_text
        attrs = (
            f' content="{escape(drawio_xml, quote=True)}"'
            ' data-openlm-format="drawio-svg"'
            ' data-openlm-compatible="diagrams.net"'
        )
        return svg_text[:end] + attrs + svg_text[end:]

    def _export_svg_with_metadata(self, target: str, drawio_xml: str):
        rect = self._scene_render_rect()
        try:
            from PySide6.QtSvg import QSvgGenerator

            generator = QSvgGenerator()
            generator.setFileName(target)
            generator.setSize(QSize(max(1, int(rect.width())), max(1, int(rect.height()))))
            generator.setViewBox(QRectF(0, 0, rect.width(), rect.height()))
            generator.setTitle("Open资料助手项目图谱")
            generator.setDescription("Embedded diagrams.net compatible mxfile metadata.")
            painter = QPainter(generator)
            self.scene.render(painter, QRectF(0, 0, rect.width(), rect.height()), rect)
            painter.end()
            with open(target, "r", encoding="utf-8", errors="ignore") as f:
                svg_text = f.read()
            with open(target, "w", encoding="utf-8") as f:
                f.write(self._inject_svg_metadata(svg_text, drawio_xml))
            return
        except Exception:
            pass

        rows = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(rect.width())}" height="{int(rect.height())}" '
            f'viewBox="{rect.left()} {rect.top()} {rect.width()} {rect.height()}" '
            f'content="{escape(drawio_xml, quote=True)}" data-openlm-format="drawio-svg">',
            '<rect width="100%" height="100%" fill="#ffffff"/>',
        ]
        for node in self.nodes.values():
            bounds = node.sceneBoundingRect()
            rows.append(
                f'<rect x="{bounds.left():.2f}" y="{bounds.top():.2f}" width="{bounds.width():.2f}" height="{bounds.height():.2f}" '
                f'fill="{escape(node.color)}" stroke="{escape(node.stroke_color)}" rx="6"/>'
            )
            rows.append(
                f'<text x="{bounds.center().x():.2f}" y="{bounds.center().y():.2f}" text-anchor="middle" '
                f'dominant-baseline="middle" font-size="{node.font_size}" fill="{escape(node.text_color)}">{escape(node.title)}</text>'
            )
        rows.append("</svg>")
        with open(target, "w", encoding="utf-8") as f:
            f.write("\n".join(rows))

    def export_graph_file(self, target: str):
        if not target:
            return
        data = self._serialize()
        drawio_xml = self._data_to_drawio_xml(data)
        suffix = os.path.splitext(target)[1].lower()
        if suffix in (".drawio", ".xml"):
            with open(target, "w", encoding="utf-8") as f:
                f.write(drawio_xml)
        elif suffix == ".svg":
            self._export_svg_with_metadata(target, drawio_xml)
        else:
            if not suffix:
                target += ".png"
            self._export_png_with_metadata(target, drawio_xml)
        self.hint.setText(f"已导出图谱：{os.path.basename(target)}")

    def export_image(self):
        default_export = os.path.join(self.graph_bundle_dir, f"{self.graph_stem}.png")
        target, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出图谱",
            default_export,
            "PNG Images (*.png);;SVG Images (*.svg);;Draw.io XML (*.drawio)",
        )
        if not target:
            return
        if not os.path.splitext(target)[1]:
            if "SVG" in selected_filter:
                target += ".svg"
            elif "Draw.io" in selected_filter:
                target += ".drawio"
            else:
                target += ".png"
        self.export_graph_file(target)

    def preview_node(self, node: GraphNodeItem):
        if os.path.isfile(node.path):
            dialog = PreviewDialog(node.path, self)
            dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            dialog.show()

    def _sync_property_panel(self):
        if self._syncing_group:
            return
        self._syncing_panel = True
        try:
            node = next((item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)), None)
            edge = next((item for item in self.scene.selectedItems() if isinstance(item, GraphEdgeItem)), None)
            if node is not None and node.group_id:
                self._syncing_group = True
                for other in self.nodes.values():
                    if other.group_id == node.group_id:
                        other.setSelected(True)
                self._syncing_group = False
            if node is not None:
                self.node_name_edit.setText(node.title)
                self.node_shape_combo.setCurrentText(node.shape_type)
                self.node_color_button.setProperty("selectedColor", node.color)
                self.node_color_button.setStyleSheet(f"QPushButton {{ background: {node.color}; }}")
                self.stroke_color_button.setProperty("selectedColor", node.stroke_color)
                self.stroke_color_button.setStyleSheet(f"QPushButton {{ background: {node.stroke_color}; }}")
                self.text_color_button.setProperty("selectedColor", node.text_color)
                self.text_color_button.setStyleSheet(f"QPushButton {{ background: {node.text_color}; }}")
                self.fill_check.setChecked(node.fill_enabled)
                self.stroke_check.setChecked(node.stroke_enabled)
                self.line_width_spin.setValue(node.stroke_width)
                self.opacity_spin.setValue(node.style_opacity)
                self.shadow_check.setChecked(node.shadow)
                self.font_size_spin.setValue(node.font_size)
                self.font_bold_check.setChecked(node.font_bold)
                self.font_italic_check.setChecked(node.font_italic)
                self.text_align_combo.setCurrentText(node.text_align)
                self.width_spin.setValue(node._rect.width())
                self.height_spin.setValue(node._rect.height())
                self.x_spin.setValue(node.pos().x())
                self.y_spin.setValue(node.pos().y())
                self.angle_spin.setValue(node.rotation_angle)
                self.lock_check.setChecked(node.locked)
                self.node_path_label.setText(node.path or "-")
                binding = self._binding_metadata_for_path(node.path)
                self.binding_kind_label.setText(binding.get("kind") or "-")
                self.binding_absolute_label.setText(binding.get("path") or "-")
                self.binding_relative_label.setText(binding.get("relative_path") or "-")
                self.binding_link_label.setText(binding.get("link") or "-")
            else:
                for label in (
                    getattr(self, "binding_kind_label", None),
                    getattr(self, "binding_absolute_label", None),
                    getattr(self, "binding_relative_label", None),
                    getattr(self, "binding_link_label", None),
                ):
                    if label is not None:
                        label.setText("-")
            if edge is not None:
                self.relation_combo.setCurrentText(edge.relation)
                self.line_style_combo.setCurrentText(edge.line_style)
                self.line_width_spin.setValue(edge.stroke_width)
                self.edge_caption_edit.setText(edge.caption)
            self._refresh_layer_panel()
            self._undo_capture_armed = False
            self._live_undo_armed = False
        finally:
            self._syncing_panel = False

    def _bundle_payload_html(self, record) -> str:
        field_names = {}
        try:
            definition = self.metadata_service.get_bundle_type_definition(record.bundle_type) if self.metadata_service else None
            for field in (definition or {}).get("fields", []):
                key = field.get("field_key") or field.get("key") or ""
                name = field.get("field_name") or field.get("name") or key
                if key:
                    field_names[key] = name
        except Exception:
            field_names = {}
        rows = [
            "<div style='font-size:13px; font-weight:600; color:#111827;'>结构化包信息</div>",
            f"<div style='margin:6px 0;color:#4b5563;'>类型：{escape(record.bundle_type or '未设置')}</div>",
        ]
        for key, value in (record.bundle_payload or {}).items():
            if value in ("", None, [], {}):
                continue
            display_name = field_names.get(key, key)
            if isinstance(value, dict):
                display_name = value.get("field_name") or value.get("name") or display_name
                value = value.get("value", value)
            rows.append(
                "<div style='margin-top:5px;'>"
                f"<span style='color:#6b7280;'>{escape(str(display_name))}</span>："
                f"<span style='color:#111827;'>{escape(str(value))}</span>"
                "</div>"
            )
        if len(rows) == 2:
            rows.append("<div style='color:#9ca3af;'>暂无已填写字段</div>")
        return "".join(rows)

    def show_bundle_popup(self):
        node = next((item for item in self.scene.selectedItems() if isinstance(item, GraphNodeItem)), None)
        if node is None:
            return
        record = self._bundle_record(node.path)
        if not record or not record.bundle_enabled:
            return
        self.hide_bundle_popup()
        popup = QFrame(None, Qt.WindowType.ToolTip)
        popup.setObjectName("graphBundleSpacePopup")
        popup.setStyleSheet(
            "#graphBundleSpacePopup { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; }"
            "QLabel { padding: 10px; }"
        )
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setMinimumWidth(280)
        label.setMaximumWidth(420)
        label.setText(self._bundle_payload_html(record))
        layout.addWidget(label)
        popup.adjustSize()
        anchor = self.view.mapToGlobal(self.view.mapFromScene(node.sceneBoundingRect().bottomRight()))
        popup.move(anchor + QPoint(12, 8))
        popup.show()
        self._bundle_popup = popup

    def hide_bundle_popup(self):
        if self._bundle_popup is not None:
            self._bundle_popup.close()
            self._bundle_popup.deleteLater()
            self._bundle_popup = None

    def _node_to_dict(self, node: GraphNodeItem):
        return {
            "id": node.node_id,
            "path": node.path,
            "title": node.title,
            "shape": node.shape_type,
            "color": node.color,
            "stroke_color": node.stroke_color,
            "stroke_width": node.stroke_width,
            "fill_enabled": node.fill_enabled,
            "stroke_enabled": node.stroke_enabled,
            "text_color": node.text_color,
            "font_size": node.font_size,
            "font_bold": node.font_bold,
            "font_italic": node.font_italic,
            "text_align": node.text_align,
            "opacity_percent": node.style_opacity,
            "shadow": node.shadow,
            "locked": node.locked,
            "content_preview": node.content_preview,
            "x": node.pos().x(),
            "y": node.pos().y(),
            "width": node._rect.width(),
            "height": node._rect.height(),
            "group_id": node.group_id,
            "layer": node.layer,
            "rotation": node.rotation_angle,
        }

    def _edge_to_dict(self, edge: GraphEdgeItem):
        return {
            "source": edge.source.node_id,
            "target": edge.target.node_id,
            "relation": edge.relation,
            "line_style": edge.line_style,
            "caption": edge.caption,
            "stroke_width": edge.stroke_width,
            "manual_points": [[p.x(), p.y()] for p in edge.manual_points],
        }

    def _serialize_scene(self):
        return {
            "nodes": [self._node_to_dict(node) for node in self.nodes.values()],
            "edges": [self._edge_to_dict(edge) for edge in self.edges],
        }

    def _serialize(self):
        self._capture_current_page()
        return {
            "format": "open_localmanager_graph",
            "schema_version": GRAPH_SCHEMA_VERSION,
            "version": GRAPH_SCHEMA_VERSION,
            "relation_types": self.relation_types,
            "current_page": self.current_page_index,
            "pages": self.pages,
        }

    def _shape_to_drawio_style(self, row: dict):
        shape = row.get("shape", "圆角矩形")
        fill = row.get("color", "#f8fafc") if row.get("fill_enabled", True) else "none"
        stroke = row.get("stroke_color", "#3b6ea8") if row.get("stroke_enabled", True) else "none"
        font_style = 0
        if row.get("font_bold", False):
            font_style |= 1
        if row.get("font_italic", False):
            font_style |= 2
        align_map = {"左对齐": "left", "居中": "center", "右对齐": "right"}
        base = [
            "whiteSpace=wrap",
            "html=1",
            f"fillColor={fill}",
            f"strokeColor={stroke}",
            f"strokeWidth={row.get('stroke_width', 1.0)}",
            f"fontColor={row.get('text_color', '#111827')}",
            f"fontSize={row.get('font_size', 12)}",
            f"fontStyle={font_style}",
            f"align={align_map.get(row.get('text_align', '居中'), 'center')}",
            "verticalAlign=middle",
            f"opacity={row.get('opacity_percent', 100)}",
        ]
        if shape == "文本":
            base = [
                DRAWIO_SHAPE_STYLE_MAP["文本"],
                f"fontColor={row.get('text_color', '#111827')}",
                f"fontSize={row.get('font_size', 12)}",
                f"fontStyle={font_style}",
                f"align={align_map.get(row.get('text_align', '居中'), 'center')}",
                "verticalAlign=middle",
            ]
        else:
            base.append(DRAWIO_SHAPE_STYLE_MAP.get(shape, DRAWIO_SHAPE_STYLE_MAP["矩形"]))
        if shape == "图片":
            image_link = self._path_to_drawio_link(row.get("path", "")) if row.get("path") else ""
            if image_link:
                base.append(f"image={image_link}")
        if row.get("shadow", False):
            base.append("shadow=1")
        if row.get("rotation"):
            base.append(f"rotation={row.get('rotation')}")
        return ";".join(base) + ";"

    def _edge_to_drawio_style(self, row: dict):
        color = self._edge_color(row.get("relation", "参考"))
        dash = ""
        if row.get("line_style") == "虚线":
            dash = "dashed=1;dashPattern=8 8;"
        elif row.get("line_style") == "点线":
            dash = "dashed=1;dashPattern=1 4;"
        elif row.get("line_style") == "点划线":
            dash = "dashed=1;dashPattern=8 4 1 4;"
        return (
            "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;"
            f"html=1;endArrow=block;strokeColor={color};strokeWidth={row.get('stroke_width', 2.0)};{dash}"
        )

    def _binding_metadata_for_path(self, path: str):
        if not path:
            return {
                "path": "",
                "relative_path": "",
                "link": "",
                "tooltip": "",
                "kind": "",
                "name": "",
            }
        absolute = os.path.abspath(path)
        relative = self._project_relative_path(absolute)
        kind = "folder" if os.path.isdir(absolute) else "file"
        link = self._path_to_drawio_link(absolute)
        return {
            "path": absolute,
            "relative_path": relative,
            "link": link,
            "tooltip": absolute,
            "kind": kind,
            "name": self._display_name(absolute),
        }

    def _drawio_binding_attrs(self, row: dict):
        binding = self._binding_metadata_for_path(row.get("path", ""))
        if not binding["path"]:
            return {}
        attrs = {
            "openlm_path": binding["path"],
            "openlm_link_kind": binding["kind"],
            "openlm_bound_name": binding["name"],
            "openlm_binding": json.dumps(binding, ensure_ascii=False, separators=(",", ":")),
            "link": binding["link"],
            "tooltip": binding["tooltip"],
        }
        if binding["relative_path"]:
            attrs["openlm_relative_path"] = binding["relative_path"]
        return attrs

    def _path_to_drawio_link(self, path: str):
        if not path:
            return ""
        path = os.path.abspath(path)
        if path.startswith("\\\\"):
            unc = path.lstrip("\\").replace("\\", "/")
            return "file://" + urllib.parse.quote(unc, safe="/:")
        return "file:///" + urllib.parse.quote(path.replace("\\", "/"), safe="/:")

    def _path_from_drawio_link(self, link: str):
        if not link:
            return ""
        link = unescape(str(link)).strip()
        if len(link) >= 2 and link[1] == ":":
            return os.path.abspath(link)
        parsed = urllib.parse.urlparse(link)
        scheme = parsed.scheme.lower()
        if not scheme:
            return self._resolve_project_relative_path(link)
        if scheme in ("openlm-relative", "project"):
            relative = (parsed.netloc + parsed.path).lstrip("/")
            return self._resolve_project_relative_path(relative)
        if scheme != "file":
            return ""
        path = urllib.parse.unquote(parsed.path or "")
        if parsed.netloc:
            return "\\\\" + parsed.netloc + path.replace("/", "\\")
        if len(path) >= 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        return path.replace("/", "\\")

    def _project_relative_path(self, path: str):
        if not path:
            return ""
        try:
            root = os.path.abspath(self.project_root)
            target = os.path.abspath(path)
            relative = os.path.relpath(target, root)
        except Exception:
            return ""
        if relative.startswith("..") or os.path.isabs(relative):
            return ""
        return relative.replace("\\", "/")

    def _resolve_project_relative_path(self, path: str):
        if not path:
            return ""
        path = urllib.parse.unquote(unescape(str(path))).replace("/", os.sep)
        if len(path) >= 2 and path[1] == ":":
            return os.path.abspath(path)
        if os.path.isabs(path):
            return os.path.abspath(path)
        return os.path.abspath(os.path.join(self.project_root, path))

    def _page_to_mx_model(self, page: dict):
        model = ET.Element(
            "mxGraphModel",
            {
                "dx": "1200",
                "dy": "800",
                "grid": "1",
                "gridSize": str(GRID_SIZE),
                "guides": "1",
                "tooltips": "1",
                "connect": "1",
                "arrows": "1",
                "fold": "1",
                "page": "1",
                "pageScale": "1",
                "pageWidth": "1169",
                "pageHeight": "827",
                "math": "0",
                "shadow": "0",
            },
        )
        root = ET.SubElement(model, "root")
        ET.SubElement(root, "mxCell", {"id": "0"})
        ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})
        nodes = page.get("nodes", [])
        node_lookup = {row.get("id"): row for row in nodes if row.get("id")}
        container_ids = {row.get("id") for row in nodes if row.get("shape") == "容器" and row.get("id")}
        for row in nodes:
            parent_id = row.get("group_id") if row.get("group_id") in container_ids else "1"
            parent_row = node_lookup.get(parent_id) if parent_id != "1" else None
            x = self._float(row.get("x", 0), 0)
            y = self._float(row.get("y", 0), 0)
            if parent_row:
                x -= self._float(parent_row.get("x", 0), 0)
                y -= self._float(parent_row.get("y", 0), 0)
            attrs = {
                "id": row.get("id") or uuid.uuid4().hex,
                "value": row.get("title", ""),
                "style": self._shape_to_drawio_style(row),
                "vertex": "1",
                "parent": parent_id,
                "connectable": "1",
                "openlm_shape": row.get("shape", "圆角矩形"),
                "openlm_group_id": row.get("group_id", ""),
                "openlm_data": json.dumps(row, ensure_ascii=False, separators=(",", ":")),
            }
            attrs.update(self._drawio_binding_attrs(row))
            cell = ET.SubElement(root, "mxCell", attrs)
            geo = ET.SubElement(
                cell,
                "mxGeometry",
                {
                    "x": str(x),
                    "y": str(y),
                    "width": str(row.get("width", 210)),
                    "height": str(row.get("height", 76)),
                    "as": "geometry",
                },
            )
            if row.get("rotation"):
                geo.set("rotation", str(row.get("rotation")))
        for index, row in enumerate(page.get("edges", []), start=1):
            edge_id = row.get("id") or f"edge_{index}_{uuid.uuid4().hex[:8]}"
            attrs = {
                "id": edge_id,
                "value": row.get("caption") or row.get("relation", ""),
                "style": self._edge_to_drawio_style(row),
                "edge": "1",
                "parent": "1",
                "source": row.get("source", ""),
                "target": row.get("target", ""),
                "openlm_relation": row.get("relation", "参考"),
                "openlm_caption": row.get("caption", ""),
                "openlm_line_style": row.get("line_style", "实线"),
                "openlm_data": json.dumps(row, ensure_ascii=False, separators=(",", ":")),
            }
            cell = ET.SubElement(root, "mxCell", attrs)
            geo = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
            points = row.get("manual_points", [])
            if points:
                array = ET.SubElement(geo, "Array", {"as": "points"})
                for point in points:
                    if len(point) >= 2:
                        ET.SubElement(array, "mxPoint", {"x": str(point[0]), "y": str(point[1])})
        return model

    def _data_to_drawio_xml(self, data: dict):
        mxfile = ET.Element(
            "mxfile",
            {
                "host": "OpenLocalManager",
                "modified": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "agent": "Open资料助手",
                "version": "0.3.21",
                "type": "device",
                "openlm_relation_types": json.dumps(data.get("relation_types", {}), ensure_ascii=False, separators=(",", ":")),
                "openlm_current_page": str(data.get("current_page", 0)),
            },
        )
        pages = data.get("pages") or [self._default_page()]
        for index, page in enumerate(pages):
            diagram = ET.SubElement(
                mxfile,
                "diagram",
                {
                    "id": page.get("id") or uuid.uuid4().hex,
                    "name": page.get("name") or f"第 {index + 1} 页",
                },
            )
            diagram.append(self._page_to_mx_model(page))
        try:
            ET.indent(mxfile, space="  ")
        except Exception:
            pass
        return ET.tostring(mxfile, encoding="utf-8", xml_declaration=True).decode("utf-8")

    def _save_drawio(self, data: dict):
        with open(self.drawio_path, "w", encoding="utf-8") as f:
            f.write(self._data_to_drawio_xml(data))

    def save(self):
        data = self._serialize()
        os.makedirs(self.graph_bundle_dir, exist_ok=True)
        os.makedirs(self.version_dir, exist_ok=True)
        with open(self.storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        self._save_drawio(data)
        self._save_version_snapshot(data)
        if getattr(self, "_loaded_from_legacy_paths", False):
            self.hint.setText("图谱已保存至「图谱」文件夹（已从旧位置迁移）。.drawio 与 .graph.json 互为备份。")
            self._loaded_from_legacy_paths = False
        else:
            self.hint.setText("图谱已保存至项目「图谱」文件夹（.drawio 与 .graph.json）。")
        self._refresh_graph_identity_banner()

    def _save_version_snapshot(self, data: dict):
        target = os.path.join(self.version_dir, time.strftime("%Y%m%d_%H%M%S") + ".json")
        try:
            with open(target, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            versions = sorted(
                [os.path.join(self.version_dir, name) for name in os.listdir(self.version_dir) if name.endswith(".json")]
            )
            for old in versions[:-20]:
                os.remove(old)
        except Exception:
            pass

    def open_version_history(self):
        versions = sorted([name for name in os.listdir(self.version_dir) if name.endswith(".json")], reverse=True)
        if not versions:
            self.hint.setText("暂无版本历史。")
            return
        selected, ok = QInputDialog.getItem(self, "版本历史", "选择要恢复的版本:", versions, 0, False)
        if not ok or not selected:
            return
        self._push_undo()
        with open(os.path.join(self.version_dir, selected), "r", encoding="utf-8") as f:
            self._load_data(json.load(f))
        self.hint.setText(f"已恢复版本：{selected}")

    def closeEvent(self, event):
        self.hide_bundle_popup()
        self.save()
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.set_tool("select")
            event.accept()
            return
        super().keyPressEvent(event)

    def _clear_scene(self):
        for edge in list(self.edges):
            self._remove_edge(edge)
        for node in list(self.nodes.values()):
            self.scene.removeItem(node)
        self.nodes.clear()
        self.edges.clear()

    def _float(self, value, default=0.0):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _style_value(self, style: str, key: str, default=""):
        prefix = f"{key}="
        for part in (style or "").split(";"):
            if part.startswith(prefix):
                return part[len(prefix):]
        return default

    def _shape_from_drawio_style(self, style: str):
        style = style or ""
        shape = self._style_value(style, "shape", "")
        normalized_shape = shape.lower()
        normalized_style = style.lower()
        if normalized_shape in (
            "parallelogram",
            "mxgraph.basic.parallelogram",
            "mxgraph.basic.trapezoid",
            "trapezoid",
            "mxgraph.flowchart.data",
            "mxgraph.flowchart.manual_input",
            "mxgraph.flowchart.manual_operation",
            "mxgraph.flowchart.display",
        ):
            return "平行四边形"
        if normalized_shape in (
            "cylinder",
            "cylinder3d",
            "mxgraph.basic.cylinder",
            "mxgraph.flowchart.database",
            "mxgraph.flowchart.stored_data",
            "mxgraph.flowchart.direct_data",
            "mxgraph.flowchart.sequential_data",
        ):
            return "圆柱"
        if normalized_shape in (
            "document",
            "mxgraph.flowchart.document",
            "mxgraph.flowchart.multiple_documents",
            "mxgraph.basic.note",
            "mxgraph.flowchart.paper_tape",
        ):
            return "文档"
        if normalized_shape in ("cloud", "mxgraph.basic.cloud", "mxgraph.basic.cloud_rect"):
            return "云"
        if normalized_shape in ("hexagon", "mxgraph.basic.hexagon", "mxgraph.flowchart.preparation"):
            return "六边形"
        if normalized_shape in ("umlactor", "actor", "mxgraph.basic.user", "mxgraph.uml.actor", "mxgraph.ios7.icons.user"):
            return "人形"
        if normalized_shape in ("image", "mxgraph.basic.image"):
            return "图片"
        if normalized_shape in (
            "process",
            "mxgraph.flowchart.process",
            "mxgraph.flowchart.predefined_process",
            "mxgraph.flowchart.internal_storage",
            "mxgraph.basic.rect",
            "mxgraph.basic.rectangle",
            "mxgraph.basic.cube",
            "cube",
            "mxgraph.basic.step",
            "mxgraph.basic.cross",
            "mxgraph.basic.plus",
            "mxgraph.uml.class",
        ):
            return "矩形"
        if normalized_shape in ("mxgraph.flowchart.decision", "mxgraph.bpmn.gateway", "mxgraph.basic.diamond"):
            return "菱形"
        if normalized_shape in (
            "mxgraph.flowchart.terminator",
            "mxgraph.flowchart.delay",
            "mxgraph.bpmn.task",
            "mxgraph.basic.rounded_rect",
            "mxgraph.basic.roundedrect",
        ):
            return "圆角矩形"
        if normalized_shape.startswith(DRAWIO_LIBRARY_PREFIXES_AS_IMAGE):
            return "图片"
        if "shape=mxgraph.bpmn.event" in normalized_style:
            return "椭圆"
        if "shape=mxgraph.bpmn.gateway" in normalized_style or "gateway" in normalized_style:
            return "菱形"
        if "ellipse" in normalized_style or "shape=mxgraph.basic.ellipse" in normalized_style:
            return "云" if "shape=cloud" in normalized_style else "椭圆"
        if "rhombus" in normalized_style or "decision" in normalized_style or "gateway" in normalized_style:
            return "菱形"
        if "swimlane" in normalized_style:
            return "泳道"
        if "triangle" in normalized_style:
            return "三角形"
        if "text" in normalized_style:
            return "文本"
        if "container=1" in normalized_style:
            return "容器"
        if "rounded=1" in normalized_style:
            return "圆角矩形"
        return "矩形"

    def _line_style_from_drawio(self, style: str):
        if "dashPattern=1 4" in (style or ""):
            return "点线"
        if "dashPattern=8 4 1 4" in (style or ""):
            return "点划线"
        if "dashed=1" in (style or ""):
            return "虚线"
        return "实线"

    def _xml_local_name(self, tag: str):
        return (tag or "").rsplit("}", 1)[-1]

    def _xml_fragment_from_text(self, text: str):
        if not text:
            return ""
        value = text.strip()
        if value.startswith("data:") and "," in value:
            value = value.split(",", 1)[1].strip()
        markers = ["<?xml", "<mxfile", "<mxGraphModel"]
        positions = [value.find(marker) for marker in markers if value.find(marker) >= 0]
        if not positions:
            return ""
        return value[min(positions):].strip()

    def _decode_drawio_embedded_text(self, text: str):
        if not text:
            return None
        seen = set()
        candidates = []

        def add_candidate(value):
            if value is None:
                return
            value = str(value).strip()
            if value and value not in seen:
                seen.add(value)
                candidates.append(value)

        add_candidate(text)
        add_candidate(unescape(text))
        add_candidate(urllib.parse.unquote(unescape(text)))
        index = 0
        while index < len(candidates):
            candidate = candidates[index]
            index += 1
            fragment = self._xml_fragment_from_text(candidate)
            if fragment:
                try:
                    return ET.fromstring(fragment)
                except ET.ParseError:
                    pass
            try:
                raw = base64.b64decode(candidate, validate=False)
            except Exception:
                raw = b""
            for wbits in (-15, zlib.MAX_WBITS):
                if not raw:
                    continue
                try:
                    decoded = zlib.decompress(raw, wbits).decode("utf-8")
                except Exception:
                    continue
                add_candidate(decoded)
                add_candidate(urllib.parse.unquote(decoded))
        return None

    def _decode_bytes_text(self, data: bytes):
        for encoding in ("utf-8", "latin-1"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="ignore")

    def _root_from_drawio_file(self, path: str):
        suffix = os.path.splitext(path)[1].lower()
        if suffix == ".png":
            root = self._root_from_png_metadata(path)
            if root is None:
                raise ValueError("PNG 中未找到 draw.io metadata。")
            return root
        if suffix == ".svg":
            root = self._root_from_svg_metadata(path)
            if root is None:
                raise ValueError("SVG 中未找到 draw.io content。")
            return root
        return ET.parse(path).getroot()

    def _root_from_svg_metadata(self, path: str):
        tree = ET.parse(path)
        svg_root = tree.getroot()
        if self._xml_local_name(svg_root.tag) in ("mxfile", "mxGraphModel"):
            return svg_root
        attr_values = [
            svg_root.get("content", ""),
            svg_root.get("mxfile", ""),
            svg_root.get("{https://www.diagrams.net}content", ""),
        ]
        for value in attr_values:
            root = self._decode_drawio_embedded_text(value)
            if root is not None:
                return root
        for element in svg_root.iter():
            local_name = self._xml_local_name(element.tag)
            if local_name in ("mxfile", "mxGraphModel"):
                return element
            root = self._decode_drawio_embedded_text(element.text or "")
            if root is not None:
                return root
            for value in element.attrib.values():
                root = self._decode_drawio_embedded_text(value)
                if root is not None:
                    return root
        return None

    def _root_from_png_metadata(self, path: str):
        with open(path, "rb") as f:
            data = f.read()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        offset = 8
        while offset + 12 <= len(data):
            length = struct.unpack(">I", data[offset:offset + 4])[0]
            kind = data[offset + 4:offset + 8]
            chunk = data[offset + 8:offset + 8 + length]
            offset += 12 + length
            metadata_text = ""
            if kind == b"tEXt" and b"\x00" in chunk:
                _keyword, metadata = chunk.split(b"\x00", 1)
                metadata_text = self._decode_bytes_text(metadata)
            elif kind == b"zTXt" and b"\x00" in chunk:
                _keyword, rest = chunk.split(b"\x00", 1)
                if rest[:1] == b"\x00":
                    try:
                        metadata_text = self._decode_bytes_text(zlib.decompress(rest[1:]))
                    except Exception:
                        metadata_text = ""
            elif kind == b"iTXt" and b"\x00" in chunk:
                keyword_end = chunk.find(b"\x00")
                if keyword_end >= 0 and keyword_end + 2 < len(chunk):
                    compression_flag = chunk[keyword_end + 1]
                    cursor = keyword_end + 3
                    language_end = chunk.find(b"\x00", cursor)
                    translated_end = chunk.find(b"\x00", language_end + 1) if language_end >= 0 else -1
                    if translated_end >= 0:
                        text_bytes = chunk[translated_end + 1:]
                        if compression_flag:
                            try:
                                text_bytes = zlib.decompress(text_bytes)
                            except Exception:
                                text_bytes = b""
                        metadata_text = self._decode_bytes_text(text_bytes)
            root = self._decode_drawio_embedded_text(metadata_text)
            if root is not None:
                return root
        return None

    def _diagram_model_from_element(self, diagram):
        model = diagram.find("mxGraphModel")
        if model is not None:
            return model
        text = (diagram.text or "").strip()
        if not text:
            return None
        if text.startswith("<mxGraphModel"):
            return ET.fromstring(text)
        try:
            raw = base64.b64decode(text)
            xml = zlib.decompress(raw, -15).decode("utf-8")
            xml = urllib.parse.unquote(xml)
            return ET.fromstring(xml)
        except Exception:
            return None

    def _parse_mxgraph_model(self, model, name: str, page_id: str):
        page = {"id": page_id or uuid.uuid4().hex, "name": name or "画布页", "nodes": [], "edges": []}
        if model is None:
            return page
        root = model.find("root")
        if root is None:
            return page
        for cell in root.findall("mxCell"):
            if cell.get("vertex") != "1":
                continue
            payload = {}
            raw_payload = cell.get("openlm_data", "")
            if raw_payload:
                try:
                    payload = json.loads(raw_payload)
                except Exception:
                    payload = {}
            if not isinstance(payload, dict):
                payload = {}
            style = cell.get("style", "")
            geo = cell.find("mxGeometry")
            row = dict(payload)
            parent_id = cell.get("parent", "")
            linked_path = self._path_from_drawio_link(cell.get("link", "")) or self._path_from_drawio_link(self._style_value(style, "image", ""))
            binding_payload = {}
            raw_binding = cell.get("openlm_binding", "")
            if raw_binding:
                try:
                    binding_payload = json.loads(raw_binding)
                except Exception:
                    binding_payload = {}
            if not isinstance(binding_payload, dict):
                binding_payload = {}
            relative_path = cell.get("openlm_relative_path") or binding_payload.get("relative_path", "") or row.get("openlm_relative_path", "")
            resolved_relative_path = self._resolve_project_relative_path(relative_path) if relative_path else ""
            explicit_path = cell.get("openlm_path") or binding_payload.get("path", "") or row.get("path", "")
            if resolved_relative_path and (not explicit_path or not os.path.exists(explicit_path)):
                explicit_path = resolved_relative_path
            row["id"] = cell.get("id") or row.get("id") or uuid.uuid4().hex
            row["title"] = cell.get("value") or row.get("title") or "节点"
            row["path"] = explicit_path or linked_path
            row["shape"] = cell.get("openlm_shape", row.get("shape") or self._shape_from_drawio_style(style))
            row["group_id"] = cell.get("openlm_group_id") or row.get("group_id", "") or (parent_id if parent_id not in ("", "0", "1") else "")
            row["_mx_parent"] = parent_id
            row.setdefault("color", self._style_value(style, "fillColor", "#f8fafc"))
            row.setdefault("stroke_color", self._style_value(style, "strokeColor", "#3b6ea8"))
            row.setdefault("stroke_width", self._float(self._style_value(style, "strokeWidth", row.get("stroke_width", 1.0)), 1.0))
            row.setdefault("fill_enabled", row.get("color") != "none")
            row.setdefault("stroke_enabled", row.get("stroke_color") != "none")
            row.setdefault("text_color", self._style_value(style, "fontColor", "#111827"))
            row.setdefault("font_size", int(self._float(self._style_value(style, "fontSize", row.get("font_size", 12)), 12)))
            font_style = int(self._float(self._style_value(style, "fontStyle", 0), 0))
            row.setdefault("font_bold", bool(font_style & 1))
            row.setdefault("font_italic", bool(font_style & 2))
            align = self._style_value(style, "align", "")
            row.setdefault("text_align", {"left": "左对齐", "center": "居中", "right": "右对齐"}.get(align, "居中"))
            row.setdefault("opacity_percent", int(self._float(self._style_value(style, "opacity", row.get("opacity_percent", 100)), 100)))
            row.setdefault("shadow", "shadow=1" in style)
            row.setdefault("locked", False)
            row.setdefault("content_preview", row.get("shape") == "图片")
            row.setdefault("layer", 0)
            row.setdefault("rotation", self._float(self._style_value(style, "rotation", 0), 0))
            if geo is not None:
                row["x"] = self._float(geo.get("x"), self._float(row.get("x"), 0))
                row["y"] = self._float(geo.get("y"), self._float(row.get("y"), 0))
                row["width"] = self._float(geo.get("width"), self._float(row.get("width"), 210))
                row["height"] = self._float(geo.get("height"), self._float(row.get("height"), 76))
                row["rotation"] = self._float(geo.get("rotation"), self._float(row.get("rotation"), 0))
            else:
                row.setdefault("x", 0)
                row.setdefault("y", 0)
                row.setdefault("width", 210)
                row.setdefault("height", 76)
            page["nodes"].append(row)
        node_by_id = {row.get("id"): row for row in page["nodes"] if row.get("id")}

        def resolve_relative_position(row, seen=None):
            seen = seen or set()
            row_id = row.get("id")
            if row.get("_mx_resolved") or row_id in seen:
                return
            seen.add(row_id)
            parent_id = row.get("_mx_parent")
            group_id = row.get("group_id")
            if parent_id and parent_id == group_id and parent_id in node_by_id:
                parent = node_by_id[parent_id]
                resolve_relative_position(parent, seen)
                row["x"] = self._float(row.get("x"), 0) + self._float(parent.get("x"), 0)
                row["y"] = self._float(row.get("y"), 0) + self._float(parent.get("y"), 0)
            row["_mx_resolved"] = True

        for row in page["nodes"]:
            resolve_relative_position(row)
            row.pop("_mx_parent", None)
            row.pop("_mx_resolved", None)
        for cell in root.findall("mxCell"):
            if cell.get("edge") != "1":
                continue
            payload = {}
            raw_payload = cell.get("openlm_data", "")
            if raw_payload:
                try:
                    payload = json.loads(raw_payload)
                except Exception:
                    payload = {}
            if not isinstance(payload, dict):
                payload = {}
            style = cell.get("style", "")
            relation = cell.get("openlm_relation") or payload.get("relation") or cell.get("value") or "参考"
            caption = cell.get("openlm_caption") or payload.get("caption") or ""
            if not caption and cell.get("value") and cell.get("value") != relation:
                caption = cell.get("value")
            points = payload.get("manual_points", []) if isinstance(payload, dict) else []
            geo = cell.find("mxGeometry")
            if geo is not None:
                array = geo.find("Array")
                if array is not None:
                    points = [
                        [self._float(point.get("x")), self._float(point.get("y"))]
                        for point in array.findall("mxPoint")
                    ]
            page["edges"].append({
                "source": cell.get("source") or payload.get("source", ""),
                "target": cell.get("target") or payload.get("target", ""),
                "relation": relation,
                "line_style": cell.get("openlm_line_style") or payload.get("line_style") or self._line_style_from_drawio(style),
                "caption": caption,
                "stroke_width": self._float(payload.get("stroke_width") if isinstance(payload, dict) else None, self._float(self._style_value(style, "strokeWidth", 2.0), 2.0)),
                "manual_points": points,
            })
        return page

    def _migrate_graph_data(self, data: dict):
        if not isinstance(data, dict):
            return {
                "schema_version": GRAPH_SCHEMA_VERSION,
                "relation_types": dict(DEFAULT_RELATION_TYPES),
                "current_page": 0,
                "pages": [self._default_page()],
            }
        migrated = dict(data)
        version = int(self._float(migrated.get("schema_version", migrated.get("version", 1)), 1))
        self._migrated_from_version = version
        if "pages" not in migrated:
            migrated["pages"] = [{
                "id": uuid.uuid4().hex,
                "name": "第 1 页",
                "nodes": migrated.get("nodes", []),
                "edges": migrated.get("edges", []),
            }]
            migrated["current_page"] = 0
        migrated["relation_types"] = {**DEFAULT_RELATION_TYPES, **migrated.get("relation_types", {})}
        for index, page in enumerate(migrated.get("pages") or []):
            page.setdefault("id", uuid.uuid4().hex)
            page.setdefault("name", f"第 {index + 1} 页")
            page.setdefault("nodes", [])
            page.setdefault("edges", [])
            for node in page["nodes"]:
                path = node.get("path", "")
                suffix = os.path.splitext(path)[1].lower()
                if "content_preview" not in node:
                    node["content_preview"] = suffix in IMAGE_EXTENSIONS
                if suffix in IMAGE_EXTENSIONS and node.get("shape", "圆角矩形") == "圆角矩形":
                    node["shape"] = "图片"
                    node["height"] = max(float(node.get("height", 76)), 160)
                node.setdefault("fill_enabled", True)
                node.setdefault("stroke_enabled", True)
                node.setdefault("text_align", "居中")
        migrated["schema_version"] = GRAPH_SCHEMA_VERSION
        migrated["version"] = GRAPH_SCHEMA_VERSION
        return migrated

    def _load_drawio(self, path: str = None):
        root = self._root_from_drawio_file(path or self.drawio_path)
        data = {
            "format": "open_localmanager_graph",
            "version": 2,
            "relation_types": dict(DEFAULT_RELATION_TYPES),
            "current_page": int(self._float(root.get("openlm_current_page"), 0)),
            "pages": [],
        }
        raw_relation_types = root.get("openlm_relation_types", "")
        if raw_relation_types:
            try:
                data["relation_types"].update(json.loads(raw_relation_types))
            except Exception:
                pass
        if self._xml_local_name(root.tag) == "mxGraphModel":
            data["pages"].append(self._parse_mxgraph_model(root, "第 1 页", uuid.uuid4().hex))
            return data
        diagrams = [child for child in root if self._xml_local_name(child.tag) == "diagram"]
        for index, diagram in enumerate(diagrams):
            model = self._diagram_model_from_element(diagram)
            data["pages"].append(self._parse_mxgraph_model(
                model,
                diagram.get("name") or f"第 {index + 1} 页",
                diagram.get("id") or uuid.uuid4().hex,
            ))
        if not data["pages"]:
            model = root.find(".//mxGraphModel")
            if model is not None:
                data["pages"].append(self._parse_mxgraph_model(model, "第 1 页", uuid.uuid4().hex))
        return data

    def _load_page_scene(self, page: dict):
        rows = page.get("nodes", [])
        edge_rows = page.get("edges", [])
        self.large_graph_mode = len(rows) + len(edge_rows) >= 800
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing, not self.large_graph_mode)
        self.view.setUpdatesEnabled(False)
        self.scene.blockSignals(True)
        try:
            self._clear_scene()
            for row in rows:
                path = row.get("path", "")
                node = GraphNodeItem(
                    self,
                    row.get("id") or uuid.uuid4().hex,
                    path,
                    row.get("title") or (self._display_name(path) if path else "节点"),
                    color=row.get("color", "#e8f1ff"),
                    shape_type=row.get("shape", "圆角矩形"),
                    bundle_mark=self._has_bundle(path) if path else False,
                    width=float(row.get("width", 210)),
                    height=float(row.get("height", 76)),
                    group_id=row.get("group_id", ""),
                    layer=int(row.get("layer", 0)),
                    rotation=float(row.get("rotation", 0)),
                    stroke_color=row.get("stroke_color", "#3b6ea8"),
                    stroke_width=float(row.get("stroke_width", 1.0)),
                    fill_enabled=bool(row.get("fill_enabled", True)),
                    stroke_enabled=bool(row.get("stroke_enabled", True)),
                    text_color=row.get("text_color", "#111827"),
                    font_size=int(row.get("font_size", 12)),
                    font_bold=bool(row.get("font_bold", False)),
                    font_italic=bool(row.get("font_italic", False)),
                    text_align=row.get("text_align", "居中"),
                    opacity_percent=int(row.get("opacity_percent", 100)),
                    shadow=bool(row.get("shadow", False)),
                    locked=bool(row.get("locked", False)),
                    content_preview=bool(row.get("content_preview", False)),
                )
                node.setPos(float(row.get("x", 0)), float(row.get("y", 0)))
                self.scene.addItem(node)
                self.nodes[node.node_id] = node
            for row in edge_rows:
                source = self.nodes.get(row.get("source"))
                target = self.nodes.get(row.get("target"))
                relation = row.get("relation", "参考")
                if source and target:
                    self.create_edge(
                        source,
                        target,
                        relation,
                        row.get("line_style", "实线"),
                        push_undo=False,
                        caption=row.get("caption", ""),
                        stroke_width=float(row.get("stroke_width", 2.0)),
                        manual_points=row.get("manual_points", []),
                    )
        finally:
            self.scene.blockSignals(False)
            self.view.setUpdatesEnabled(True)
            self.view.viewport().update()
        self._refresh_layer_panel()
        self.schedule_minimap_update()

    def _load_data(self, data: dict):
        data = self._migrate_graph_data(data)
        self.relation_types = dict(DEFAULT_RELATION_TYPES)
        self.relation_types.update(data.get("relation_types", {}))
        self._refresh_relation_combo()
        if "pages" in data:
            self.pages = [self._normalize_page(page, index) for index, page in enumerate(data.get("pages") or [])]
            if not self.pages:
                self.pages = [self._default_page()]
        else:
            self.pages = [self._normalize_page({
                "id": uuid.uuid4().hex,
                "name": "第 1 页",
                "nodes": data.get("nodes", []),
                "edges": data.get("edges", []),
            }, 0)]
        self.current_page_index = max(0, min(int(self._float(data.get("current_page", 0), 0)), len(self.pages) - 1))
        self._refresh_page_combo()
        self._load_page_scene(self.pages[self.current_page_index])

    def _load(self):
        loaded = False
        self._loaded_from_legacy_paths = False

        def _try_drawio(candidate: str) -> bool:
            if not os.path.exists(candidate):
                return False
            try:
                self._load_data(self._load_drawio(candidate))
                return True
            except Exception:
                return False

        if _try_drawio(self.drawio_path):
            loaded = True
        elif os.path.exists(self.storage_path):
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    self._load_data(json.load(f))
                loaded = True
            except Exception:
                loaded = False

        if loaded:
            return

        legacy_drawio_candidates = [
            os.path.join(self.project_root, "project_graph.drawio"),
            os.path.join(self.project_root, "project_graph.drawio.svg"),
            os.path.join(self.project_root, "project_graph.drawio.png"),
            os.path.join(self.project_root, "project_graph.png"),
            os.path.join(self.project_root, "project_graph.xml"),
        ]
        for candidate in legacy_drawio_candidates:
            if _try_drawio(candidate):
                self._loaded_from_legacy_paths = True
                return

        legacy_json = os.path.join(self.project_root, ".open_localmanager", "graph_map.json")
        if os.path.exists(legacy_json):
            try:
                with open(legacy_json, "r", encoding="utf-8") as f:
                    self._load_data(json.load(f))
                self._loaded_from_legacy_paths = True
                return
            except Exception:
                pass

        self.pages = [self._default_page()]
        self.current_page_index = 0
        self._refresh_page_combo()
        self._load_page_scene(self.pages[0])
