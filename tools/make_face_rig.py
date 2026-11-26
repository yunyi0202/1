# -*- coding: utf-8 -*-
"""给立绘做一张「脸」的绑定参数：两只眼睛的位置、毛色和眼线色。

表情生成（tools/make_expressions.py）靠这份参数定位眼睛、取毛色，
所以换角色立绘之后先跑这个，再跑表情生成。

眼睛是自动找的：在头部区域找高饱和的色块（虹膜），
取左右并列、竖直位置接近的两块，各外扩成椭圆。

用法：
    python tools/make_face_rig.py               # 自动检测，写 face.json
    python tools/make_face_rig.py --preview     # 出调试图
    python tools/make_face_rig.py --eyes "398,356,50,44;558,356,50,44"

产物：assets/characters/<id>/face/face.json
"""

import json
import os
import sys
from collections import deque

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image, ImageDraw  # noqa: E402

from core.character_store import active_id, char_dir, sprite_path  # noqa: E402

SEARCH_X = (0.18, 0.88)     # 只在头部中上部找，避开耳朵顶端和身体
SEARCH_Y = (0.20, 0.55)
MIN_CLUSTER = 250
ELLIPSE_W = 1.30            # 眼睛（含眼白与描边）相对虹膜的放大倍数
ELLIPSE_H = 1.20


def arg_value(name, default=None):
    if name in sys.argv:
        index = sys.argv.index(name)
        if index + 1 < len(sys.argv) and not sys.argv[index + 1].startswith("--"):
            return sys.argv[index + 1]
    return default


def iris_pixel(pixel):
    """虹膜：够亮、饱和度高、偏暖。蓝色皮毛靠"红通道低"排除掉。"""
    r, g, b, a = pixel
    if a < 200 or max(r, g, b) < 110:
        return False
    hi, lo = max(r, g, b), min(r, g, b)
    if (hi - lo) / hi < 0.42:
        return False
    if (b - r) > 50:            # 蓝色/青色皮毛：蓝通道远高于红通道
        return False
    return True


def find_clusters(image):
    width, height = image.size
    pixels = image.load()
    x0, x1 = int(width * SEARCH_X[0]), int(width * SEARCH_X[1])
    y0, y1 = int(height * SEARCH_Y[0]), int(height * SEARCH_Y[1])
    seen = bytearray(width * height)
    clusters = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            index = y * width + x
            if seen[index] or not iris_pixel(pixels[x, y]):
                continue
            queue = deque([(x, y)])
            seen[index] = 1
            points = []
            while queue:
                cx, cy = queue.popleft()
                points.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if x0 <= nx < x1 and y0 <= ny < y1:
                        nindex = ny * width + nx
                        if not seen[nindex] and iris_pixel(pixels[nx, ny]):
                            seen[nindex] = 1
                            queue.append((nx, ny))
            if len(points) >= MIN_CLUSTER:
                xs = [p[0] for p in points]
                ys = [p[1] for p in points]
                clusters.append({
                    "size": len(points),
                    "cx": (min(xs) + max(xs)) / 2.0,
                    "cy": (min(ys) + max(ys)) / 2.0,
                    "w": max(xs) - min(xs) + 1,
                    "h": max(ys) - min(ys) + 1,
                })
    return clusters


def pick_eyes(clusters, height):
    """在候选里挑左右两只眼。

    光看"面积最大"会挑到额头花纹和耳朵内侧——它们同样是金黄色的。
    真正的眼睛有三条硬特征：在脸的中段、左右并列、两只大小相近。
    """
    candidates = [
        c for c in clusters
        if 0.26 <= c["cy"] / height <= 0.50        # 脸的中段，不是额头也不是下巴
        and 20 <= c["w"] <= 140 and 16 <= c["h"] <= 150
        and 250 <= c["size"] <= 9000
    ]
    best = None
    for index, left in enumerate(candidates):
        for right in candidates[index + 1:]:
            if abs(left["cy"] - right["cy"]) > height * 0.03:
                continue
            gap = abs(left["cx"] - right["cx"])
            if gap < max(left["w"], right["w"]) * 1.2:   # 两眼之间至少隔一个眼宽
                continue
            ratio = max(left["size"], right["size"]) / min(left["size"], right["size"])
            if ratio > 2.2:
                continue
            score = ratio + abs(left["cy"] - right["cy"]) / (height * 0.03)
            if best is None or score < best[0]:
                best = (score, sorted((left, right), key=lambda c: c["cx"]))
    return best[1] if best else None


def parse_manual(text):
    eyes = []
    for part in text.split(";"):
        if not part.strip():
            continue
        cx, cy, rx, ry = (float(v) for v in part.split(","))
        eyes.append({"cx": cx, "cy": cy, "w": rx * 2 / ELLIPSE_W, "h": ry * 2 / ELLIPSE_H})
    return eyes


def ring_fur_color(image, eyes):
    """眼皮颜色：眼睛外圈（1.05~1.45 倍半径）里毛色的平均值。

    只统计"蓝通道明显高于红通道"的像素，白毛和深色描边不参与平均，
    否则眼皮会偏灰——盖上去像贴了块创可贴。
    """
    pixels = image.load()
    width, height = image.size
    samples = []
    for eye in eyes:
        rx = eye["w"] * ELLIPSE_W / 2
        ry = eye["h"] * ELLIPSE_H / 2
        for y in range(int(eye["cy"] - ry * 1.5), int(eye["cy"] + ry * 1.5)):
            if not (0 <= y < height):
                continue
            for x in range(int(eye["cx"] - rx * 1.5), int(eye["cx"] + rx * 1.5)):
                if not (0 <= x < width):
                    continue
                dx = (x - eye["cx"]) / max(1.0, rx)
                dy = (y - eye["cy"]) / max(1.0, ry)
                distance = (dx * dx + dy * dy) ** 0.5
                if not (1.05 <= distance <= 1.45):
                    continue
                r, g, b, a = pixels[x, y]
                if a > 200 and (b - r) > 38 and b > 120:
                    samples.append((r, g, b))
    if not samples:
        return [92, 167, 198]
    count = len(samples)
    return [round(sum(s[0] for s in samples) / count),
            round(sum(s[1] for s in samples) / count),
            round(sum(s[2] for s in samples) / count)]


def fur_ratio(patch):
    """一块区域里"干净毛色"的占比，用来判断能不能当眼皮取样源"""
    pixels = patch.load()
    total = patch.width * patch.height
    if not total:
        return 0.0
    good = 0
    for y in range(patch.height):
        for x in range(patch.width):
            r, g, b, a = pixels[x, y]
            if a > 200 and (b - r) > 38 and b > 120:
                good += 1
    return good / total


def line_color(image, eyes):
    """眼线颜色：眼睛区域里最暗的像素（瞳孔/描边），闭眼时用它画弧"""
    pixels = image.load()
    darkest = None
    for eye in eyes:
        rx = eye["w"] * ELLIPSE_W / 2
        ry = eye["h"] * ELLIPSE_H / 2
        for y in range(max(0, int(eye["cy"] - ry)), min(image.height, int(eye["cy"] + ry))):
            for x in range(max(0, int(eye["cx"] - rx)), min(image.width, int(eye["cx"] + rx))):
                r, g, b, a = pixels[x, y]
                if a < 200:
                    continue
                score = r + g + b
                if darkest is None or score < darkest[0]:
                    darkest = (score, [r, g, b])
    return darkest[1] if darkest else [40, 32, 30]


def main():
    char_id = arg_value("--character") or active_id() or "凨逸"
    source = sprite_path(char_id)
    if not source or not os.path.exists(source):
        print(f"[ERROR] 找不到角色「{char_id}」的立绘")
        return 1

    image = Image.open(source).convert("RGBA")
    manual = arg_value("--eyes")
    if manual:
        eyes = parse_manual(manual)
    else:
        clusters = find_clusters(image)
        print("虹膜候选：")
        for c in sorted(clusters, key=lambda c: -c["size"])[:5]:
            print(f"  面积{c['size']:5d} 中心({c['cx']:.0f},{c['cy']:.0f}) 尺寸{c['w']}x{c['h']}")
        pair = pick_eyes(clusters, image.height)
        if not pair:
            print('[ERROR] 没找到左右成对的眼睛，用 --eyes "cx,cy,rx,ry;cx,cy,rx,ry" 手工指定')
            return 1
        eyes = pair

    points = []
    for eye in eyes:
        rx = round(eye["w"] * ELLIPSE_W / 2, 1)
        ry = round(eye["h"] * ELLIPSE_H / 2, 1)
        points.append({"cx": round(eye["cx"], 1), "cy": round(eye["cy"], 1), "rx": rx, "ry": ry})
        print(f"眼睛：中心({eye['cx']:.0f},{eye['cy']:.0f}) 半径 {rx:.0f}x{ry:.0f}")

    fur = ring_fur_color(image, eyes)
    line = line_color(image, eyes)

    rig = {
        "sprite_size": [image.width, image.height],
        "points": points,
        "fur_color": fur,
        "line_color": line,
    }

    out_dir = os.path.join(char_dir(char_id), "face")
    os.makedirs(out_dir, exist_ok=True)
    rig_path = os.path.join(out_dir, "face.json")
    with open(rig_path, "w", encoding="utf-8") as handle:
        json.dump(rig, handle, ensure_ascii=False, indent=2)

    if "--preview" in sys.argv:
        canvas = image.copy()
        draw = ImageDraw.Draw(canvas, "RGBA")
        for point in points:
            draw.ellipse([point["cx"] - point["rx"], point["cy"] - point["ry"],
                          point["cx"] + point["rx"], point["cy"] + point["ry"]],
                         outline=(0, 255, 0, 255), width=2)
        out = os.path.join(out_dir, "_preview.png")
        canvas.save(out)
        print(f"调试图：{os.path.relpath(out, BASE_DIR)}（绿圈=眼睛）")

    print(f"✅ 脸部参数：{os.path.relpath(rig_path, BASE_DIR)}")
    print(f"   毛色 {fur}  眼线色 {line}")
    print("   下一步：python tools/make_expressions.py 生成表情贴图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
