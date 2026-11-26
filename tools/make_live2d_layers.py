#!/usr/bin/env python3
"""把凨逸的立绘拆成 Live2D 可绑骨的分层 PSD（内容互斥版）。

与旧版 make_live2d_source_psd.py 的区别：
  旧版 = 完整立绘 + 从立绘里再抠一份眼睛/眼皮/手臂叠上去 → 导入 Cubism 后
         底层那张完整图会跟着一切动，出现重影，根本无法绑。
  新版 = 每个部件只保留自己的像素，前层覆盖处从后层挖掉并补色，
         这样手臂/耳朵/尾巴转开时不会露出破洞，也不会出现双层轮廓。

图层顺序（PSD 从下到上）：
    tail → body → arm_L → arm_R → head → ear_L → ear_R → eyes → lids
用法：
    python tools/make_live2d_layers.py [角色名]
输出：
    assets/characters/<角色>/live2d_source.psd     （Cubism 用这个）
    assets/characters/<角色>/live2d_layers/*.png   （每层单独一张，方便核对）
    assets/characters/<角色>/live2d_layers/_zones.png （分区着色图，人眼核对边界）
"""

import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from psd_tools import PSDImage

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
from core.character_store import active_id, char_dir  # noqa: E402

TAIL = [
    (300, 112), (250, 128), (198, 150), (150, 176), (105, 206), (76, 246), (56, 300),
    (43, 360), (31, 420), (23, 490), (28, 560), (43, 626), (63, 686), (89, 741),
    (121, 791), (159, 826), (201, 846), (246, 851), (286, 841), (316, 816),
    (330, 780), (298, 772), (268, 762), (243, 742), (223, 712), (213, 676),
    (213, 620), (224, 564), (245, 519), (269, 484), (301, 453), (321, 419),
    (331, 369), (336, 300), (331, 230), (318, 168),
]

ARM_L = [
    (277, 528), (255, 548), (240, 580), (230, 615), (224, 655), (223, 695),
    (227, 732), (236, 762), (250, 782), (272, 792), (298, 791), (318, 776),
    (330, 748), (334, 712), (338, 678), (346, 640), (356, 602), (355, 570),
    (345, 546), (322, 532),
]

ARM_R = [
    (588, 478), (600, 488), (616, 512), (632, 540), (648, 570), (664, 600),
    (680, 628), (695, 655), (712, 682), (725, 708), (728, 732), (720, 752),
    (706, 768), (686, 779), (662, 783), (638, 778), (620, 766), (610, 748),
    (602, 726), (596, 700), (592, 672), (590, 640), (587, 600), (584, 560),
    (580, 520), (582, 492),
]

HEAD = [
    (330, 195), (340, 178), (356, 146), (376, 124), (398, 108), (420, 96),
    (441, 101), (460, 112), (476, 122), (491, 106), (507, 100), (522, 106),
    (537, 122), (551, 146), (570, 166), (585, 182), (620, 202), (650, 232),
    (672, 272), (682, 315), (678, 355), (662, 395), (650, 425), (632, 444),
    (612, 458), (592, 472), (562, 482), (532, 493), (500, 498), (470, 496),
    (440, 491), (410, 486), (380, 479), (355, 469), (335, 456), (322, 438),
    (312, 415), (303, 392), (295, 370), (288, 345), (285, 315), (292, 285),
    (305, 255), (318, 225),
]

EAR_L = [
    (287, 20), (320, 46), (338, 91), (348, 146), (356, 201), (360, 256),
    (352, 301), (335, 321), (310, 331), (285, 321), (268, 296), (255, 251),
    (245, 201), (238, 151), (240, 96), (252, 51), (268, 29),
]

EAR_R = [
    (595, 30), (615, 26), (636, 41), (656, 76), (673, 121), (686, 171),
    (696, 221), (691, 266), (676, 301), (656, 321), (631, 331), (611, 323),
    (594, 301), (581, 266), (573, 221), (571, 171), (576, 116), (584, 71),
]


def poly_mask(size, points):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    return mask


def ellipse_mask(size, points, grow=1.18):
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for point in points:
        cx, cy = point["cx"], point["cy"]
        rx, ry = point["rx"] * grow, point["ry"] * grow
        draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=255)
    return mask


def _shift(arr, dy, dx):
    """不环绕的平移（np.roll 会把对侧像素绕过来，补色会出现条状伪影）。"""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    ys, yd = (slice(dy, h), slice(0, h - dy)) if dy >= 0 else (slice(0, h + dy), slice(-dy, h))
    xs, xd = (slice(dx, w), slice(0, w - dx)) if dx >= 0 else (slice(0, w + dx), slice(-dx, w))
    out[ys, xs] = arr[yd, xd]
    return out


def _erode(mask, radius):
    """方形腐蚀（PIL 最小滤波），用来把区域往里收一圈。"""
    img = Image.fromarray(np.where(mask, 255, 0).astype(np.uint8), "L")
    img = img.filter(ImageFilter.MinFilter(radius * 2 + 1))
    return np.array(img) > 128


def inpaint(rgb, known, iters=120):
    """把 known=False 的区域用周围像素一层层往里填（Laplace 扩散）。

    暗且低饱和的像素（黑色描边）不当作扩散源，否则补出来的色块会发暗、
    边缘出现一圈深色轮廓，看起来像贴了一块补丁。
    """
    out = rgb.astype(np.float32).copy()
    known = known.copy()
    bright = rgb.astype(np.int16)
    mx = bright.max(axis=2)
    mn = bright.min(axis=2)
    dark_line = (mx < 150) & ((mx - mn) < 50)
    src_ok = known & ~(dark_line & _erode(known, 2))
    for _ in range(iters):
        acc = np.zeros_like(out)
        cnt = np.zeros(known.shape, np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            out_s = _shift(out, dy, dx)
            k_s = _shift(src_ok, dy, dx).astype(np.float32)
            acc += out_s * k_s[..., None]
            cnt += k_s
        fresh = (~known) & (cnt > 0)
        if not fresh.any():
            break
        out[fresh] = acc[fresh] / cnt[fresh][:, None]
        known |= fresh
        src_ok |= fresh
    return out


def _dilate(mask, radius):
    img = Image.fromarray(np.where(mask, 255, 0).astype(np.uint8), "L")
    img = img.filter(ImageFilter.MaxFilter(radius * 2 + 1))
    return np.array(img) > 128


def fill_flat(rgb, hole, source, percentile=65.0, colour=None):
    """把 hole 整块填成一个平色。

    用在耳朵根部：Laplace 扩散会把黑色描边的深色一路带进洞里，补出来是一条
    发黑的竖条；耳朵一转开就露出来。优先用角色主毛色（face.json 里的 fur_color），
    比取样更稳，不会因为耳根周围阴影多而偏暗。
    """
    out = rgb.copy()
    if colour is not None:
        out[hole] = np.array(colour, np.float32)
        return out
    values = rgb[source]
    if len(values) == 0:
        return out
    out[hole] = np.percentile(values, percentile, axis=0)
    return out


def fill_horizontal(rgb, hole):
    """按行做左右最近邻插值填洞。

    body 上被头部压住的那一大块，用二维扩散会从上往下糊成一片，边缘还容易
    把描边的深色带进来；而身体是左右对称的竖直结构，横向插值更贴近真实毛色。
    """
    out = rgb.copy()
    height, width = hole.shape
    idx = np.arange(width)[None, :]
    valid = ~hole
    rows = np.arange(height)[:, None]
    left = np.where(valid, idx, -1)
    left = np.maximum.accumulate(left, axis=1)
    right = np.where(valid, idx, width)
    right = np.minimum.accumulate(right[:, ::-1], axis=1)[:, ::-1]
    has = (left >= 0) & (right < width)
    li = np.clip(left, 0, width - 1)
    ri = np.clip(right, 0, width - 1)
    left_col = rgb[rows, li]
    right_col = rgb[rows, ri]
    span = np.maximum(1, right - left)
    ratio = np.clip((idx - left) / span, 0.0, 1.0)[..., None]
    mixed = left_col * (1.0 - ratio) + right_col * ratio
    region = hole & has
    out[region] = mixed[region]
    return out


def fill_from_below(rgb, hole, alpha):
    """逐列把洞用「下方最近的实体像素」向上延伸填满。

    头部压住的那块身体，下面是脖子/胸毛；横向插值会取到两侧肩膀的蓝色，
    头一转开就露出一条蓝灰带。往上延伸脖子反而是对的。
    """
    out = rgb.copy()
    height, width = hole.shape
    last = np.zeros((width, 3), np.float32)
    has = np.zeros(width, bool)
    for y in range(height - 1, -1, -1):
        row = rgb[y]
        valid = (~hole[y]) & alpha[y]
        if valid.any():
            last[valid] = row[valid]
            has = has | valid
        fill = hole[y] & has
        if fill.any():
            out[y][fill] = last[fill]
    return out


def main():
    char_id = sys.argv[1] if len(sys.argv) > 1 else (active_id() or "凨逸")
    folder = char_dir(char_id)
    sprite_path = os.path.join(folder, "sprite.png")
    if not os.path.exists(sprite_path):
        print(f"[ERROR] 找不到立绘：{sprite_path}")
        return 1

    sprite = Image.open(sprite_path).convert("RGBA")
    W, H = sprite.size
    rgba = np.array(sprite)
    alpha = rgba[..., 3] > 10
    rgb = rgba[..., :3]

    # ---------- 区域 ----------
    tail_m = np.array(poly_mask((W, H), TAIL)) > 128
    armL_m = np.array(poly_mask((W, H), ARM_L)) > 128
    armR_m = np.array(poly_mask((W, H), ARM_R)) > 128
    head_m = np.array(poly_mask((W, H), HEAD)) > 128
    earL_m = np.array(poly_mask((W, H), EAR_L)) > 128
    earR_m = np.array(poly_mask((W, H), EAR_R)) > 128

    face_json = {}
    face_path = os.path.join(folder, "face", "face.json")
    if os.path.exists(face_path):
        with open(face_path, encoding="utf-8") as handle:
            face_json = json.load(handle)

    eyes_m = np.zeros((H, W), bool)
    if face_json.get("points"):
        eyes_m = np.array(ellipse_mask((W, H), face_json["points"])) > 128

    # 部件只取真实前景，并裁掉互相抢占的部分（前层从后层里挖走）
    ears_m = (earL_m | earR_m) & alpha
    head_poly = head_m.copy()
    head_m = head_m & alpha & ~ears_m & ~armL_m & ~armR_m
    tail_m = tail_m & alpha & ~armL_m & ~armR_m & ~head_m & ~ears_m

    # eyes 只保留头范围内的（别抠到别处）
    eyes_m = eyes_m & (head_m | head_poly) & alpha

    # ---------- head：整块头 + 耳朵区域做实心底 ----------
    # 耳朵层会绕耳根转开，转开后露出的必须是毛色而不是底下的补丁，
    # 所以 head 把整只耳朵的范围也占住，填成蓝毛（耳朵层盖在上面，平时看不见）。
    head_all = head_m | ears_m
    head_full = (head_poly | ears_m) & alpha
    head_rgb = inpaint(rgb, alpha & head_m & ~eyes_m)
    ear_in_head = ears_m & alpha
    ear_ring = _dilate(ear_in_head, 6) & head_m & alpha
    fur = face_json.get("fur_color")
    head_rgb = fill_flat(head_rgb, ear_in_head, ear_ring,
                         colour=fur if fur else None)

    # ---------- body：全部前景 - 所有前层 ----------
    body_m = alpha & ~tail_m & ~armL_m & ~armR_m & ~head_all
    # body 上被前层压住的地方补色，前层转开时不露破洞：
    #   头部压出来的那块 → 用下方脖子往上延伸
    #   其余（肩、尾巴交界）→ 左右插值（身体是左右对称的竖直结构）
    body_hole = (~alpha) | (alpha & ~body_m)
    body_rgb = fill_from_below(rgb, body_hole & head_all, alpha)
    body_rgb = fill_horizontal(body_rgb, body_hole & ~head_all)

    # ---------- 组装图层（从下到上）----------
    # 每个元组：(层名, 不透明区域, RGB 来源)
    # body / head 是「实心底」：被前层压住的地方依然保留 alpha，只是换成补出来的
    # 毛色。否则手臂/耳朵/尾巴一转开，露出来的是背景白，像被撕掉一块。
    order = [
        ("10_tail", tail_m, rgb),
        # body 是实心底，但必须排除尾巴：尾巴在 body 之下，body 若盖到尾巴伸出的
        # 那块区域，就会用补色把整条尾巴糊掉。
        ("20_body", alpha & ~tail_m, body_rgb),
        ("30_arm_L", armL_m, rgb),
        ("31_arm_R", armR_m, rgb),
        ("40_head", head_full, head_rgb),
        ("50_ear_L", earL_m & alpha, rgb),
        ("51_ear_R", earR_m & alpha, rgb),
        ("60_eyes", eyes_m, rgb),
    ]

    out_dir = os.path.join(folder, "live2d_layers")
    os.makedirs(out_dir, exist_ok=True)
    layers = []
    for name, mask, source in order:
        arr = np.zeros((H, W, 4), np.uint8)
        arr[..., :3] = np.clip(source, 0, 255).astype(np.uint8)
        arr[..., 3] = np.where(mask, rgba[..., 3], 0).astype(np.uint8)
        img = Image.fromarray(arr, "RGBA")
        img.save(os.path.join(out_dir, f"{name}.png"))
        layers.append((name, img))

    # 眼皮（闭合层）
    lids_path = os.path.join(folder, "face", "face_lids.png")
    if os.path.exists(lids_path):
        lids = Image.open(lids_path).convert("RGBA")
        if lids.size != (W, H):
            canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            canvas.alpha_composite(lids, (0, 0))
            lids = canvas
        lids.save(os.path.join(out_dir, "61_lids.png"))
        layers.append(("61_lids", lids))
        print("  ✅ 眼皮层 61_lids")

    # 眼睛层的边缘柔化一下（抠椭圆会有硬边）
    eyes_img = layers[7][1]
    mask_soft = eyes_img.split()[3].filter(ImageFilter.GaussianBlur(0.8))
    eyes_img.putalpha(mask_soft)
    layers[7] = ("60_eyes", eyes_img)
    eyes_img.save(os.path.join(out_dir, "60_eyes.png"))

    # ---------- 分区着色图：核对边界用 ----------
    palette = [
        (255, 80, 80), (80, 160, 255), (255, 200, 40), (60, 200, 120),
        (200, 120, 255), (255, 140, 200), (120, 120, 255), (40, 220, 220),
    ]
    zone = Image.new("RGB", (W, H), (250, 250, 250))
    draw = ImageDraw.Draw(zone)
    for index, (name, mask, _src) in enumerate(order):
        colour = palette[index % len(palette)]
        tint = np.zeros((H, W, 4), np.uint8)
        tint[..., 0], tint[..., 1], tint[..., 2] = colour
        tint[..., 3] = np.where(mask, 120, 0).astype(np.uint8)
        zone.paste(Image.fromarray(tint, "RGBA"), (0, 0), Image.fromarray(tint, "RGBA"))
        ys, xs = np.where(mask)
        if len(xs):
            tx, ty = int(xs.mean()), int(ys.mean())
            draw.text((tx - 20, ty), name, fill=(20, 20, 20))
    base = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    base.alpha_composite(sprite)
    zone = Image.blend(base.convert("RGB"), zone, 0.55)
    zone.save(os.path.join(out_dir, "_zones.png"))
    print("  ✅ 分区着色图 _zones.png")

    # ---------- 写 PSD ----------
    # psd_tools 的 create_pixel_layer 是追加到列表末尾，而列表首位是顶层，
    # 所以按「从上到下」的逆序创建，tail 才会落在最底。
    psd = PSDImage.new("RGBA", (W, H))
    for name, img in reversed(layers):
        psd.create_pixel_layer(img.convert("RGBA"), name=name, top=0, left=0)
    psd_path = os.path.join(folder, "live2d_source.psd")
    psd.save(psd_path)

    # ---------- 自检：合成回去和原图比 ----------
    check = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for _name, img in layers:
        if _name == "61_lids":
            continue
        check.alpha_composite(img)
    check_path = os.path.join(out_dir, "_recompose.png")
    check.save(check_path)
    diff = np.abs(np.array(check, np.int16) - np.array(sprite, np.int16))
    opaque = alpha
    err = float(np.abs(diff[opaque][:, :3]).mean()) if opaque.any() else -1
    print(f"  ℹ️ 重新合成 vs 原图 平均色差：{err:.2f} / 255")

    # ---------- 自检：PSD 读回，确认图层顺序没反 ----------
    readback = PSDImage.open(psd_path)
    names = [layer.name for layer in readback]
    print(f"  ℹ️ PSD 读回图层（顶层在前）：{names}")
    flat = readback.composite(force=True).convert("RGBA")
    flat.save(os.path.join(out_dir, "_psd_readback.png"))

    print(f"\n✅ 分层 PSD：{os.path.relpath(psd_path, BASE_DIR)}")
    print(f"   共 {len(layers)} 层（从下到上）：" + " → ".join(n for n, _ in layers))
    print(f"   单层图与核对图：{os.path.relpath(out_dir, BASE_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
