# -*- coding: utf-8 -*-
"""动作库自检：把每个动作的关键帧渲染出来，检查形变是否被裁、是否真的在动。

用法：python tools/test_pet_actions.py
输出：assets/pet_action_sheet.png（6 个动作 × 4 个时刻）
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.pet_motion import ACTIONS, ACTION_LABELS  # noqa: E402
from desktop_pet import PetWindow  # noqa: E402

SAMPLE_RATIOS = (0.12, 0.35, 0.6, 0.85)
FIXED_DT = 1 / 120


def render_frames(pet, app, name, duration):
    """按时间比例采样，返回 [(偏移秒数, QPixmap)]"""
    from core.pet_motion import PetMotion

    motion = PetMotion(pet.x(), pet.y(), pet.width(), pet.height())
    motion.play(name)
    shots = []
    elapsed = 0.0
    frame = motion.update(FIXED_DT)
    for ratio in SAMPLE_RATIOS:
        target = duration * ratio
        while elapsed < target:
            frame = motion.update(FIXED_DT)
            elapsed += FIXED_DT
        # 与 desktop_pet.paintEvent 的 7 元组对齐
        pet._pose = (
            frame.scale_x, frame.scale_y, frame.angle,
            frame.draw_dx, frame.draw_dy, frame.spin, frame.bend,
        )
        pet.repaint()
        app.processEvents()
        shots.append((round(elapsed, 2), pet.grab().toImage()))
    return shots


def main():
    app = QApplication(sys.argv)   # 必须留引用，Windows 下没有 offscreen 插件
    pet = PetWindow()
    pet.show()
    pet._tick_timer.stop()
    app.processEvents()

    print(f"窗口 {pet.width()}x{pet.height()}（立绘 {pet.sprite.width()}x{pet.sprite.height()}）")

    tiles = []
    problems = []
    for name, (_func, duration) in ACTIONS.items():
        shots = render_frames(pet, app, name, duration)
        print(f"\n{ACTION_LABELS[name]}（{name}, {duration}s）")
        for offset, image in shots:
            # 边缘一像素有内容 => 形变被窗口裁掉了
            w, h = image.width(), image.height()
            edges = []
            for x in range(w):
                edges.append(image.pixelColor(x, 0).alpha())
                edges.append(image.pixelColor(x, h - 1).alpha())
            for y in range(h):
                edges.append(image.pixelColor(0, y).alpha())
                edges.append(image.pixelColor(w - 1, y).alpha())
            clipped = sum(1 for a in edges if a > 8)
            print(f"   t={offset:4.2f}s  贴边像素 {clipped}")
            if clipped > 0:
                problems.append(f"{name}@{offset}s 有 {clipped} 个贴边像素")
            tiles.append(image)

    # 拼图：每行一个动作
    cols = len(SAMPLE_RATIOS)
    rows = len(ACTIONS)
    tw = max(t.width() for t in tiles)
    th = max(t.height() for t in tiles)
    sheet = Image.new("RGB", (tw * cols + 8 * (cols + 1), th * rows + 8 * (rows + 1)), (250, 252, 255))
    for index, image in enumerate(tiles):
        row, col = divmod(index, cols)
        buf = image.convertToFormat(image.Format.Format_ARGB32)
        ptr = buf.constBits()
        ptr.setsize(buf.sizeInBytes())
        tile = Image.frombuffer("RGBA", (buf.width(), buf.height()), bytes(ptr), "raw", "BGRA", 0, 1)
        sheet.paste(tile, (8 + col * (tw + 8), 8 + row * (th + 8)), tile)

    out = os.path.join(BASE_DIR, "assets", "pet_action_sheet.png")
    sheet.save(out)
    print(f"\n动作总览：{out}")

    pet._tick_timer.stop()
    pet.bubble.close()
    pet.close()

    if problems:
        print("[发现问题] " + "；".join(problems))
        return 1
    print("[结论] 通过：所有动作都完整画在窗口内")
    return 0


if __name__ == "__main__":
    sys.exit(main())
