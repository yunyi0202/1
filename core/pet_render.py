# -*- coding: utf-8 -*-
"""桌宠图层的绘制规则（桌面程序与离屏预览共用一套，避免两边效果对不上）。

约定：调用前 painter 已经把原点放在**脚底中心**，图片从 (-w/2, -h) 画到 (w/2, 0)。
"""

from PyQt6.QtCore import QPointF, QRectF

# 鞠躬的「折腰」：腰线以上压短，脚钉在地上。
# 为什么不能整只压扁：脸被压扁会变成"被挤扁的困脸"，不像低头。
WAIST_POS = 0.58      # 腰线位置（0=脚底，1=头顶）
BEND_SQUASH = 0.40    # 上身最多压掉 40% 高度
BEND_WIDEN = 0.10     # 同时加宽 10%，看起来是朝镜头折过去


def draw_sprite(painter, pixmap):
    painter.drawPixmap(QPointF(-pixmap.width() / 2.0, -pixmap.height()), pixmap)


def draw_layer(painter, pixmap, bend=0.0):
    """画一张立绘/姿势图。

    - bend <= 0：整张图画一次
    - bend > 0：腰线以上以腰线为不动点压短加宽，腰以下完全不动
    """
    if bend <= 0.005:
        draw_sprite(painter, pixmap)
        return

    width = pixmap.width()
    height = pixmap.height()
    waist_y = -height * (1.0 - WAIST_POS)

    # ① 腰以下：保持不动（脚钉在地上）
    painter.save()
    painter.setClipRect(QRectF(-width * 0.85, waist_y, width * 1.7, height * 1.2))
    draw_sprite(painter, pixmap)
    painter.restore()

    # ② 腰以上：以腰线为不动点压短、略微加宽
    painter.save()
    painter.setClipRect(QRectF(-width * 0.85, -height * 1.8,
                               width * 1.7, waist_y + height * 1.8))
    painter.translate(0.0, waist_y)
    painter.scale(1.0 + BEND_WIDEN * bend, 1.0 - BEND_SQUASH * bend)
    painter.translate(0.0, -waist_y)
    draw_sprite(painter, pixmap)
    painter.restore()
