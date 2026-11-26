# -*- coding: utf-8 -*-
"""把一个动作渲染成 GIF，用来检查"连贯性"——弯下去、停一下、起身是不是顺的。

走的是桌面宠物同一套逻辑：core.pet_motion 算形体，姿势图负责换图，
绘制用的是 core.pet_render（和 desktop_pet 共用一份，脚底为支点、非等比缩放）。

用法：
    python tools/render_action_gif.py bow
    python tools/render_action_gif.py hop_twice --fps 30 --scale 3
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap  # noqa: E402

from core.character_store import active_id, sprite_path  # noqa: E402
from core.oc_profile import find_poses  # noqa: E402
from core.pet_motion import ACTIONS, PetMotion  # noqa: E402
from core.pet_render import draw_layer  # noqa: E402

PET_WIDTH = 150
PAD_RATIO_X = 0.23
PAD_RATIO_Y = 0.55   # 上边距要留够：跳跃时窗口整体上移约 52px，太小会切掉耳朵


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
    action = args[0]
    if action not in ACTIONS:
        print(f"[ERROR] 未知动作「{action}」，可选：{'、'.join(ACTIONS)}")
        return 1

    fps = int(arg_value("--fps", "25"))
    scale = float(arg_value("--scale", "3"))
    char_id = arg_value("--character") or active_id() or "凨逸"

    app = QGuiApplication(sys.argv)     # 必须留引用，否则 Qt 会直接退出

    sprite_file = sprite_path(char_id)
    sprite = QPixmap(sprite_file).scaledToWidth(
        PET_WIDTH, Qt.TransformationMode.SmoothTransformation
    )
    poses = {}
    for name, path in find_poses(char_id).items():
        poses[name] = QPixmap(path).scaledToWidth(
            PET_WIDTH, Qt.TransformationMode.SmoothTransformation
        )

    def layer_for(pose_name):
        if not pose_name:
            return sprite
        return poses.get(pose_name) or sprite

    pad_x = max(16, int(sprite.width() * PAD_RATIO_X))
    pad_y = max(22, int(sprite.height() * PAD_RATIO_Y))
    width = sprite.width() + pad_x * 2
    height = sprite.height() + pad_y * 2

    motion = PetMotion(0, 0, width, height, None)
    motion.play(action)

    duration = ACTIONS[action][1] + 0.6      # 多留一点给回弹收尾
    total = int(duration * fps)

    layer = sprite
    pose_name = None
    fade_from = None
    fade = 1.0
    frames = []
    dt = 1.0 / 120.0
    steps = int(round(1.0 / fps / dt))

    for index in range(total):
        for _ in range(steps):
            motion.update(dt, None, None)
        frame = motion.update(0.0001, None, None)

        # 与 desktop_pet._sync_pose_sprite 相同的换图 + 淡入逻辑
        if motion.pose_key != pose_name and fade >= 1.0:
            fade_from = layer
            fade = 0.0
            layer = layer_for(motion.pose_key)
            pose_name = motion.pose_key
        if fade < 1.0:
            fade = min(1.0, fade + (1.0 / fps) / 0.11)

        image = QImage(int(width * scale), int(height * scale),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(236, 240, 246))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.scale(scale, scale)
        # frame.y 里含窗口跳跃位移（真实桌宠是整体移动窗口来跳的）。
        # GIF 画布固定，所以把这段位移折算进绘制偏移，否则预览里看不出在跳。
        jump_dy = frame.y - frame.rest_y
        painter.translate(width / 2.0 + frame.draw_dx,
                          height - pad_y + frame.draw_dy + jump_dy)
        painter.rotate(frame.angle + frame.spin)
        painter.scale(frame.scale_x, frame.scale_y)
        if fade_from is not None and fade < 1.0:
            painter.setOpacity(1.0 - fade)
            draw_layer(painter, fade_from, 0.0)
            painter.setOpacity(fade)
            draw_layer(painter, layer, frame.bend)
            painter.setOpacity(1.0)
        else:
            draw_layer(painter, layer, frame.bend)
        painter.end()

        buffer = image.constBits()
        buffer.setsize(image.sizeInBytes())
        pil = Image.frombytes("RGBA", (image.width(), image.height()),
                              bytes(buffer), "raw", "BGRA")
        frames.append(pil.convert("RGB"))

    out_dir = os.path.join(BASE_DIR, "assets")
    os.makedirs(out_dir, exist_ok=True)
    gif_path = os.path.join(out_dir, f"pet_{action}_preview.gif")
    frames[0].save(
        gif_path, save_all=True, append_images=frames[1:],
        duration=int(1000 / fps), loop=0, optimize=True,
    )
    print(f"✅ 动作预览：{os.path.relpath(gif_path, BASE_DIR)}  共 {len(frames)} 帧 @{fps}fps")
    print(f"   姿势图：{'有 ' + action + '.png' if action in poses else '无（只用形变）'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
