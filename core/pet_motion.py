# -*- coding: utf-8 -*-
"""桌宠的动态形体：把一张静态立绘「演」成有弹性的活物。

只做数值计算，不碰 Qt：每帧算出 (x, y, scale_x, scale_y, angle)，
由 desktop_pet.py 用 QPainter 画出来。好处是动画手感可以离线调参、单测。

手感来自二阶弹簧（欠阻尼）：所有形变都不是线性插值，而是被"推"一下
再自然回弹，所以落地会压扁、回弹会轻微过冲，看起来 Q 弹。
"""

import math
import random
import time

# 弹簧参数：刚度越大回弹越快，阻尼越小余振越久。
# 待机时用高阻尼（跟随呼吸，不抖），被"打"一下之后切低阻尼（回弹多次，才够 Q 弹）。
STIFFNESS = 210.0
IDLE_DAMPING = 11.0     # 待机跟随
BOUNCE_DAMPING = 4.6    # 冲击后的余振
BOUNCE_WINDOW = 1.4     # 冲击后维持低阻尼的时长

# 形变安全范围，防止拉得太夸张把立绘拉变形
SX_MIN, SX_MAX = 0.74, 1.25
SY_MIN, SY_MAX = 0.68, 1.19

ANGLE_LIMIT = 6.0

GRAVITY = 1500.0        # px/s²
JUMP_SPEED = 425.0      # px/s
INERTIA_DECAY = 0.82    # 松手后每帧速度衰减
INERTIA_STOP = 18.0     # px/s，低于这个速度就停
WALL_BOUNCE = 0.45

# 甩出去（轻物理）：松手速度够大就进入抛物线飞行，落地弹一下再停住。
# 只是「被甩的那一下」讲物理，停下后仍像原来一样想放哪就放哪。
THROW_MIN = 420.0        # px/s，低于这个速度只当普通挪动
FLOOR_BOUNCE = 0.42      # 落地反弹系数
THROW_FRICTION = 0.84    # 每弹一次横向速度衰减
AIR_DRAG = 0.994         # 飞行时每 1/60 秒的横向空气阻力
EDGE_SNAP = 34           # 停在离屏幕边缘这么近时吸附贴边

# ---------------------------------------------------------------- 动作库
# 每个动作是一个函数 (motion, 经过秒数, 总时长)，逐帧改 spin / target / idle 偏移。
# 用函数而不是关键帧表：动作之间能共享相位衰减、可以写数学曲线。


def _bow(m, t, dur):
    """鞠躬：弯下去、停一下、再起身。

    用 bend 把腰线以上压短（正面视角的"折腰"），比整只压扁像鞠躬，
    也完全连续，不用额外资源。
    """
    if t < 0.3:
        p = t / 0.3
    elif t < 1.0:
        p = 1.0
    else:
        p = max(0.0, 1.0 - (t - 1.0) / (dur - 1.0))
    ease = p * p * (3.0 - 2.0 * p)          # 先快后慢，弯到底有个"顿"的停顿感

    m.spin = 3.0 * ease
    m.bend = 0.75 * ease
    m.scale_y.target = 1.0
    m.scale_x.target = 1.0
    m.idle_y = 2.0 * ease


def _hop_twice(m, t, dur):
    """连蹦两下"""
    if t < 0.02:
        m.jump(0.95)
    elif 0.70 <= t < 0.72:
        m.jump(0.8)


def _shake_head(m, t, dur):
    """摇头：高频小幅左右摆"""
    fade = max(0.0, 1.0 - t / dur)
    m.spin = 7.0 * math.sin(t * 26.0) * fade


def _stretch(m, t, dur):
    """伸懒腰：拉长变窄 + 向上顶，再慢慢回正"""
    if t < 0.45:
        p = t / 0.45
    else:
        p = max(0.0, 1.0 - (t - 0.45) / (dur - 0.45))
    m.scale_y.target = 1.0 + 0.12 * p
    m.scale_x.target = 1.0 - 0.07 * p
    m.idle_y = -6.0 * p


def _stomp(m, t, dur):
    """跺脚：短促地蹬两下，带点凶狠的小抖动（生气）"""
    if t < 0.02:
        m.jump(0.55)
    elif 0.28 <= t < 0.30:
        m.jump(0.55)
    elif 0.56 <= t < 0.58:
        m.jump(0.32)
    fade = max(0.0, 1.0 - t / dur)
    m.spin = 4.0 * math.sin(t * 22.0) * fade


def _droop(m, t, dur):
    """垂头丧气：整体往下沉、微微前倾，再慢慢回正（难过）"""
    if t < 0.35:
        p = t / 0.35
    else:
        p = max(0.0, 1.0 - (t - 0.35) / max(0.01, dur - 0.35))
    m.idle_y = 7.0 * p
    m.scale_y.target = 1.0 - 0.05 * p
    m.scale_x.target = 1.0 + 0.03 * p
    m.spin = -2.0 * p


def _startle(m, t, dur):
    """受惊：猛地向上一跳，再快速弹回（惊讶）"""
    if t < 0.02:
        m.jump(1.15)
    elif 0.45 <= t < 0.47:
        m.jump(0.30)
    fade = max(0.0, 1.0 - t / dur)
    m.scale_x.target = 1.0 + 0.05 * fade


def _sway(m, t, dur):
    """扭捏：小幅左右摆，幅度渐弱（害羞）"""
    fade = max(0.0, 1.0 - t / dur)
    m.spin = 5.0 * math.sin(t * 9.0) * fade
    m.idle_x = 2.0 * math.sin(t * 9.0) * fade


def _tilt(m, t, dur):
    """歪头：慢慢歪过去停一下，再歪回来（困惑）"""
    peak = dur * 0.62
    p = min(1.0, t / 0.32) if t < peak else max(0.0, 1.0 - (t - peak) / max(0.01, dur - peak))
    m.spin = 9.0 * p
    m.idle_x = 2.0 * p


def _nod_off(m, t, dur):
    """打瞌睡：头一点点沉下去，猛地惊醒弹一下（困倦）"""
    if t < 0.60:
        p = t / 0.60
        m.idle_y = 8.0 * p
        m.scale_y.target = 1.0 - 0.045 * p
        m.spin = 4.0 * p
    elif t < 0.64:
        m.jump(0.55)
    else:
        p = max(0.0, 1.0 - (t - 0.64) / max(0.01, dur - 0.64))
        m.idle_y = 2.0 * p


def _puff(m, t, dur):
    """得意：挺胸拔高一点，带点小晃（得意）"""
    p = math.sin(min(1.0, t / dur) * math.pi)
    m.scale_y.target = 1.0 + 0.075 * p
    m.scale_x.target = 1.0 + 0.03 * p
    m.idle_y = -4.0 * p
    m.spin = 3.0 * p


def _wag_tail(m, t, dur):
    """摇尾巴：身体小幅左右晃，频率偏快，幅度渐弱。

    在骨骼层里尾巴本身会跟着 turn 摆动，这里只给身体一个轻推，
    两条叠加起来才像"尾巴带动身体"，而不是整只宠物在摇。
    """
    fade = max(0.0, 1.0 - t / dur)
    m.idle_x = 2.4 * math.sin(t * 13.0) * fade
    m.spin = 2.2 * math.sin(t * 13.0) * fade


def _ear_twitch(m, t, dur):
    """抖耳朵：两下很短的抖动，其余时间不动（耳朵对声音的反应）"""
    if t < 0.16:
        m.spin = 3.5 * math.sin(t * 48.0)
    elif 0.26 <= t < 0.40:
        m.spin = 2.2 * math.sin((t - 0.26) * 48.0)


def _nod(m, t, dur):
    """点头：往下沉两下，幅度小、节奏稳（"嗯""懂了"）"""
    phase = t / max(0.01, dur)
    if phase < 0.5:
        p = math.sin(phase * 2.0 * math.pi)
    else:
        p = 0.45 * math.sin((phase - 0.5) * 2.0 * math.pi)
    if p > 0:
        m.idle_y = 4.5 * p
        m.scale_y.target = 1.0 - 0.022 * p


# 名字 -> (动作函数, 时长秒)
# 用户要求「不要晃动、只要 Q 弹」：待机只保留原地挤压/拉伸（Q 弹），
# 不做位置摇摆、不歪头、不随机乱蹦。
# 恢复方法：在 _idle_pose 里加回 idle_x/y 与 angle。
ACTIONS = {
    "bow": (_bow, 1.5),
    "hop_twice": (_hop_twice, 1.4),
    "shake_head": (_shake_head, 1.0),
    "stretch": (_stretch, 1.3),
    # 表情配套动作（不放进菜单，点表情时内部调用）
    "stomp": (_stomp, 0.9),
    "droop": (_droop, 1.5),
    "startle": (_startle, 0.9),
    "sway": (_sway, 1.1),
    "tilt": (_tilt, 1.3),
    "nod_off": (_nod_off, 1.6),
    "puff": (_puff, 1.2),
    # 对话标签专用的轻动作：幅度小、不打断正在进行的待机
    "wag_tail": (_wag_tail, 1.0),
    "ear_twitch": (_ear_twitch, 0.5),
    "nod": (_nod, 0.9),
}

# 给菜单用的中文名
ACTION_LABELS = {
    "bow": "鞠躬",
    "hop_twice": "蹦两下",
    "shake_head": "摇头",
    "stretch": "伸懒腰",
}


class Spring:
    """二阶弹簧：给 impulse 一个速度冲击，它会带过冲地回到 target"""

    __slots__ = ("value", "target", "velocity", "stiffness", "damping", "idle_damping")

    def __init__(self, value=1.0, stiffness=STIFFNESS, damping=IDLE_DAMPING):
        self.value = value
        self.target = value
        self.velocity = 0.0
        self.stiffness = stiffness
        self.damping = damping
        self.idle_damping = damping

    def push(self, impulse, damping=None):
        """给一个速度冲击；顺手把阻尼换成"很弹"的那一档"""
        self.velocity += impulse
        if damping is not None:
            self.damping = damping

    def update(self, dt, lo=None, hi=None):
        accel = (self.target - self.value) * self.stiffness - self.velocity * self.damping
        self.velocity += accel * dt
        self.value += self.velocity * dt
        # 触到形变边界时反弹一点，而不是硬卡在边界上等弹簧把它拉回来
        if lo is not None and self.value < lo:
            self.value = lo
            if self.velocity < 0:
                self.velocity = -self.velocity * 0.32
        elif hi is not None and self.value > hi:
            self.value = hi
            if self.velocity > 0:
                self.velocity = -self.velocity * 0.32
        return self.value


class Frame:
    """一帧的绘制参数"""

    __slots__ = ("x", "y", "scale_x", "scale_y", "angle", "spin", "bend",
                 "rest_x", "rest_y", "draw_dx", "draw_dy")

    def __init__(self, x, y, scale_x, scale_y, angle, rest_x, rest_y,
                 draw_dx=0.0, draw_dy=0.0, spin=0.0, bend=0.0):
        self.x = x
        self.y = y
        self.scale_x = scale_x
        self.scale_y = scale_y
        self.angle = angle
        self.rest_x = rest_x
        self.rest_y = rest_y
        # 只影响绘制、不移动窗口的小幅浮动：待机时窗口不动，重绘更跟得上
        self.draw_dx = draw_dx
        self.draw_dy = draw_dy
        # 动作旋转：鞠躬这类"摆姿势"的角度，不走弹簧、不受 ANGLE_LIMIT 限制
        self.spin = spin
        # 折腰强度 0~1：腰线以上压短加宽，用来做正面视角的鞠躬
        self.bend = bend


class PetMotion:
    """桌宠的物理状态机。

    坐标系与窗口一致：x/y 是窗口左上角，rest_x/rest_y 是不含跳跃偏移的静止位置
    （拖拽和保存位置都用它，避免把跳跃高度存进配置文件）。
    """

    def __init__(self, x, y, width, height, screen=None):
        self.rest_x = float(x)
        self.rest_y = float(y)
        self.x = float(x)
        self.y = float(y)
        self.width = width
        self.height = height

        self.scale_x = Spring(1.0)
        self.scale_y = Spring(1.0)
        self.angle = Spring(0.0, stiffness=130.0, damping=10.5)

        self.jump_offset = 0.0
        self.jump_speed = 0.0
        self.airborne = False
        self.spin = 0.0
        self.bend = 0.0
        self.action = None
        self._action_t = 0.0
        # 当前该显示哪张姿势图：动作函数可以延迟/提前设置它，控制换图时机
        self.pose_key = None
        self.idle_x = 0.0
        self.idle_y = 0.0

        self.vel_x = 0.0
        self.vel_y = 0.0
        self.dragging = False

        self.time = 0.0
        self._breath = random.uniform(0, math.tau)
        self._idle_at = self.time + random.uniform(6.0, 12.0)

        self._bounce_until = 0.0
        self._shake_until = 0.0
        self._shake_amp = 0.0
        self._stretch_until = 0.0
        self._wag_until = 0.0
        self._drag_vel_x = 0.0
        self._drag_vel_y = 0.0
        self._last_drag_x = self.rest_x
        self._last_drag_y = self.rest_y
        self._last_drag_t = 0.0
        self.throwing = False

        self.screen = screen

    # ---------------------------------------------------------------- 外部事件

    def begin_drag(self):
        self.dragging = True
        self.idle_x = self.idle_y = 0.0
        self.jump_offset = 0.0
        self.jump_speed = 0.0
        self.airborne = False
        self.spin = 0.0
        self.bend = 0.0
        self.action = None
        self.pose_key = None
        self._action_t = 0.0
        self.vel_x = self.vel_y = 0.0
        self.throwing = False
        self._last_drag_x = self.rest_x
        self._last_drag_y = self.rest_y
        self._last_drag_t = 0.0

    def drag_to(self, x, y):
        """拖拽跟手：窗口跟着鼠标走，同时用「位移/时间」算真实速度。

        以前是乘 60 假定每次事件隔 1/60 秒，鼠标回报率高的时候速度会算大好几倍，
        甩出去就飞得离谱。改成用时间戳算，跟手感和抛掷力度都可控。
        """
        now = time.perf_counter()
        dt = (now - self._last_drag_t) if self._last_drag_t else (1.0 / 60.0)
        dt = max(1.0 / 240.0, min(dt, 0.12))
        self.idle_x = self.idle_y = 0.0
        self._drag_vel_x = (x - self._last_drag_x) / dt
        self._drag_vel_y = (y - self._last_drag_y) / dt
        self._last_drag_x = float(x)
        self._last_drag_y = float(y)
        self._last_drag_t = now
        self.rest_x = float(x)
        self.rest_y = float(y)
        self.x = float(x)
        self.y = float(y)

    def end_drag(self):
        """松手：轻轻放下就留在原地；用力甩出去就走一段抛物线 + 落地回弹"""
        self.dragging = False
        vx = max(-1600.0, min(1600.0, self._drag_vel_x))
        vy = max(-1600.0, min(1600.0, self._drag_vel_y))
        if math.hypot(vx, vy) >= THROW_MIN:
            self.vel_x, self.vel_y = vx * 0.82, vy * 0.82
            self.throwing = True
            self.angle.target = max(-ANGLE_LIMIT, min(ANGLE_LIMIT, -vx * 0.006))
        else:
            self.throwing = False
            self.vel_x = max(-900.0, min(900.0, vx))
            self.vel_y = 0.0

    def _apply_flight(self, dt):
        """被甩出去之后的抛物线：重力下坠 → 撞墙反弹 → 落地压扁 → 停住"""
        self.vel_y += GRAVITY * dt
        # 轻微空气阻力：否则会贴着左右墙来回弹个没完，像弹力球
        self.vel_x *= AIR_DRAG ** (dt * 60.0)
        self.rest_x += self.vel_x * dt
        self.rest_y += self.vel_y * dt
        # 飞行中身体顺着速度方向倾倒，比直挺挺飞自然
        self.angle.target = max(-ANGLE_LIMIT, min(ANGLE_LIMIT, -self.vel_x * 0.006))

        if self.screen is None:
            self.throwing = False
            return
        left = self.screen.left()
        right = self.screen.right() - self.width
        floor = self.screen.bottom() - self.height

        if self.rest_x < left or self.rest_x > right:
            self.rest_x = max(left, min(self.rest_x, right))
            self.vel_x = -self.vel_x * WALL_BOUNCE
            self.scale_x.push(-abs(self.vel_x) * 0.004)

        # 撞到屏幕顶端就弹回来，别让宠物飞到看不见的地方
        top = self.screen.top()
        if self.rest_y < top:
            self.rest_y = float(top)
            if self.vel_y < 0:
                self.vel_y = -self.vel_y * 0.35

        if self.rest_y >= floor:
            self.rest_y = floor
            if abs(self.vel_y) > 280:
                self.vel_y = -abs(self.vel_y) * FLOOR_BOUNCE
                self.vel_x *= THROW_FRICTION
                impact = min(1.0, abs(self.vel_y) / 900.0)
                self._impact(1.0 - 0.26 * impact, 1.0 + 0.20 * impact)
            else:
                self._land()

        # 只有「站在地上」才判停：飞在最高点时速度也接近 0，
        # 不加这个条件会停在半空里。
        on_floor = self.rest_y >= floor - 0.5
        if on_floor and abs(self.vel_x) < 20 and abs(self.vel_y) < 60:
            self._land()

    def _land(self):
        """落地停住：压一下、清速度、贴边吸附，然后回到可以被随手摆放的状态"""
        self.throwing = False
        self.vel_x = 0.0
        self.vel_y = 0.0
        self._impact(0.90, 1.07)
        if self.screen is not None:
            left = self.screen.left()
            right = self.screen.right() - self.width
            if self.rest_x - left <= EDGE_SNAP:
                self.rest_x = float(left)
            elif right - self.rest_x <= EDGE_SNAP:
                self.rest_x = float(right)

    def jump(self, strength=1.0):
        if self.airborne:
            return
        self.airborne = True
        self.jump_speed = -JUMP_SPEED * strength
        # 起跳瞬间拉长变窄，落地再压扁变宽，一条完整的 squash & stretch
        self._impact(1.0 + 0.16 * strength, 1.0 - 0.12 * strength)

    def _impact(self, scale_y, scale_x):
        """把形变直接"摆"到指定姿态，再交给低阻尼弹簧弹回来。

        直接设值而不是给速度冲量：幅度可控（想要的压扁量就是压扁量），
        回弹的余振次数由 BOUNCE_DAMPING 决定，两个维度互不干扰。
        """
        self._bounce_until = self.time + BOUNCE_WINDOW
        self.scale_y.value = scale_y
        self.scale_y.velocity = 0.0
        self.scale_y.damping = BOUNCE_DAMPING
        self.scale_x.value = scale_x
        self.scale_x.velocity = 0.0
        self.scale_x.damping = BOUNCE_DAMPING

    def squash(self, strength=1.0):
        """原地压扁再弹回（没有起跳的轻反应）"""
        self._impact(1.0 - 0.24 * strength, 1.0 + 0.19 * strength)

    def play(self, action):
        """把模型给的动作标签翻译成动作；不在动作库里的退回即时形变"""
        if action in ACTIONS:
            self.action = action
            self._action_t = 0.0
            return
        now = self.time
        if action in ("hop", "jump", "happy", "joy", "wave"):
            self.jump(1.0 if action in ("hop", "jump") else 0.75)
        elif action in ("shake_head", "angry", "surprised"):
            self._shake_until = now + 0.9
            self._shake_amp = 8.0
        elif action in ("wag_tail", "shy", "curious"):
            self._wag_until = now + 1.4
            self.squash(0.6)
        elif action in ("sleepy", "stretch"):
            self._stretch_until = now + 1.4
        elif action in ("nod",):
            self._impact(0.92, 1.05)
        elif action in ("ear_twitch",):
            self.angle.push(2.5)
        else:
            self.squash(0.5)

    # ---------------------------------------------------------------- 每帧推进

    def update(self, dt, cursor=None, center=None):
        dt = max(0.008, min(dt, 0.05))
        self.time += dt
        now = self.time

        # ---- 拖拽：跟手 + 被拎起来的拉伸
        if self.dragging:
            self.idle_x = self.idle_y = 0.0
            self.scale_x.target = 0.96
            self.scale_y.target = 1.06
            lean = max(-ANGLE_LIMIT, min(ANGLE_LIMIT, -self._drag_vel_x * 0.010))
            self.angle.target = lean
        elif self.throwing:
            self._apply_flight(dt)
        else:
            self._idle_pose(now, cursor, center)
            self._apply_inertia(dt)

        self._advance_action(dt)
        self._apply_jump(dt)
        self._apply_shake(now)

        # 余振结束就切回待机阻尼，否则呼吸也会跟着抖个不停
        if now >= self._bounce_until:
            for spring in (self.scale_x, self.scale_y):
                if spring.damping != spring.idle_damping:
                    spring.damping = spring.idle_damping

        # 形变范围在弹簧内部处理（触界反弹），不会出现“卡住再跳”的突兀感
        sx = self.scale_x.update(dt, SX_MIN, SX_MAX)
        sy = self.scale_y.update(dt, SY_MIN, SY_MAX)
        ang = self.angle.update(dt, -ANGLE_LIMIT, ANGLE_LIMIT)

        # 跳跃是真实位移（幅度大，靠移动窗口实现），待机浮动只做绘制偏移
        self.x = self.rest_x
        self.y = self.rest_y + self.jump_offset
        return Frame(
            self.x, self.y, sx, sy, ang, self.rest_x, self.rest_y,
            self.idle_x, self.idle_y, self.spin, self.bend,
        )

    # ---------------------------------------------------------------- 内部实现

    def _idle_pose(self, now, cursor, center):
        """原地 Q 弹：只保留挤压/拉伸的软弹感，不做任何位置摇摆。

        用户要求「不要晃动、只要 Q 弹」：不左右上下挪、不歪头、不乱蹦，
        保留呼吸式的一鼓一缩，加上被戳/拖动时由 Spring 给出的弹性回弹。
        """
        breath = math.sin(now * 1.85 + self._breath)
        # Q 弹的主体就是这一鼓一缩：原地缩放，不产生任何位移
        sx = 1.0 + breath * 0.020
        sy = 1.0 - breath * 0.020
        # 固定不晃
        self.idle_x = 0.0
        self.idle_y = 0.0
        angle_target = 0.0

        if cursor is not None and center is not None:
            dx = cursor.x() - center[0]
            dy = cursor.y() - center[1]
            distance = math.hypot(dx, dy)
            if distance < 160:
                # 鼠标靠近时轻轻鼓一下（Q 弹反馈），但不歪头、不挪位置
                closeness = 1.0 - distance / 160.0
                sx += closeness * 0.018
                sy += closeness * 0.009

        self.scale_x.target = max(SX_MIN, min(SX_MAX, sx))
        self.scale_y.target = max(SY_MIN, min(SY_MAX, sy))
        self.angle.target = max(-ANGLE_LIMIT, min(ANGLE_LIMIT, angle_target))

    def _idle_action(self):
        roll = random.random()
        if roll < 0.45:
            self.jump(0.5)
        elif roll < 0.72:
            self.squash(0.45)
        else:
            self.angle.push(random.choice((-3.5, 3.5)))

    def _apply_inertia(self, dt):
        if abs(self.vel_x) < INERTIA_STOP:
            self.vel_x = 0.0
            return

        self.rest_x += self.vel_x * dt
        self.vel_x *= INERTIA_DECAY ** (dt * 60.0)

        if self.screen is not None:
            left = self.screen.left()
            right = self.screen.right() - self.width
            if self.rest_x < left or self.rest_x > right:
                self.rest_x = max(left, min(self.rest_x, right))
                self.vel_x = -self.vel_x * WALL_BOUNCE
                self.scale_x.push(-abs(self.vel_x) * 0.004)

    def _advance_action(self, dt):
        if not self.action:
            self.pose_key = None
            return
        func, duration = ACTIONS[self.action]
        self._action_t += dt
        if self._action_t >= duration:
            self.spin = 0.0
            self.bend = 0.0
            self.action = None
            self.pose_key = None
            return
        # 默认动作一开始就换图；动作函数可以改 pose_key 控制换图时机
        # （比如鞠躬要弯到一半才换成弯腰图，否则像原地换了个人）
        self.pose_key = self.action
        func(self, self._action_t, duration)

    def _apply_jump(self, dt):
        if not self.airborne:
            return
        self.jump_speed += GRAVITY * dt
        self.jump_offset += self.jump_speed * dt
        if self.jump_offset >= 0.0:
            # 落地：压扁一下再弹回来，这是"Q 弹"的关键帧
            impact = min(1.0, abs(self.jump_speed) / 700.0)
            self.jump_offset = 0.0
            self.jump_speed = 0.0
            self.airborne = False
            self._impact(1.0 - 0.34 * impact, 1.0 + 0.26 * impact)

    def _apply_shake(self, now):
        if now < self._shake_until:
            remain = (self._shake_until - now) / 0.9
            self.angle.value += math.sin(now * 26.0) * self._shake_amp * remain * 0.5
