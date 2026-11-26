# -*- coding: utf-8 -*-
"""表情面板：一个可以常驻在桌面上的小窗口，点哪个表情就演哪个。

桌宠右键菜单里也能选表情，但要翻二级菜单；这个面板把 11 张脸直接铺出来，
一眼就能挑。窗口无边框、可拖动、始终置顶，关掉只是隐藏，下次点开还在原位。

和桌宠是同一个进程，所以直接调用 PetWindow.do_expression()——不用 IPC。
"""

import json
import os

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import (QColor, QIcon, QPainter, QPainterPath, QPen,
                         QPixmap)
from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QToolButton,
                             QVBoxLayout, QWidget)

PANEL_BG = (255, 255, 255, 244)
BORDER = (198, 224, 244)
TITLE_COLOR = "#2c4a63"

THUMB_W, THUMB_H = 78, 62
COLUMNS = 4


def build_thumbnails(sprite_path, ex_dir):
    """按角色立绘 + 表情贴图合成每个表情的「脸部缩略图」。

    返回 [(key, 中文名, QPixmap)]，顺序与 index.json 一致。
    """
    idx_path = os.path.join(ex_dir, "index.json")
    if not (os.path.exists(idx_path) and os.path.exists(sprite_path)):
        return []
    with open(idx_path, "r", encoding="utf-8") as handle:
        index = json.load(handle)
    sprite = QPixmap(sprite_path)
    if sprite.isNull():
        return []

    thumbs = []
    for key, item in (index.get("items") or {}).items():
        layer_path = os.path.join(ex_dir, f"{key}.png")
        layer = QPixmap(layer_path)
        if layer.isNull():
            continue
        bx, by, bw, bh = item["bbox"]
        canvas = sprite.copy()
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(int(bx), int(by), layer)
        painter.end()
        # 只截脸：优先用生成脚本写进 index 的脸部锚点（眼睛中点 + 边长），
        # 那里两只眼睛和嘴一定在框内、头顶的符号不会挤进来。
        # 老版本没有 face 字段时退回按 bbox 比例估算。
        fx, fy, fs = item.get("face") or (
            bx + bw * 0.35, by + bh * 0.60, bw * 0.55)
        cw = int(fs)
        ch = max(1, int(round(cw * THUMB_H / THUMB_W)))
        cx0 = max(0, int(fx - cw / 2))
        cy0 = max(0, int(fy - ch / 2))
        cw = min(cw, canvas.width() - cx0)
        ch = min(ch, canvas.height() - cy0)
        face = canvas.copy(cx0, cy0, cw, ch)
        thumbs.append((key, item.get("label") or key,
                       face.scaled(THUMB_W, THUMB_H,
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)))
    return thumbs


class ExpressionPanel(QWidget):
    """点一下就演的表情面板"""

    def __init__(self, pet):
        super().__init__(None,
                         Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.pet = pet
        self._drag = None
        self._buttons = []
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("表情")

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(12, 8, 12, 12)
        self._root.setSpacing(6)

        # 标题栏：整块都可以拖
        header = QHBoxLayout()
        header.setSpacing(4)
        self._title = QLabel("表情")
        self._title.setStyleSheet(
            f"color: {TITLE_COLOR}; font-family: 'Microsoft YaHei';"
            " font-size: 9pt; font-weight: 600;")
        self._hint = QLabel("按住可拖动")
        self._hint.setStyleSheet(
            "color: #8aa4b8; font-family: 'Microsoft YaHei'; font-size: 8pt;")
        close_btn = QToolButton(self)
        close_btn.setText("×")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            "QToolButton { border: none; color: #7d95a8; font-size: 14pt;"
            " padding: 0 4px; }"
            "QToolButton:hover { color: #d9534f; }")
        close_btn.clicked.connect(self.hide)
        header.addWidget(self._title)
        header.addWidget(self._hint)
        header.addStretch(1)
        header.addWidget(close_btn)
        self._root.addLayout(header)

        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)
        self._root.addLayout(self._grid)

        self.refresh()

    # ------------------------------------------------------------ 内容
    def refresh(self):
        """按当前角色的表情重建按钮（换角色后调用）"""
        for btn in self._buttons:
            btn.setParent(None)
            btn.deleteLater()
        self._buttons = []

        root = os.path.dirname(self.pet.sprite_path or "")
        ex_dir = os.path.join(root, "expressions")
        thumbs = build_thumbnails(self.pet.sprite_path or "", ex_dir)
        if not thumbs:
            label = QLabel("这个角色还没有表情贴图")
            label.setStyleSheet(
                "color: #8aa4b8; font-family: 'Microsoft YaHei'; font-size: 9pt;")
            self._grid.addWidget(label, 0, 0, 1, COLUMNS)
            self._title.setText("表情")
            self.adjustSize()
            return

        for i, (key, name, pix) in enumerate(thumbs):
            btn = QToolButton(self)
            btn.setIcon(QIcon(pix))
            btn.setIconSize(QSize(THUMB_W, THUMB_H))
            btn.setText(name)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedSize(THUMB_W + 16, THUMB_H + 24)
            btn.setStyleSheet(
                "QToolButton { border: 1px solid transparent; border-radius: 10px;"
                " color: #2c4a63; font-family: 'Microsoft YaHei'; font-size: 8.5pt;"
                " padding-top: 3px; }"
                "QToolButton:hover { background: #eaf5ff; border-color: #bfe0f7; }"
                "QToolButton:pressed { background: #d8ecfc; }")
            btn.clicked.connect(
                lambda _checked=False, k=key: self._play(k))
            self._grid.addWidget(btn, i // COLUMNS, i % COLUMNS)
            self._buttons.append(btn)

        self._title.setText(f"表情 · {len(thumbs)}")
        self.adjustSize()

    def _play(self, key):
        try:
            self.pet.do_expression(key)
        except Exception:      # noqa: BLE001
            pass

    # ------------------------------------------------------------ 位置
    def show_near_pet(self):
        """弹在桌宠旁边；左右放不下就换一边，并保证不出屏幕"""
        self.adjustSize()
        screen = self.pet.screen() or self.screen()
        area = screen.availableGeometry() if screen else None
        pet_geo = self.pet.frameGeometry()
        w, h = self.width(), self.height()
        x = pet_geo.x() - w - 10
        if area and x < area.left():
            x = pet_geo.right() + 10
        y = pet_geo.y() + (pet_geo.height() - h) // 2
        if area:
            x = max(area.left() + 4, min(x, area.right() - w - 4))
            y = max(area.top() + 4, min(y, area.bottom() - h - 4))
        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------ 绘制 / 拖动
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        # addRoundedRect 只接受 QRectF；传 QRect 会抛 TypeError，
        # paintEvent 里抛异常的表现就是面板整块空白。
        path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14.0, 14.0)
        painter.fillPath(path, QColor(*PANEL_BG))
        painter.setPen(QPen(QColor(*BORDER), 1.4))
        painter.drawPath(path)
        super().paintEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag = None
        event.accept()
