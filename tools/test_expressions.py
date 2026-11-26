# -*- coding: utf-8 -*-
"""用与桌宠 paintEvent 相同的坐标变换，把每个表情叠到立绘上出一张预览图，
确认表情位置对得上（坐标是 -w/2+bx, -h+by）。"""

import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PyQt6.QtCore import QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
from PIL import Image  # noqa: E402

from core.character_store import active_id, char_dir  # noqa: E402

PET_WIDTH = 150


def main():
    app = QApplication.instance() or QApplication([])
    char_id = active_id() or "凨逸"
    root = char_dir(char_id)
    sprite = QPixmap(os.path.join(root, "sprite.png")).scaledToWidth(
        PET_WIDTH, Qt.TransformationMode.SmoothTransformation)
    expr_dir = os.path.join(root, "expressions")
    index = json.load(open(os.path.join(expr_dir, "index.json"), encoding="utf-8"))
    sprite_size = index.get("sprite_size") or [739, 974]
    scale = sprite.width() / float(sprite_size[0])

    cell_w, cell_h = sprite.width() + 30, sprite.height() + 20
    names = list(index["items"])
    cols = 3
    rows = (len(names) + cols - 1) // cols

    tiles = []
    for name in names:
        image = QImage(cell_w, cell_h, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(240, 244, 248))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # 与 paintEvent 一致：原点在脚底中心
        painter.translate(cell_w / 2.0, cell_h - 10)
        painter.drawPixmap(QPointF(-sprite.width() / 2.0, -sprite.height()), sprite)
        bx, by, bw, bh = index["items"][name]["bbox"]
        pm = QPixmap(os.path.join(expr_dir, f"{name}.png")).scaled(
            max(1, round(bw * scale)), max(1, round(bh * scale)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap(QPointF(-sprite.width() / 2.0 + bx * scale,
                                   -sprite.height() + by * scale), pm)
        painter.end()
        buffer = image.constBits()
        buffer.setsize(image.sizeInBytes())
        pil = Image.frombytes("RGBA", (image.width(), image.height()),
                              bytes(buffer), "raw", "BGRA")
        tiles.append(pil)

    sheet = Image.new("RGB", (cell_w * cols, cell_h * rows), (232, 236, 240))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.convert("RGB"), ((i % cols) * cell_w, (i // cols) * cell_h))

    out = os.path.join(BASE_DIR, "assets", "_expressions_runtime.png")
    sheet = sheet.resize((sheet.width * 2, sheet.height * 2), Image.LANCZOS)
    sheet.save(out)
    print("已生成：", os.path.relpath(out, BASE_DIR), sheet.size)
    app.quit()


if __name__ == "__main__":
    main()
