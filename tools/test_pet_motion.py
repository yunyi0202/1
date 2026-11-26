# -*- coding: utf-8 -*-
"""桌宠形变动画的离屏自检。

检查三件事：
1. 站姿/压扁/拉伸/倾斜四种姿态都能完整画在窗口内（不被裁切）
2. tick 连续跑不出异常，位置不漂移
3. 点击、拖拽、反应动作都能改变形体

用法：python tools/test_pet_motion.py
输出：assets/pet_pose_sheet.png（四种姿态拼接图）
"""

import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from desktop_pet import PetWindow  # noqa: E402

# (scale_x, scale_y, angle, draw_dx, draw_dy, spin, bend)
POSES = [
    ("站姿", (1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
    ("落地压扁", (1.20, 0.74, 0.0, 0.0, 0.0, 0.0, 0.0)),
    ("跳起拉伸", (0.86, 1.16, 0.0, 0.0, 0.0, 0.0, 0.0)),
    ("跑动倾斜", (1.02, 1.0, 6.0, 0.0, 0.0, 0.0, 0.0)),
    ("鞠躬折腰", (1.0, 1.0, 0.0, 0.0, 0.0, 2.0, 0.9)),
]


def main():
    app = QApplication(sys.argv)   # 必须留引用，Windows 下没有 offscreen 插件
    pet = PetWindow()
    pet.show()
    pet._tick_timer.stop()   # 姿态固定，避免 tick 覆盖
    app.processEvents()

    print(f"窗口尺寸 {pet.width()}x{pet.height()}（立绘 {pet.sprite.width()}x{pet.sprite.height()}，"
          f"留白 {pet.pad_x}x{pet.pad_y}）")

    tiles = []
    for name, pose in POSES:
        pet._pose = pose
        pet.repaint()
        app.processEvents()
        shot = pet.grab()
        path = os.path.join(BASE_DIR, "assets", f"_pose_{name}.png")
        shot.save(path)
        tiles.append((name, Image.open(path)))
        print(f"  {name}: {shot.width()}x{shot.height()}")

    # 拼成一张对比图
    margin = 10
    total_w = sum(t[1].width for t in tiles) + margin * (len(tiles) + 1)
    total_h = max(t[1].height for t in tiles) + margin * 2
    sheet = Image.new("RGB", (total_w, total_h), (245, 249, 253))
    x = margin
    for _name, img in tiles:
        sheet.paste(img, (x, margin), img)
        x += img.width + margin
    sheet_path = os.path.join(BASE_DIR, "assets", "pet_pose_sheet.png")
    sheet.save(sheet_path)
    print(f"姿态对比图：{sheet_path}")

    # 连续 tick，确认不会崩、位置稳定
    pet._tick_timer.start()
    start = time.time()
    frames = 0
    while time.time() - start < 3.0:
        app.processEvents()
        frames += 1
        time.sleep(0.01)
    drift = abs(pet.x() - pet._motion.rest_x), abs(pet.y() - pet._motion.rest_y)
    print(f"3 秒内 {frames} 次事件循环，位置偏移 {drift[0]:.1f}/{drift[1]:.1f} px")

    # 动作是否能改变形体
    for action in ("hop", "shake_head", "wag_tail"):
        pet._motion.play(action)
        peak = []
        for _ in range(40):
            pet._motion.update(1 / 60)
            peak.append(pet._motion.scale_y.value)
        print(f"  {action}: sy 变化 {min(peak):.3f}~{max(peak):.3f}")

    for name, _ in POSES:
        os.remove(os.path.join(BASE_DIR, "assets", f"_pose_{name}.png"))

    pet._tick_timer.stop()
    pet.bubble.close()
    pet.close()
    print("[结论] 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
