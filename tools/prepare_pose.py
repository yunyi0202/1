# -*- coding: utf-8 -*-
"""把一张新姿势的白底图，处理成与角色基础立绘**同画布、同脚底基线**的透明 PNG。

为什么需要对齐：桌宠切换姿势时窗口大小不变，如果两张图的脚底不在同一位置、
身高比例也不一致，切换瞬间会"跳"一下。

用法：
    python tools/prepare_pose.py <源图.png> <姿势名> [--scale 1.0] [--character 角色id]

输出：assets/characters/<角色id>/poses/<姿势名>.png
"""

import os
import sys
from collections import deque

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image  # noqa: E402

from core.character_store import active_id, sprite_path  # noqa: E402


def is_background(pixel, tolerance=16):
    r, g, b = pixel[0], pixel[1], pixel[2]
    return r >= 255 - tolerance and g >= 255 - tolerance and b >= 255 - tolerance


def cut_white_background(image):
    """从四条边向内 flood fill，只删与画布边缘连通的白色，保留白色皮毛"""
    width, height = image.size
    pixels = image.load()
    visited = bytearray(width * height)
    queue = deque()

    def push(x, y):
        index = y * width + x
        if visited[index]:
            return
        if not is_background(pixels[x, y]):
            return
        visited[index] = 1
        queue.append((x, y))

    for x in range(width):
        push(x, 0)
        push(x, height - 1)
    for y in range(height):
        push(0, y)
        push(width - 1, y)

    while queue:
        x, y = queue.popleft()
        pixels[x, y] = (255, 255, 255, 0)
        if x > 0:
            push(x - 1, y)
        if x + 1 < width:
            push(x + 1, y)
        if y > 0:
            push(x, y - 1)
        if y + 1 < height:
            push(x, y + 1)
    return image


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        return 1
    source, pose_name = args[0], args[1]

    scale = 1.0
    if "--scale" in sys.argv:
        scale = float(sys.argv[sys.argv.index("--scale") + 1])

    char_id = active_id() or "凨逸"
    if "--character" in sys.argv:
        char_id = sys.argv[sys.argv.index("--character") + 1]

    base_path = sprite_path(char_id)
    if not os.path.exists(base_path):
        print(f"[ERROR] 找不到基础立绘：{base_path}")
        return 1

    base = Image.open(base_path).convert("RGBA")
    base_bbox = base.getbbox()
    if not base_bbox:
        print("[ERROR] 基础立绘是空图")
        return 1
    base_top, base_bottom = base_bbox[1], base_bbox[3]
    base_height = base_bottom - base_top
    base_center = (base_bbox[0] + base_bbox[2]) / 2

    pose = Image.open(source).convert("RGBA")
    pose = cut_white_background(pose)
    bbox = pose.getbbox()
    if not bbox:
        print("[ERROR] 抠图后是空图，检查背景是否纯白")
        return 1
    pose = pose.crop(bbox)
    print(f"姿势图内容 {pose.width}x{pose.height}（源 {os.path.basename(source)}）")

    # 按"内容高度"缩放到与基础立绘一致，再乘一个手工微调系数
    ratio = base_height / pose.height * scale
    new_size = (max(1, round(pose.width * ratio)), max(1, round(pose.height * ratio)))
    pose = pose.resize(new_size, Image.LANCZOS)
    print(f"缩放 ×{ratio:.3f} → {new_size[0]}x{new_size[1]}（基准高 {base_height}）")

    canvas = Image.new("RGBA", base.size, (0, 0, 0, 0))
    x = round(base_center - pose.width / 2)
    y = base_bottom - pose.height          # 脚底对齐
    canvas.paste(pose, (x, y), pose)

    out_dir = os.path.join(BASE_DIR, "assets", "characters", char_id, "poses")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"{pose_name}.png")
    canvas.save(out)
    print(f"✅ 已生成 {os.path.relpath(out, BASE_DIR)}")
    print(f"   画布 {canvas.size}，脚底 y={base_bottom}，水平中心 x={base_center:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
