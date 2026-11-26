# -*- coding: utf-8 -*-
"""给角色生成「表情贴图」：在立绘眼睛/嘴巴的位置画出不同情绪的脸。

不需要 Live2D：直接在原立绘上把眼睛、嘴巴重画成对应表情，输出透明背景的
贴图，运行时叠在桌宠脸上即可。表情之间不用连贯过渡，切换就是换一张脸。

产物：
    assets/characters/<id>/expressions/<名字>.png   透明表情贴图（已裁到脸部）
    assets/characters/<id>/expressions/index.json   {名字: {bbox: [x,y,w,h], label: ...}}

用法：
    python tools/make_expressions.py
    python tools/make_expressions.py --character 凨逸 --preview

坐标来自 face/face.json（眨眼绑骨时测出来的两只眼睛位置），嘴/眉的位置按眼部
比例推算，画完会出一张对比预览图方便校准。所有符号（汗滴/怒气/爱心/问号…）
的位置也从眼睛坐标推算，因此换一个角色也能自动贴合，不会写到脸外面去。
"""

import json
import math
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from core.character_store import active_id, char_dir  # noqa: E402

SS = 3                     # 超采样倍数，线条才不锯齿
LINE = (24, 20, 16)        # 描边色（接近原图黑）
FUR = (93, 166, 197)       # 蓝毛（盖住原眼珠用）
PINK = (243, 138, 150)     # 腮红
BLUSH = (246, 122, 138)    # 腮红（更饱和，叠在蓝毛上更明显）
TEAR = (128, 202, 240)     # 眼泪
SWEAT = (214, 244, 255)    # 汗（亮色，蓝毛上才看得见）
RED = (222, 66, 66)        # 怒气 / 符号
GOLD = (255, 208, 84)      # 星星
BLUE_SYM = (108, 162, 214)  # Zzz

LABELS = {
    "happy": "开心",
    "bitter": "苦笑",
    "angry": "生气",
    "sad": "难过",
    "shy": "害羞",
    "surprised": "惊讶",
    "smug": "得意",
    "confused": "困惑",
    "sleepy": "困倦",
    "excited": "兴奋",
    "pout": "委屈",
}


def _s(v):
    return int(round(v * SS))


class Painter:
    """在 3 倍画布上画，最后缩回去，得到平滑线条"""

    def __init__(self, size, fur, source=None):
        self.w, self.h = size
        self.img = Image.new("RGBA", (self.w * SS, self.h * SS), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self.fur = fur
        self.src = source

    def sample(self, cx, cy, rx=10, ry=6):
        """从原图取一小块的平均毛色。

        原立绘的毛不是纯色，有高光和环境阴影；用 face.json 里的平均毛色去涂
        眼皮，会跟周围接不上，出现一块颜色不一样的补丁。所以眼皮色必须从
        眼睛正上方那块真实像素里采。
        """
        if self.src is None:
            return tuple(self.fur)
        px = self.src.load()
        w, h = self.src.size
        cols = []
        for y in range(int(cy - ry), int(cy + ry) + 1, 2):
            for x in range(int(cx - rx), int(cx + rx) + 1, 2):
                if 0 <= x < w and 0 <= y < h:
                    r, g, b, a = px[x, y]
                    if a > 200 and not (r > 205 and g > 205 and b > 205):
                        cols.append((r, g, b))
        if not cols:
            return tuple(self.fur)
        return tuple(sum(c[i] for c in cols) // len(cols) for i in range(3))

    def ellipse(self, cx, cy, rx, ry, fill=None, outline=None, width=0):
        self.d.ellipse(
            [_s(cx - rx), _s(cy - ry), _s(cx + rx), _s(cy + ry)],
            fill=fill, outline=outline, width=_s(width) if width else 0)

    def arc(self, cx, cy, rx, ry, start, end, width, fill=LINE):
        self.d.arc(
            [_s(cx - rx), _s(cy - ry), _s(cx + rx), _s(cy + ry)],
            start, end, fill=fill, width=_s(width))

    def line(self, points, width, fill=LINE):
        self.d.line([(_s(x), _s(y)) for x, y in points], fill=fill,
                    width=_s(width), joint="curve")

    def polygon(self, points, fill):
        self.d.polygon([(_s(x), _s(y)) for x, y in points], fill=fill)

    def result(self, box):
        out = self.img.resize((self.w, self.h), Image.LANCZOS)
        return out.crop(box)


# ---------------------------------------------------------------- 眼睛

def smile_line(p, eye, width=5):
    """笑眼纹：画在眼睛正下方的一条上凸短弧。

    以前是直接把眼球上半盖成毛色（压眼皮），结果原图那双金色大眼被切掉
    一半，眼睛上方还多出一块颜色不同的毛色片、边界是一条粗黑弧——看着像
    眼睛戴了块布。现在眼睛一个像素都不动，只在眼下加一道弧，照样读得出
    「笑弯了」。
    """
    cx, cy, rx, ry = eye
    p.arc(cx, cy + ry * 1.30, rx * 0.56, ry * 0.34, 208, 332, width)


def heavy_lid(p, eye, width=6):
    """沉重的眼皮：贴着上眼眶画一条弧，不填充、不遮眼珠（困倦用）。

    只靠这条线下压的位置表达「眼皮抬不起来」，眼睛仍旧完整。
    """
    cx, cy, rx, ry = eye
    p.arc(cx, cy - ry * 0.52, rx * 0.98, ry * 0.44, 198, 342, width)


def eye_hilight(p, eye, scale=0.34):
    """眼睛里的白色高光点（惊讶/兴奋时放大眼睛用）"""
    cx, cy, rx, ry = eye
    p.ellipse(cx - rx * 0.30, cy - ry * 0.30,
              rx * scale * 0.6, ry * scale * 0.62, fill=(255, 255, 255, 235))


def _stroke(p, pts, w0, w1, color=LINE, cap=True):
    """沿折线画一条由粗到细的笔触。

    等宽 line 画出来就是一根"马克笔横杠"，没有眉峰眉尾的粗细变化。
    早先是分很多小段递减宽度，但段与段之间有台阶，放大看是"一截一截
    拼起来的"。改成沿曲线左右各偏移半个宽度、直接生成一条闭合的锥形带，
    一次成型，边缘连续。
    """
    n = len(pts)
    if n < 2:
        return
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        t = i / (n - 1)
        w = w0 + (w1 - w0) * t
        if i == 0:
            dx, dy = pts[1][0] - x, pts[1][1] - y
        elif i == n - 1:
            dx, dy = x - pts[-2][0], y - pts[-2][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        left.append((x + nx * w * 0.5, y + ny * w * 0.5))
        right.append((x - nx * w * 0.5, y - ny * w * 0.5))
    p.polygon(left + right[::-1], color)
    if cap:
        p.ellipse(pts[0][0], pts[0][1], w0 * 0.5, w0 * 0.5, fill=color)


def _arc_points(a, b, bend, n=10):
    """a→b 的二次曲线，bend 是中点法向偏移（正=向下弯）"""
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    cx, cy = mx - dy / length * bend, my + dx / length * bend
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * cx + t * t * b[0],
                    (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * cy + t * t * b[1]))
    return pts


def brow(p, eye, mouth_cx, shape="sad", thick=9, color=LINE):
    """画眉毛。shape:
        sad      八字眉（外低内高，为难/难过）
        angry    V 字怒眉（外高内低，压向眉心）
        raised   平平地抬高（惊讶）
        flat     平眉（无语/困）
        one_up   一边抬高一边压低（困惑）

    笔触从眉头（内侧，粗）收到眉尾（外侧，细），并按形状带一点弧度，
    看起来像长出来的眉毛而不是画了两笔。
    """
    cx, cy, rx, ry = eye
    sgn = 1 if cx < mouth_cx else -1          # 指向脸内侧
    outer = (cx - sgn * rx * 0.88, cy - ry * 1.18)
    inner = (cx + sgn * rx * 0.34, cy - ry * 1.30)
    bend = -4.0
    if shape == "sad":
        # 眉尾压到眼角上方一点点就够了，再低就会贴着上眼睑，看着像多画了一条眼皮
        outer = (cx - sgn * rx * 0.90, cy - ry * 1.02)
        inner = (cx + sgn * rx * 0.32, cy - ry * 1.30)
        bend = 7.0
    elif shape == "angry":
        outer = (cx - sgn * rx * 0.92, cy - ry * 1.36)
        inner = (cx + sgn * rx * 0.36, cy - ry * 1.02)
        bend = 9.0
    elif shape == "raised":
        outer = (cx - sgn * rx * 0.90, cy - ry * 1.38)
        inner = (cx + sgn * rx * 0.34, cy - ry * 1.28)
        bend = -9.0
    elif shape == "flat":
        outer = (cx - sgn * rx * 0.86, cy - ry * 1.20)
        inner = (cx + sgn * rx * 0.34, cy - ry * 1.22)
        bend = 1.0
    elif shape == "one_up":
        if sgn > 0:                            # 观众左眼（画面左）高高拱起
            outer = (cx - sgn * rx * 0.86, cy - ry * 1.52)
            inner = (cx + sgn * rx * 0.30, cy - ry * 1.40)
            bend = -12.0
        else:                                  # 右边压低，眉头往中间塌 —— 疑惑
            outer = (cx - sgn * rx * 0.86, cy - ry * 1.06)
            inner = (cx + sgn * rx * 0.30, cy - ry * 0.74)
            bend = 7.0
    # 眉头（内侧，pts 末端）粗、眉尾（外侧，pts 起点）细
    # 桌宠实际只有 150px 宽，眉毛缩下去只剩 1~2px，得比在立绘上看着粗一档
    _stroke(p, _arc_points(outer, inner, bend), thick * 0.58, thick * 1.55, color)


# ---------------------------------------------------------------- 嘴

def _around_color(p, mouth):
    """沿嘴周围一圈采样「脸毛」的底色。

    只在嘴左边取一个点会踩到脸边缘的蓝毛，整块填成蓝灰。
    这里绕一圈取，而且只接受亮色像素——蓝毛 r≈93、鼻子是黑的，都会被
    过滤掉，剩下的才是嘴周围真正的白毛底色。
    """
    cx, cy, rx, ry = mouth
    if p.src is None:
        return tuple(p.fur)
    px = p.src.load()
    W, H = p.src.size
    cols = []
    for deg in range(0, 360, 30):
        rad = math.radians(deg)
        tx = cx + math.cos(rad) * rx * 1.35
        ty = cy + 2 + math.sin(rad) * ry * 1.30
        for dy in (-5, 0, 5):
            for dx in (-5, 0, 5):
                x, y = int(tx + dx), int(ty + dy)
                if 0 <= x < W and 0 <= y < H:
                    r, g, b, a = px[x, y]
                    if a > 200 and r > 172 and g > 170 and b > 160:
                        cols.append((r, g, b))
    if not cols:
        return (245, 245, 240)
    return tuple(sum(c[i] for c in cols) // len(cols) for i in range(3))


def blush(p, eye, spread=0.58, height=0.34, alpha=150):
    """腮红：单独画一层再高斯模糊，边缘化开。

    直接画实心椭圆会得到两个边界清晰的粉圆，像贴纸。
    """
    cx = eye[0] - eye[2] * 0.10
    cy = eye[1] + eye[3] * 1.24
    layer = Image.new("RGBA", p.img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.ellipse([_s(cx - eye[2] * spread), _s(cy - eye[3] * height),
                _s(cx + eye[2] * spread), _s(cy + eye[3] * height)],
               fill=PINK + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(_s(5)))
    p.img.alpha_composite(layer)


def _sample_white(p, cx, cy, rx, ry=5):
    """采「白毛」色。

    Painter.sample() 会刻意排除纯亮像素（那是给眼皮采毛色用的，避免采到
    额头白斑），拿它来采嘴周围的白毛会一个点都采不到，最后回退成蓝毛色——
    嘴部就会糊出一块蓝灰。这里改成排除蓝毛、保留白毛。
    """
    px = p.src.load()
    W, H = p.src.size
    cols = []
    for y in range(int(cy - ry), int(cy + ry) + 1, 2):
        for x in range(int(cx - rx), int(cx + rx) + 1, 2):
            if 0 <= x < W and 0 <= y < H:
                r, g, b, a = px[x, y]
                if a > 200 and r > 150 and abs(int(r) - int(b)) < 80:
                    cols.append((r, g, b))
    if not cols:
        return (238, 238, 234)
    return tuple(sum(c[i] for c in cols) // len(cols) for i in range(3))


def _gradient_fill(p, mouth):
    """做一张「上亮下暗」的竖向渐变图，用来填嘴部。

    嘴上方（鼻下）的白毛被高光照着，偏亮；下方（下巴）偏暗。用单一颜色填，
    在缩小到桌宠实际尺寸后就会看成一块贴上去的白纸——一半比周围亮、一半比
    周围暗。所以按原图这块的上下明暗拉一条渐变来填。
    """
    cx, cy, rx, ry = mouth
    top = _sample_white(p, cx, cy - ry * 1.46, rx * 0.68)
    bot = _sample_white(p, cx, cy + ry * 1.36, rx * 0.68)
    y0, y1 = cy - ry * 1.60, cy + ry * 1.22
    span = (y1 - y0) or 1.0
    strip = Image.new("RGBA", (1, p.img.height))
    sp = strip.load()
    for yy in range(p.img.height):
        t = max(0.0, min(1.0, (yy / SS - y0) / span))
        sp[0, yy] = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,)
    return strip.resize(p.img.size, Image.BILINEAR)


def clear_mouth(p, mouth, white, feather=7):
    """把原来的张嘴笑抹掉，腾出地方画新嘴。

    以前是用一个椭圆涂白，结果有三个后遗症：
      · 嘴上留下一个比周围亮/暗的椭圆圈，一眼就能看出是本补丁；
      · 椭圆上缘够不到原嘴的唇峰，会残留两道暗红弧；
      · 上缘一抬高又会啃掉鼻子。
    现在改成「只替换嘴像素」：在原嘴范围内，把红色（口腔/舌头）和深色
    （唇线/描边）的像素挑出来换成周围的毛色，白毛一个像素都不动。
    这样补丁形状就是嘴本身，边界外面全是原来那张图的毛，不会有色圈，
    也不会碰到鼻子。
    """
    if p.src is None:
        return
    cx, cy, rx, ry = mouth
    col = _around_color(p, mouth)
    W, H = p.src.size
    px = p.src.load()
    region = Image.new("L", (W, H), 0)
    rd = ImageDraw.Draw(region)
    # 整块覆盖而不是"只挑暗色像素"：只挑的话，填充区的边缘会正好压在
    # 唇线上，缩小重采样时唇线又混回来，看起来还是有一圈暗红。
    # 上界够到 cy-2ry，把翘到鼻翼两侧的嘴角一起盖住；再高就碰鼻子了。
    rd.ellipse([cx - rx * 1.16, cy - ry * 1.60,
                cx + rx * 1.20, cy + ry * 1.22], fill=255)
    mask = region.resize((W * SS, H * SS), Image.BICUBIC)
    mask = mask.filter(ImageFilter.GaussianBlur(_s(5.6)))
    fill = _gradient_fill(p, mouth)
    fill.putalpha(mask)
    p.img.alpha_composite(fill)


def _mouth_shape(p, mouth, grow=5):
    """按颜色取出「嘴本身」的形状（口腔、舌头、牙齿、描边、上嘴角的钩），
    返回 (裁出的区域, 遮罩, 左上角坐标)。

    几个要点：
      · 范围要往上够到 cy-1.9ry: 原图的咧嘴笑在嘴的两端有两条向上翘的
        嘴角钩，它们比嘴体高出不少。之前只取到 1.34ry，那两条钩落在范围外，
        抹不掉也贴不走，就残留在新嘴上方，看着像「多出来两道原嘴角」。
        鼻子底边在 y≈396、嘴最高点在 y≈415，所以取到 399 是安全的，不会啃鼻子。
      · 按颜色取形（红口腔 / 深描边），再闭运算把白牙、舌头这些内部空洞补实。
      · grow 是外扩像素，用来盖住原嘴的抗锯齿边缘。
    """
    cx, cy, rx, ry = mouth
    x0 = max(0, int(cx - rx * 1.36)); y0 = max(0, int(cy - ry * 1.90))
    x1 = min(p.src.size[0], int(cx + rx * 1.36)); y1 = min(p.src.size[1], int(cy + ry * 1.50))
    region = p.src.crop((x0, y0, x1, y1)).convert("RGBA")
    px = region.load()
    mask = Image.new("L", region.size, 0)
    mp = mask.load()
    for y in range(region.height):
        for x in range(region.width):
            r, g, b, a = px[x, y]
            if a < 40:
                continue
            lum = (r * 299 + g * 587 + b * 114) // 1000
            if r > g + 18 or lum < 160:          # 红口腔/舌头，或深色描边
                mp[x, y] = 255
    mask = mask.filter(ImageFilter.MaxFilter(9))
    mask = mask.filter(ImageFilter.MinFilter(9))
    if grow:
        mask = mask.filter(ImageFilter.MaxFilter(grow * 2 + 1))
    return region, mask, (x0, y0)


def _erase_mouth(p, mouth):
    """把原嘴抹成周围的白毛（渐变），供「用线条重画嘴」的表情使用。

    原图的嘴是张嘴笑，嘴角/獠牙/口腔这些细节没法靠线条表达「生气」「撇嘴」
    这类闭合嘴型；而直接画线又会和残留的原嘴叠在一起，所以先抹干净再画。
    """
    mask = _mouth_shape(p, mouth)[1]
    erase = mask.filter(ImageFilter.GaussianBlur(3.2))
    erase = erase.resize((mask.width * SS, mask.height * SS), Image.BICUBIC)
    x0, y0 = _mouth_shape(p, mouth)[2]
    fill = _gradient_fill(p, mouth).crop(
        (x0 * SS, y0 * SS, (x0 + mask.width) * SS, (y0 + mask.height) * SS))
    fill.putalpha(erase)
    p.img.alpha_composite(fill, (x0 * SS, y0 * SS))


MOUTH_INK = (58, 26, 26)     # 原图嘴线的颜色（深棕红，不是纯黑）


def _ink_line(p, pts, thick, thin=None, color=MOUTH_INK):
    """一条「中间粗、两端细」的嘴线。

    原图嘴的描边是手绘的，中间实、两头收尖。等宽线条画出来会像马克笔，
    所以拆成左右两段，各自从细过渡到粗。
    """
    thin = thick * 0.45 if thin is None else thin
    mid = len(pts) // 2
    left = pts[:mid + 1]
    right = pts[mid:]
    _stroke(p, left, thin, thick, color)
    _stroke(p, right[::-1], thin, thick, color)


def mouth_frown(p, mouth, half=32, y=5, bend=-12, thick=9, tips=0):
    """下撇嘴：∩ 形的一张线，两端可带向下的小勾。

    bend 是负数时控制点被抬到弦上方，曲线向上鼓 —— 也就是嘴角下垂的
    「撇嘴」。之前是把原图的张嘴笑整个翻转，牙齿朝上，读起来很怪。
    """
    cx, cy, rx, ry = mouth
    pts = _arc_points((cx - half, cy + y), (cx + half, cy + y), bend, n=16)
    _ink_line(p, pts, thick)
    if tips:
        for sign in (-1, 1):
            ex = cx + sign * half
            p.line([(ex, cy + y), (ex - sign * 3, cy + y + tips)],
                   thick * 0.55, fill=MOUTH_INK)


def mouth_wave(p, mouth, half=24, y=4, amp=5, thick=7, cycles=2.0, tilt=0.0):
    """波浪嘴（困惑/委屈发抖）：一条轻微起伏的线

    cycles 控制起伏几个来回：2 = 明显的波浪（困惑），1.4 = 微微发抖（委屈）。
    """
    cx, cy, rx, ry = mouth
    pts = []
    for i in range(17):
        t = i / 16
        pts.append((cx - half + 2 * half * t,
                    cy + y + amp * math.sin(t * math.pi * cycles) + tilt * t))
    _ink_line(p, pts, thick)


def mouth_pout(p, mouth, half=15, y=5, thick=8):
    """委屈的小撇嘴：一段很短的 ∩，两端明显往下垂，像瘪着嘴忍哭"""
    cx, cy, rx, ry = mouth
    pts = _arc_points((cx - half, cy + y + 1), (cx + half, cy + y + 1), -13, n=14)
    # 两端各补一小段下垂的尾巴，比纯弧线更像「嘴瘪下来」
    left_tail = _arc_points((cx - half - 3, cy + y + 6), (cx - half, cy + y + 1), -3, n=6)
    right_tail = _arc_points((cx + half, cy + y + 1), (cx + half + 3, cy + y + 6), -3, n=6)
    _ink_line(p, left_tail + pts + right_tail, thick)


def mouth_omega(p, mouth, half=16, y=5, amp=6, thick=8):
    """撅嘴：两个小凸起的 ω 形，像嘴唇往前嘟起来"""
    cx, cy, rx, ry = mouth
    pts = []
    n = 22
    for i in range(n + 1):
        t = i / n
        pts.append((cx - half + 2 * half * t,
                    cy + y - amp * abs(math.sin(t * math.pi * 2))))
    _ink_line(p, pts, thick)


def tear_streak(p, eye, side=1, length=56, width=5, alpha=235):
    """泪痕：从眼角顺着脸颊往下流的一条细水痕，末端挂一颗水珠。

    side=+1 表示内眼角在眼睛右侧（画面左眼），-1 反之。
    """
    cx = eye[0] + eye[2] * 0.34 * side
    cy = eye[1] + eye[3] * 1.02
    pts = []
    for i in range(9):
        t = i / 8
        pts.append((cx + 3.2 * math.sin(t * math.pi * 1.7) * side,
                    cy + length * t))
    p.line(pts, width, fill=(150, 208, 242, alpha))
    lx, ly = pts[-1]
    p.ellipse(lx, ly + 5, 6.5, 7.5, fill=(150, 208, 242, alpha))


def cheek_puff(p, eye, side=1, rx=0.78, ry=0.50, alpha=120):
    """鼓起的腮帮：比腮红更靠外、更大、更圆，读作「气鼓鼓」"""
    cx = eye[0] + eye[2] * 1.05 * side
    cy = eye[1] + eye[3] * 1.02
    layer = Image.new("RGBA", p.img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.ellipse([_s(cx - eye[2] * rx), _s(cy - eye[3] * ry),
                _s(cx + eye[2] * rx), _s(cy + eye[3] * ry)],
               fill=PINK + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(_s(7)))
    p.img.alpha_composite(layer)


def _place_mouth(p, mouth, sx=1.0, sy=1.0, flip=False, rot=0.0, dx=0.0):
    """把**原图那张嘴**做变换后贴回来，而不是另外画一张。

    原图那张嘴画得很讲究：深红口腔、粉舌头、两颗白獠牙、细描边。用 ImageDraw
    画线怎么调都像马克笔涂鸦，跟原画风格对不上。所以抠出原嘴做翻转 / 压扁 /
    缩放——风格天然一致：翻转 = 嘴角下垂，压扁 = 抿嘴，放大 = 张嘴。

    关键顺序是「先抹掉、再贴」：
      如果只把一张缩小的嘴贴上去，原嘴比新嘴大，它的上缘和两端嘴角钩就会
      露在周围，看起来就像「表情换了但原嘴角还在」。所以先用同一张嘴的形状
      （外扩几像素、羽化）铺一层与周围一致的渐变白毛，把原嘴彻底抹掉，
      再把变换后的嘴贴到干净的毛上。
    """
    if p.src is None:
        return
    cx, cy, rx, ry = mouth
    region, mask, (x0, y0) = _mouth_shape(p, mouth)

    # 1) 抹掉原嘴
    _erase_mouth(p, mouth)

    # 2) 贴上变换后的新嘴
    patch = region.copy()
    patch.putalpha(mask.filter(ImageFilter.GaussianBlur(1.2)))
    center_x = x0 + patch.width / 2.0
    center_y = y0 + patch.height / 2.0
    if flip:
        patch = patch.transpose(Image.FLIP_TOP_BOTTOM)
    w = max(4, int(round(patch.width * sx)))
    h = max(4, int(round(patch.height * sy)))
    patch = patch.resize((w, h), Image.LANCZOS)
    if abs(rot) > 0.01:
        fill_col = _sample_white(p, cx, cy + ry * 1.70, rx * 0.55)
        patch = patch.rotate(rot, resample=Image.BICUBIC, expand=True,
                             fillcolor=fill_col + (255,))
    big = patch.resize((patch.width * SS, patch.height * SS), Image.LANCZOS)
    p.img.alpha_composite(big, (int(round((center_x + dx - patch.width / 2.0) * SS)),
                               int(round((center_y - patch.height / 2.0) * SS))))


def restore_nose(p, mouth):
    """（已不再需要）保留函数仅为兼容旧调用。"""
    return


# ---------------------------------------------------------------- 符号

def _drop(p, x, y, s, k, color):
    """水滴形状（尖端朝上）。k = 整体放大系数，用来画外描边"""
    p.polygon([(x, y - 32 * k * s), (x + 14 * k * s, y + 6 * s),
               (x - 14 * k * s, y + 6 * s)], color)
    p.ellipse(x, y + 6 * s, 14 * k * s, 14 * k * s, fill=color)


def sym_sweat(p, x, y, s=1.0):
    """汗滴：先画一圈深色再盖浅蓝。

    原来只有 3px 描边，缩到桌宠实际尺寸（150px 宽）后不到 1px，等于没有；
    浅色填充又贴在白毛/浅背景上，整颗汗就"消失"了。现在用深色描边做外框，
    任何背景上都有清晰的轮廓。
    """
    _drop(p, x, y, s, 1.18, LINE)
    _drop(p, x, y, s, 1.0, SWEAT)


def sym_anger(p, x, y, s=1.0):
    """怒气青筋：四根向外发散的短线"""
    for dx, dy in ((-20, 0), (20, 0), (0, -20), (0, 20)):
        p.line([(x, y), (x + dx * s, y + dy * s)], 8 * s, fill=RED + (255,))
    p.ellipse(x, y, 4 * s, 4 * s, fill=RED + (255,))


def sym_heart(p, x, y, s=1.0):
    p.ellipse(x - 12 * s, y - 6 * s, 12 * s, 11 * s, fill=PINK + (255,))
    p.ellipse(x + 12 * s, y - 6 * s, 12 * s, 11 * s, fill=PINK + (255,))
    p.polygon([(x - 23 * s, y + 1 * s), (x + 23 * s, y + 1 * s), (x, y + 31 * s)],
              PINK + (255,))


def sym_exclaim(p, x, y, s=1.0):
    p.line([(x, y - 32 * s), (x, y + 6 * s)], 11 * s, fill=RED + (255,))
    p.ellipse(x, y + 25 * s, 7 * s, 7 * s, fill=RED + (255,))


def sym_question(p, x, y, s=1.0):
    """问号：几乎闭合的上钩（缺口朝左下）+ 短竖 + 点。

    之前用一段 3/4 弧加一条斜线，画出来像「S」或鱼钩。
    问号的上半其实是一个接近闭合的环，缺口在左下方。
    """
    p.arc(x, y - 12 * s, 15 * s, 15 * s, 170, 460, 9 * s, fill=RED + (255,))
    p.line([(x - 2 * s, y + 1 * s), (x, y + 9 * s), (x, y + 14 * s)],
           9 * s, fill=RED + (255,))
    p.ellipse(x, y + 30 * s, 6 * s, 6 * s, fill=RED + (255,))


def sym_tear(p, x, y, s=1.0):
    """大颗眼泪：难过/委屈时浮在头顶，蓝底 + 深色描边"""
    _drop(p, x, y, s, 1.16, (56, 118, 168, 255))
    _drop(p, x, y, s, 1.0, TEAR + (255,))
    p.ellipse(x - 5 * s, y + 2 * s, 4 * s, 4 * s, fill=(255, 255, 255, 220))


def _four_point(x, y, r1, r2):
    return [(x, y - r1), (x + r2, y - r2), (x + r1, y),
            (x + r2, y + r2), (x, y + r1), (x - r2, y + r2),
            (x - r1, y), (x - r2, y - r2)]


def sym_sparkle(p, x, y, s=1.0):
    """两颗四角闪光（开心用）。金色偏浅，同样加一层深色外框保证可见"""
    for dx, dy, k in ((-30, 10, 1.0), (34, -20, 0.62)):
        sx, sy = x + dx * s, y + dy * s
        r1, r2 = 21 * k * s, 7 * k * s
        p.polygon(_four_point(sx, sy, r1 * 1.16, r2 * 1.5), LINE)
        p.polygon(_four_point(sx, sy, r1, r2), GOLD + (255,))


def sym_sleep(p, x, y, s=1.0):
    for dx, dy, sc in ((0, 0, 1.0), (19, -24, 0.74), (33, -45, 0.54)):
        zx, zy = x + dx * s, y + dy * s
        w, h = 19 * sc * s, 17 * sc * s
        p.line([(zx - w, zy - h), (zx + w, zy - h),
                (zx - w, zy + h), (zx + w, zy + h)], max(4, 6 * sc * s),
               fill=BLUE_SYM + (255,))


def _star_pts(x, y, s, k):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = (23 if i % 2 == 0 else 9) * s * k
        pts.append((x + math.cos(ang) * r, y + math.sin(ang) * r))
    return pts


def sym_star(p, x, y, s=1.0):
    """星星：金色太浅，贴在浅色背景上几乎看不见，加一圈深色描边"""
    p.polygon(_star_pts(x, y, s, 1.22), LINE)
    p.polygon(_star_pts(x, y, s, 1.0), GOLD + (255,))


# ---------------------------------------------------------------- 各表情画法

def draw_happy(p, eyes, mouth, white, sym):
    """开心：眯眼笑 + 腮红（原图的张嘴笑本来就很好看，不动嘴）"""
    # 眼睛保持原样：任何"压眼皮/加眼线"的加工都会破坏原图那双金色大眼
    for eye in eyes:
        blush(p, eye, 0.62, 0.34, 120)
    sym_sparkle(p, sym[0], sym[1], 1.35)


def draw_bitter(p, eyes, mouth, white, sym):
    """苦笑：八字眉 + 半眯眼 + 波浪嘴 + 汗滴"""
    for eye in eyes:
        brow(p, eye, mouth[0], "sad", 8)
    _place_mouth(p, mouth, sx=0.96, sy=0.82)
    sym_sweat(p, sym[0], sym[1], 1.55)


def draw_angry(p, eyes, mouth, white, sym):
    """生气：V 怒眉 + 眼皮压下瞪视 + 撇嘴 + 怒气青筋"""
    for eye in eyes:
        brow(p, eye, mouth[0], "angry", 11)
    _erase_mouth(p, mouth)
    mouth_frown(p, mouth, half=31, y=3, bend=-17, thick=9)
    sym_anger(p, sym[0], sym[1], 1.55)


def draw_sad(p, eyes, mouth, white, sym):
    """难过：深撇嘴 + 两条从眼角流下来的泪痕（哭出来的样子）"""
    for eye in eyes:
        brow(p, eye, mouth[0], "sad", 9)
    _erase_mouth(p, mouth)
    mouth_frown(p, mouth, half=27, y=6, bend=-19, thick=8)
    tear_streak(p, eyes[0], side=1, length=52, width=5)
    tear_streak(p, eyes[1], side=-1, length=46, width=5)
    sym_tear(p, sym[0], sym[1], 1.25)


def draw_shy(p, eyes, mouth, white, sym):
    """害羞：大面积腮红 + 头顶爱心（眼睛保持原样）"""
    for eye in eyes:
        blush(p, eye, 0.80, 0.44, 160)
    _place_mouth(p, mouth, sx=0.52, sy=0.52)
    sym_heart(p, sym[0], sym[1], 1.50)


def draw_surprised(p, eyes, mouth, white, sym):
    """惊讶：眉毛抬高 + 眼睛加高光 + O 嘴 + 感叹号"""
    for eye in eyes:
        brow(p, eye, mouth[0], "raised", 9)
        eye_hilight(p, eye, 0.42)
    _place_mouth(p, mouth, sx=0.84, sy=1.14)
    sym_exclaim(p, sym[0], sym[1], 1.52)


def draw_smug(p, eyes, mouth, white, sym):
    """得意：一只眼眯起来 + 单边挑眉 + 嘴角上翘 + 星星"""
    brow(p, eyes[0], mouth[0], "raised", 9)
    brow(p, eyes[1], mouth[0], "flat", 9)
    cx, cy = mouth[0], mouth[1]
    _place_mouth(p, mouth, sx=0.90, dx=-5)
    sym_star(p, sym[0], sym[1], 1.40)


def draw_confused(p, eyes, mouth, white, sym):
    """困惑：一高一低眉 + 歪嘴 + 问号"""
    brow(p, eyes[0], mouth[0], "one_up", 9)
    brow(p, eyes[1], mouth[0], "one_up", 9)
    _erase_mouth(p, mouth)
    mouth_wave(p, mouth, half=26, y=1, amp=6.0, thick=8, cycles=1.6, tilt=9)
    sym_question(p, sym[0], sym[1], 1.50)


def draw_sleepy(p, eyes, mouth, white, sym):
    """困倦：眼皮几乎闭上 + 平眉 + 小 o 嘴 + Zzz"""
    for eye in eyes:
        brow(p, eye, mouth[0], "flat", 8)
    _erase_mouth(p, mouth)
    cy_ = mouth[1]
    p.ellipse(mouth[0], cy_ + 4, 17, 24, fill=(150, 60, 70, 255),
              outline=MOUTH_INK, width=6)
    p.ellipse(mouth[0], cy_ + 18, 10, 7, fill=(228, 124, 136, 255))
    # 眼袋：眼下两道柔和的下弧，是「困」最直观的信号（眼睛本身不动）
    for eye in eyes:
        p.arc(eye[0], eye[1] + eye[3] * 1.12, eye[2] * 0.70, eye[3] * 0.36,
              196, 344, 9, fill=(98, 126, 148, 215))
        p.arc(eye[0], eye[1] + eye[3] * 1.32, eye[2] * 0.50, eye[3] * 0.22,
              198, 342, 5, fill=(114, 140, 158, 150))
    sym_sleep(p, sym[0], sym[1] + 4, 1.62)


def draw_excited(p, eyes, mouth, white, sym):
    """兴奋：大眼高光 + 张嘴大笑 + 星星"""
    for eye in eyes:
        brow(p, eye, mouth[0], "raised", 10)
        eye_hilight(p, eye, 0.50)
        eye_hilight(p, (eye[0] + eye[2] * 0.42, eye[1] + eye[3] * 0.30,
                        eye[2], eye[3]), 0.26)
    _place_mouth(p, mouth, sx=1.06, sy=1.16)
    sym_star(p, sym[0], sym[1], 1.50)


def draw_pout(p, eyes, mouth, white, sym):
    """委屈：ω 形撅嘴 + 鼓起来的腮帮 + 眼角泪光（嘴上不服气的那种委屈）"""
    for eye in eyes:
        brow(p, eye, mouth[0], "sad", 9)
        # 下眼睑的泪光
        p.arc(eye[0], eye[1] + eye[3] * 0.42, eye[2] * 0.66, eye[3] * 0.50,
              30, 150, 5, fill=(152, 212, 242, 210))
    # 腮帮用「更靠外、更圆」的淡腮红表达，别用大块实心椭圆
    for eye, side in ((eyes[0], -1), (eyes[1], 1)):
        cheek_puff(p, eye, side=side, rx=0.46, ry=0.30, alpha=95)
    _erase_mouth(p, mouth)
    mouth_omega(p, mouth, half=20, y=6, amp=8, thick=9)
    tx = eyes[1][0] + eyes[1][2] * 0.66
    ty = eyes[1][1] + eyes[1][3] * 1.12
    p.polygon([(tx, ty - 20), (tx + 9, ty + 6), (tx - 9, ty + 6)], TEAR + (255,))
    p.ellipse(tx, ty + 6, 9, 9, fill=TEAR + (255,))
    sym_tear(p, sym[0], sym[1], 1.20)


DRAWERS = {
    "happy": draw_happy,
    "bitter": draw_bitter,
    "angry": draw_angry,
    "sad": draw_sad,
    "shy": draw_shy,
    "surprised": draw_surprised,
    "smug": draw_smug,
    "confused": draw_confused,
    "sleepy": draw_sleepy,
    "excited": draw_excited,
    "pout": draw_pout,
}


def arg_value(name, default=None):
    if name in sys.argv:
        index = sys.argv.index(name)
        if index + 1 < len(sys.argv) and not sys.argv[index + 1].startswith("--"):
            return sys.argv[index + 1]
    return default


def main():
    char_id = arg_value("--character") or active_id() or "凨逸"
    root = char_dir(char_id)
    sprite_path = os.path.join(root, "sprite.png")
    face_path = os.path.join(root, "face", "face.json")
    if not (os.path.exists(sprite_path) and os.path.exists(face_path)):
        print(f"[ERROR] 缺少 sprite.png 或 face/face.json：{root}")
        return 1

    sprite = Image.open(sprite_path).convert("RGBA")
    face = json.load(open(face_path, encoding="utf-8"))
    W, H = sprite.size
    pts = face["points"]
    eyes = [(p["cx"], p["cy"], p["rx"], p["ry"]) for p in pts]
    # 嘴：两眼中点下方（按眼部比例推算）
    eye_cx = (eyes[0][0] + eyes[1][0]) / 2.0
    eye_cy = (eyes[0][1] + eyes[1][1]) / 2.0
    mouth = (eye_cx + 4, eye_cy + 91, 41, 25)
    # 符号位置：两耳之间的头顶正上方。
    # 之前是「右眼外侧 2.9rx」，那个点正好落在右耳上，符号被画成耳钉的样子，
    # 缩小到桌宠尺寸后基本看不见。改成从额头正中往上找头部轮廓顶点，
    # 再在顶点上方留一段距离——那里是两耳之间的凹陷空白，符号浮在头顶上，
    # 不和耳朵、脸、尾巴重叠，任何角色都成立。
    face_cx = (eyes[0][0] + eyes[1][0]) / 2.0
    forehead_top = int(eyes[0][1] - eyes[0][3] * 2.0)
    for _y in range(0, max(1, int(eyes[0][1] - eyes[0][3] * 1.2))):
        if sprite.getpixel((int(face_cx), _y))[3] > 40:
            forehead_top = _y
            break
    sym = (face_cx + eyes[0][2] * 0.55, forehead_top - eyes[0][3] * 0.95)
    # 脸部裁切框边长：两眼间距的 1.7 倍，刚好装下两只眼睛和嘴
    facesize = abs(eyes[1][0] - eyes[0][0]) * 1.7
    fur = tuple(face.get("fur_color") or FUR)

    # 采样嘴下方的白毛色，用于盖住原嘴
    px = sprite.load()
    samples = []
    for dy in (70, 84, 96):
        for dx in (-20, 0, 20):
            x, y = int(mouth[0] + dx), int(mouth[1] + dy)
            if 0 <= x < W and 0 <= y < H:
                r, g, b, a = px[x, y]
                if a > 200 and r > 200 and g > 195:
                    samples.append((r, g, b))
    white = (tuple(sum(c[i] for c in samples) // len(samples) for i in range(3))
             if samples else (250, 248, 244))

    # 脸部 bbox：以眼睛、嘴、符号为中心留出余量
    bx0 = int(min(eyes[0][0] - eyes[0][2] * 1.95, mouth[0] - mouth[2] * 2.2))
    by0 = int(min(eyes[0][1] - eyes[0][3] * 2.1, sym[1] - eyes[0][3] * 1.55))
    bx1 = int(max(eyes[1][0] + eyes[1][2] * 1.95, sym[0] + eyes[0][2] * 1.55))
    by1 = int(max(eyes[1][1] + eyes[1][3] * 1.7, mouth[1] + mouth[3] * 1.9))
    bx0, by0 = max(0, bx0), max(0, by0)
    bx1, by1 = min(W, bx1), min(H, by1)
    box = (bx0, by0, bx1, by1)

    out_dir = os.path.join(root, "expressions")
    os.makedirs(out_dir, exist_ok=True)
    index = {}
    for name, drawer in DRAWERS.items():
        painter = Painter((W, H), fur, sprite)
        drawer(painter, eyes, mouth, white + (255,), sym)
        layer = painter.result(box)
        path = os.path.join(out_dir, f"{name}.png")
        layer.save(path)
        index[name] = {"label": LABELS.get(name, name),
                       "bbox": [bx0, by0, layer.width, layer.height],
                       "face": [round(eye_cx, 1),
                                round(eye_cy + eyes[0][3] * 0.85, 1),
                                round(facesize, 1)]}
        print(f"✅ {LABELS.get(name, name):<4} -> {os.path.relpath(path, BASE_DIR)}")

    with open(os.path.join(out_dir, "index.json"), "w", encoding="utf-8") as handle:
        json.dump({"sprite_size": [W, H], "items": index}, handle,
                  ensure_ascii=False, indent=2)
    print(f"脸部 bbox = {box}  嘴 = {mouth}  符号 = {sym}  白毛采样色 = {white}")

    if "--preview" in sys.argv:
        cols = 4
        rows = (len(index) + cols - 1) // cols
        zoom = 1.7
        cw = int((box[2] - box[0]) * zoom)
        ch = int((box[3] - box[1]) * zoom)
        sheet = Image.new("RGB", (cw * cols, ch * rows), (238, 243, 248))
        for i, name in enumerate(index):
            base = sprite.crop(box).convert("RGBA")
            layer = Image.open(os.path.join(out_dir, f"{name}.png")).convert("RGBA")
            base.alpha_composite(layer)
            bg = Image.new("RGBA", base.size, (255, 255, 255, 255))
            bg.alpha_composite(base)
            tile = bg.convert("RGB").resize((cw, ch), Image.LANCZOS)
            d = ImageDraw.Draw(tile)
            d.text((8, 6), LABELS.get(name, name), fill=(180, 0, 0))
            sheet.paste(tile, ((i % cols) * cw, (i // cols) * ch))
        preview = os.path.join(BASE_DIR, "assets", "_expressions_preview.png")
        sheet.save(preview)
        print(f"预览：{os.path.relpath(preview, BASE_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
