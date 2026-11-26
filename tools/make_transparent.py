# -*- coding: utf-8 -*-
"""把白底立绘转成透明 PNG，供桌面悬浮窗使用。

只删除与画布边缘连通的白色区域，角色内部的白色腹部不会被误删。
"""

import os
import sys
from collections import deque

from PIL import Image, ImageFilter

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.oc_profile import load_config, slug  # noqa: E402

PORTRAIT_DIR = os.path.join(BASE_DIR, "assets", "oc_portraits")
SOURCE = None
TARGET = None
TRIM_INSET = False
KEEP_ALL = False


def resolve_paths(oc, source=None, target=None):
    """默认按「角色名_portrait.png → 角色名_transparent.png」约定，
    也允许显式传入，或在 oc_config.json 里用 sprite 字段指定输出位置。"""
    import glob

    name = slug(oc)
    src = source
    if not src:
        for candidate in (f"{name}_chibi_portrait.png", f"{name}_portrait.png"):
            path = os.path.join(PORTRAIT_DIR, candidate)
            if os.path.exists(path):
                src = path
                break
    if not src:
        found = sorted(glob.glob(os.path.join(PORTRAIT_DIR, "*_portrait.png")))
        src = found[0] if len(found) == 1 else None

    dst = target
    if not dst:
        sprite = oc.get("sprite")
        if sprite:
            dst = sprite if os.path.isabs(sprite) else os.path.join(BASE_DIR, sprite)
        else:
            dst = os.path.join(PORTRAIT_DIR, f"{name}_chibi_transparent.png")
    return src, dst


def is_background(pixel, tolerance=18):
    r, g, b, _ = pixel
    return r >= 255 - tolerance and g >= 255 - tolerance and b >= 255 - tolerance


def keep_largest_component(image):
    """只保留最大的不透明连通区域，去掉参考图里的小头像框等附属元素。"""
    width, height = image.size
    pixels = image.load()
    visited = bytearray(width * height)
    best = []
    best_size = 0

    for start_y in range(height):
        for start_x in range(width):
            index = start_y * width + start_x
            if visited[index] or pixels[start_x, start_y][3] < 16:
                continue
            visited[index] = 1
            queue = deque([(start_x, start_y)])
            component = []
            while queue:
                x, y = queue.popleft()
                component.append((x, y))
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if 0 <= nx < width and 0 <= ny < height:
                        neighbor = ny * width + nx
                        if not visited[neighbor] and pixels[nx, ny][3] >= 16:
                            visited[neighbor] = 1
                            queue.append((nx, ny))
            if len(component) > best_size:
                best_size = len(component)
                best = component

    keep = bytearray(width * height)
    for x, y in best:
        keep[y * width + x] = 1
    for y in range(height):
        for x in range(width):
            if not keep[y * width + x]:
                pixels[x, y] = (255, 255, 255, 0)
    return image


def main():
    global SOURCE, TARGET, TRIM_INSET, KEEP_ALL
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    TRIM_INSET = "--trim-inset" in sys.argv
    KEEP_ALL = "--keep-all" in sys.argv

    oc = load_config() or {}
    SOURCE, TARGET = resolve_paths(
        oc,
        args[0] if args else None,
        args[1] if len(args) > 1 else None,
    )
    if not SOURCE or not os.path.exists(SOURCE):
        print("[ERROR] 没找到待处理的白底立绘。")
        print("        默认会找 assets/oc_portraits/{角色名}_portrait.png，")
        print("        也可以直接指定：python tools/make_transparent.py 原图.png 输出.png")
        return 1

    print(f"源图：{os.path.relpath(SOURCE, BASE_DIR)}")
    image = Image.open(SOURCE).convert("RGBA")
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

    alpha = image.getchannel("A").filter(ImageFilter.GaussianBlur(0.6))
    image.putalpha(alpha)
    if not KEEP_ALL:
        image = keep_largest_component(image)

    if TRIM_INSET:
        # 仅在立绘是「设定图」且右上角带小头像参考框时使用（--trim-inset）
        width, height = image.size
        pixels = image.load()
        for y in range(0, int(height * 0.48)):
            for x in range(int(width * 0.73), width):
                pixels[x, y] = (255, 255, 255, 0)

    bbox = image.getbbox()
    if bbox:
        left, top, right, bottom = bbox
        margin = 12
        image = image.crop(
            (max(0, left - margin), max(0, top - margin),
             min(width, right + margin), min(height, bottom + margin))
        )

    image.save(TARGET)
    print(f"✅ 透明立绘已生成：{TARGET}")
    print(f"   尺寸：{image.size}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
