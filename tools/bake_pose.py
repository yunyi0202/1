# -*- coding: utf-8 -*-
"""把「一段形变」烘焙成静态姿势图（bow.png 就是这么来的）。

有些姿势 AI 画不出来（比如 Q 版正面弯腰，SDXL 只会画成站着），
但形变可以精确控制：腰线以上压短加宽就是正面视角的"折腰"。
把那个峰值帧渲染成 PNG，就得到一张和基础立绘同画布、同脚底基线的姿势图，
desktop_pet.py 可以直接当姿势图用，创作台也能当预览图。

用法：
    python tools/bake_pose.py bow --bend 0.95
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage, QPainter, QPixmap  # noqa: E402

from core.character_store import active_id, char_dir, sprite_path  # noqa: E402
from core.pet_render import draw_layer  # noqa: E402


def arg_value(name, default=None):
    if name in sys.argv:
        index = sys.argv.index(name)
        if index + 1 < len(sys.argv) and not sys.argv[index + 1].startswith("--"):
            return sys.argv[index + 1]
    return default


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    name = args[0]
    bend = float(arg_value("--bend", "0.95"))
    char_id = arg_value("--character") or active_id() or "凨逸"

    app = QGuiApplication(sys.argv)     # 必须留引用，否则 Qt 会静默退出

    source = sprite_path(char_id)
    if not source or not os.path.exists(source):
        print(f"[ERROR] 找不到角色「{char_id}」的立绘")
        return 1
    sprite = QPixmap(source)

    image = QImage(sprite.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    # 原点放在脚底中心，和桌面程序完全一致
    painter.translate(sprite.width() / 2.0, float(sprite.height()))
    draw_layer(painter, sprite, bend)
    painter.end()

    out_dir = os.path.join(char_dir(char_id), "poses")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{name}.png")
    image.save(out)
    # .baked 标记：告诉加载器"这是形变快照，别当静态姿势图切，运行时实时形变更连贯"
    marker = os.path.join(out_dir, f"{name}.baked")
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write(f"baked with bend={bend} arm={arm_angle}\n")
    bbox = image.rect()
    print(f"✅ 已烘焙 {os.path.relpath(out, BASE_DIR)}")
    print(f"   折腰 {bend:.2f}  手臂 {arm_angle:+.1f}°  画布 {bbox.width()}x{bbox.height()}（与立绘同画布）")
    print(f"   运行时用实时形变演这个动作（图只是快照，避免换图时出现重影）")
    print(f"   想让桌宠按静态图切换：删掉 {os.path.basename(marker)} 即可")
    return 0


if __name__ == "__main__":
    sys.exit(main())
