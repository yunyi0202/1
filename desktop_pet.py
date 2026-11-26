# -*- coding: utf-8 -*-
"""Q 版桌面悬浮窗（角色由 assets/oc_config.json 决定）。

功能：
- 透明、无边框、始终置顶的桌宠窗口，可拖动
- 单击触发互动台词，双击打开聊天窗口
- 复用本地 llama.cpp + Qwen2.5 对话，带持久化记忆
- 启动时自动拉起本地模型服务，退出时关闭自己启动的服务
"""

import atexit
import faulthandler
import functools
import html
import json
import logging
import os
import random
import subprocess
import sys
import time
import traceback

from PyQt6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QCursor, QIcon, QPainter, QPixmap, QTextCursor
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from core import llama_runtime, speech  # noqa: E402
from core.emotion_tags import clean_preview, emoji_for, ensure_tags, split_tags  # noqa: E402
from core.llm_bridge import ChatEngine, is_real_turn  # noqa: E402
from core.oc_profile import (  # noqa: E402
    build_system_prompt,
    find_poses,
    find_sprite,
    load_character_config,
    pet_title,
    slug,
)
from core.oc_profile import load_config as load_oc_config  # noqa: E402
from core.pet_motion import ACTIONS, ACTION_LABELS, PetMotion  # noqa: E402
from core.reply_polish import polish  # noqa: E402
from interaction.pet_interaction import get_random_interaction  # noqa: E402
from memory import chat_summary, long_term  # noqa: E402
from memory.chat_memory import (  # noqa: E402
    get_context,
    get_recent_chat,
    init_memory,
    save_chat,
    set_memory_file,
)

STATE_PATH = os.path.join(BASE_DIR, "assets", "pet_window_state.json")
PORTRAIT_HINT = os.path.join(BASE_DIR, "assets", "oc_portraits")
LOG_DIR = os.path.join(BASE_DIR, "logs")
LOG_PATH = os.path.join(LOG_DIR, "desktop_pet.log")

# 桌面图标一格 ≈ IconSpacing 1128 twips ≈ 75 逻辑像素（Qt 逻辑坐标，与缩放无关）
ICON_CELL = 75
ICON_SPAN = 2                      # 2×2，共四个桌面图标的占地
PET_WIDTH = ICON_CELL * ICON_SPAN  # ≈150 逻辑像素宽

# 动画节拍：定时器 125Hz 触发，物理按 1/120 秒固定步长积分。
# 固定步长很关键——直接拿定时器的实际间隔积分，弹簧在抖动下会忽快忽慢。
TICK_MS = 8
FIXED_DT = 1.0 / 120.0

# 姿势图切换的交叉淡化时长：太长会在两张图高度差大时看到"两个身体叠着"
POSE_FADE = 0.11

# 点击互动：一个表情 + 配套动作 + 对应台词。
# 表情贴图由 tools/make_expressions.py 生成到 <角色>/expressions/。
EXPRESSIONS = {
    "happy": {
        "label": "开心",
        "action": "hop_twice",
        "lines": ["嘿嘿，被你发现啦～", "今天心情超好！", "再摸一下嘛～"],
    },
    "bitter": {
        "label": "苦笑",
        "action": "shake_head",
        "lines": ["唔……笑得有点勉强吧。", "好吧好吧，我认了。", "这种时候也只能苦笑啊。"],
    },
    "angry": {
        "label": "生气",
        "action": "stomp",
        "lines": ["喂！别太过分了啊！", "我、我生气了！", "哼，不理你了！"],
    },
    "sad": {
        "label": "难过",
        "action": "droop",
        "lines": ["呜……真的有点难过。", "你怎么这样啊……", "让我一个人待会儿。"],
    },
    "shy": {
        "label": "害羞",
        "action": "sway",
        "lines": ["别、别一直看着我啦……", "唔……好害羞。", "你、你人还挺好的嘛。"],
    },
    "surprised": {
        "label": "惊讶",
        "action": "startle",
        "lines": ["诶？！真的假的？", "哇啊，吓我一跳！", "你说什么？！"],
    },
    "smug": {
        "label": "得意",
        "action": "puff",
        "lines": ["哼哼，知道我的厉害了吧。", "这点小事，难不倒我～", "怎么样，是不是很帅？"],
    },
    "confused": {
        "label": "困惑",
        "action": "tilt",
        "lines": ["唔……我有点没听懂。", "等等，这是什么意思？", "你刚才说的是真的吗……"],
    },
    "sleepy": {
        "label": "困倦",
        "action": "nod_off",
        "lines": ["呼……好困啊……", "再让我睡五分钟……", "唔……我刚刚没睡着。"],
    },
    "excited": {
        "label": "兴奋",
        "action": "hop_twice",
        "lines": ["哇！这个我超喜欢的！", "走走走，现在就去！", "好耶好耶！"],
    },
    "pout": {
        "label": "委屈",
        "action": "droop",
        "lines": ["你都不理我……", "明明不是我的错嘛。", "哼……有点难过。"],
    },}

# 鞠躬的「折腰」参数与离屏预览共用一套，定义在 core/pet_render.py
from core.pet_render import BEND_SQUASH, BEND_WIDEN, WAIST_POS  # noqa: E402,F401

_instance_key = "oc_desktop_pet_single_instance"
_instance_server = None

logger = logging.getLogger("desktop_pet")


def setup_logging():
    """把日志和崩溃信息落盘，pythonw 下没有控制台，只能靠文件排查。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)

    crash_stream = open(os.path.join(LOG_DIR, "crash.log"), "a", encoding="utf-8")
    faulthandler.enable(file=crash_stream)

    def _hook(exc_type, exc_value, exc_tb):
        logger.error("未捕获异常：\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        logging.shutdown()

    sys.excepthook = _hook
    logger.info("=" * 60)
    logger.info("启动  python=%s  argv=%s", sys.version.split()[0], sys.argv[1:])
    logger.info("工作目录=%s", BASE_DIR)


class SpeechBubble(QWidget):
    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self.label = QLabel("")
        self.label.setWordWrap(True)
        bubble_width = max(150, int(PET_WIDTH * 1.3))
        font_size = 12 if PET_WIDTH < 220 else 14
        self.label.setMaximumWidth(bubble_width)
        self.label.setStyleSheet(
            "background: rgba(255,255,255,242);"
            "border: 2px solid #8ecdf5;"
            "border-radius: 12px;"
            "padding: 7px 10px;"
            "color: #1f3b52;"
            f"font-size: {font_size}px;"
            "font-family: 'Microsoft YaHei UI', 'Microsoft YaHei';"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.label)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def say(self, text, pet, duration=6500):
        self.label.setText(text)
        self.adjustSize()
        self.reposition(pet)
        self.show()
        self._timer.start(duration)

    def reposition(self, pet):
        if not self.isVisible():
            return
        screen = QApplication.primaryScreen().availableGeometry()
        x = pet.x() + pet.width() // 2 - self.width() // 2
        y = pet.y() - self.height() - 10
        if y < screen.top() + 8:
            y = pet.y() + pet.height() + 10
        x = max(screen.left() + 8, min(x, screen.right() - self.width() - 8))
        self.move(x, y)


class ChatWorker(QThread):
    chunk = pyqtSignal(str)
    reply_ready = pyqtSignal(str, str, str, str)  # 文本, 来源, 情绪, 动作

    def __init__(self, engine, text, history, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.text = text
        self.history = history

    def run(self):
        """无论成功失败都必须 emit 一次，否则界面会永远停在“正在想”"""
        emitted = False
        engine = self.engine
        try:
            if engine and engine.available and engine.cfg.get("stream", True):
                try:
                    pieces = []
                    last_preview = ""
                    last_at = 0.0
                    for piece in engine.stream(self.text, self.history):
                        pieces.append(piece)
                        preview = clean_preview("".join(pieces))
                        now = time.time()
                        # 节流：最多每 80ms 刷新一次，避免每 token 重绘
                        if preview != last_preview and now - last_at > 0.08:
                            last_preview, last_at = preview, now
                            self.chunk.emit(preview)
                    full = "".join(pieces)
                    reply, emo, act = split_tags(full)
                    reply = polish(reply)
                    if reply:
                        emo, act = ensure_tags(reply, emo, act)
                        emitted = True
                        self.reply_ready.emit(reply, "llm", emo or "", act or "")
                        return
                    logger.warning("流式返回为空，回退非流式")
                except Exception as exc:  # noqa: BLE001
                    logger.warning("流式对话失败，回退非流式：%s", exc)
            reply, source = engine.reply(self.text, self.history)
            reply = polish(reply)
            emo, act = ensure_tags(reply, engine.last_emotion, engine.last_action)
            emitted = True
            self.reply_ready.emit(reply, source, emo or "", act or "")
        except Exception as exc:  # noqa: BLE001
            emitted = True
            self.reply_ready.emit(f"我这会儿脑子卡了一下……({exc})", "error", "surprised", "hop")
        finally:
            if not emitted:
                self.reply_ready.emit(
                    "唔……我这边卡住了，你再说一次好不好？", "error", "sad", "ear_twitch"
                )


class ServerWorker(QThread):
    ready = pyqtSignal(bool, str, object, bool)

    def __init__(self, oc, system_prompt, parent=None):
        super().__init__(parent)
        self.oc = oc
        self.system_prompt = system_prompt

    def run(self):
        started_here = False
        try:
            if not llama_runtime.is_server_up():
                # 强杀桌宠时 llama-server 会变成孤儿，继续占 8090 和 3GB 内存
                llama_runtime.kill_orphans()
                ok, message = llama_runtime.start_server()
                started_here = llama_runtime.owns_server()
                if not ok:
                    self.ready.emit(False, message, None, False)
                    return
            engine = ChatEngine(self.oc, self.system_prompt)
            self.ready.emit(engine.available, engine.status, engine, started_here)
        except Exception as exc:  # noqa: BLE001
            self.ready.emit(False, f"模型服务启动失败：{exc}", None, started_here)


def collect_real_turns(limit=10):
    """只取「用户真的打了字」的那几轮。

    点击、摸头、表情触发的台词在历史里 user 字段是 "[互动]" 这类占位符，
    它们不是用户说的话。以前提炼时直接把最近 10 条历史丢给模型，十条里九条
    是这种台词，模型只能判定"没有可提取的信息"，于是长期记忆一直是空的。
    """
    turns = []
    for item in get_recent_chat(80):
        if not is_real_turn(item):
            continue
        turns.append(item)
    return turns[-limit:]


class MemoryWorker(QThread):
    """后台把最近几轮对话提炼成长期事实。

    单独开线程是因为要再调一次模型（非流式、几百 token），
    放在 UI 线程里会让气泡和界面卡一下。
    """

    done = pyqtSignal(int)

    def __init__(self, engine, turns, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.turns = turns

    def run(self):
        try:
            from core.llm_bridge import chat
            prompt = long_term.build_extract_prompt(self.turns)
            text = chat([{"role": "user", "content": prompt}], self.engine.cfg)
            added = long_term.add_facts(long_term.parse_extract(text))
            long_term.mark_extracted()
            self.done.emit(added)
        except Exception as exc:      # noqa: BLE001
            logger.warning("提炼长期记忆失败：%s", exc)


class SummaryWorker(QThread):
    """后台把「已有摘要 + 最近几轮」压成一段新的对话脉络。

    和 MemoryWorker 的区别：那个抽事实点（他养了猫），这个保留叙事脉络
    （最近在为作业忙、聊到换工作）。7B 写摘要只要八十来字，几百毫秒就够，
    但放在 UI 线程仍会卡一下，所以照样丢后台。
    """

    done = pyqtSignal(str)

    def __init__(self, engine, turns, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.turns = turns

    def run(self):
        try:
            from core.llm_bridge import chat
            previous = chat_summary.stats()[0]
            prompt = chat_summary.build_merge_prompt(
                previous, self.turns, self.engine.oc.get("name", "角色")
            )
            text = chat([{"role": "user", "content": prompt}], self.engine.cfg)
            summary = chat_summary.clean(text)
            if summary:
                chat_summary.commit(summary, chat_summary.covered() + len(self.turns))
                self.done.emit(summary)
        except Exception as exc:      # noqa: BLE001
            logger.warning("更新对话摘要失败：%s", exc)


class ProactiveWorker(QThread):
    """后台生成一句主动搭话。

    用模型而不是模板，是因为模板拼出来一眼就是模板（「你之前说用户喜欢肉」）。
    二十来个字的生成只要一两秒，跑在后台不挡界面。
    """

    done = pyqtSignal(str, str, str)      # 文本, 情绪, 动作

    def __init__(self, engine, system, idle_min, facts, summary, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.system = system
        self.idle_min = idle_min
        self.facts = facts
        self.summary = summary

    def run(self):
        try:
            from core.llm_bridge import chat
            hints = []
            if self.facts:
                hints.append("你知道的这些事：" + "；".join(self.facts[:4]))
            if self.summary:
                hints.append("你们上次聊到：" + self.summary)
            context = "\n".join(hints) or "（你对他还没有多少了解）"
            prompt = (
                f"现在是{time.strftime('%H:%M')}，你已经 {self.idle_min} 分钟没跟他说话了。\n"
                f"{context}\n\n"
                "请主动跟他说一句话，像随口搭话那样自然：\n"
                "- 20 字以内，一句话，不要提问式开场（不要「在吗」「你好」）\n"
                "- 可以从上面的信息里挑一个由头，但不要复述资料、不要列举\n"
                "- 不要在句子里出现「根据」「你之前说」这种转述口吻\n"
                "- 结尾带情绪和动作标签，格式 <emo:xxx><act:xxx>"
            )
            raw = chat([
                {"role": "system", "content": self.system},
                {"role": "user", "content": prompt},
            ], self.engine.cfg)
            reply, emo, act = split_tags(raw)
            reply = polish(reply)
            if reply:
                self.done.emit(reply, emo or "", act or "")
        except Exception as exc:      # noqa: BLE001
            logger.warning("主动搭话生成失败：%s", exc)


class ChatWindow(QWidget):
    def __init__(self, pet):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.pet = pet
        self.engine = None
        self.worker = None
        self._mem_worker = None
        self._sum_worker = None
        self._last_text = ""
        self.oc = pet.oc
        self.setWindowTitle(f"和{self.oc['name']}聊天")
        self.setWindowIcon(QIcon(pet.sprite_path))
        self.resize(430, 540)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.setStyleSheet(
            "QTextBrowser { background: #f8fbff; border: 1px solid #cfe6f8;"
            "border-radius: 14px; padding: 10px; color: #1f3446; font-size: 14px; }"
        )

        self.input = QLineEdit()
        self.input.setPlaceholderText(f"和{self.oc['name']}说点什么……（Enter 发送）")
        self.input.setStyleSheet(
            "QLineEdit { background: white; border: 1px solid #b9dcf3; border-radius: 12px;"
            "padding: 9px 12px; font-size: 14px; color: #1f3446; }"
        )
        self.input.returnPressed.connect(self.send)

        self.send_button = QPushButton("发送")
        self.send_button.setStyleSheet(
            "QPushButton { background: #4aa8e8; color: white; border: none;"
            "border-radius: 12px; padding: 9px 18px; font-size: 14px; font-weight: 600; }"
            "QPushButton:hover { background: #3897d8; }"
            "QPushButton:disabled { background: #b9cfdd; }"
        )
        self.send_button.clicked.connect(self.send)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.send_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(self.view, 1)
        self.stream_label = QLabel("")
        self.stream_label.setWordWrap(True)
        self.stream_label.setStyleSheet("color:#5a7184; font-size:12px; padding:0 4px;")
        self.stream_label.hide()
        layout.addWidget(self.stream_label)
        layout.addLayout(input_row)

        self.setStyleSheet("QWidget { background: #eef7ff; }")
        self._load_history()
        self._set_ready(False, "正在唤醒本地模型……")

    def _load_history(self):
        history = get_recent_chat(20)
        if not history:
            self.view.append(f"<p style='color:#5a7184'>{html.escape(self.oc.get('greeting', '你来啦！'))}</p>")
            return
        for item in history:
            if item.get("user"):
                self.view.append(
                    f"<p style='margin:6px 0'><b style='color:#2d7fb8'>你</b>："
                    f"{html.escape(item['user'])}</p>"
                )
            if item.get("oc"):
                self.view.append(
                    f"<p style='margin:6px 0'><b style='color:#c07a14'>{html.escape(self.oc['name'])}</b>："
                    f"{html.escape(item['oc'])}</p>"
                )

    def _set_ready(self, ready, status=""):
        self.send_button.setEnabled(ready)
        self.input.setEnabled(ready)
        if status:
            self.view.append(f"<p style='color:#7b8fa1;font-size:12px'>{html.escape(status)}</p>")

    def attach_engine(self, available, status, engine):
        self.engine = engine
        self._set_ready(bool(available and engine), status if not available else "本地模型已就绪")
        if available:
            self.pet.bubble.say("我准备好啦，随时可以聊！", self.pet, 3500)

    def send(self):
        text = self.input.text().strip()
        if not text or not self.engine:
            return
        self._last_text = text
        self.pet._last_interact = time.time()
        self.input.clear()
        self.view.append(
            f"<p style='margin:6px 0'><b style='color:#2d7fb8'>你</b>：{html.escape(text)}</p>"
        )
        self.send_button.setEnabled(False)
        self.input.setEnabled(False)
        self.stream_label.setText(f"{self.oc['name']}正在想……")
        self.stream_label.show()

        # 发之前把和这次话题相关的那几条长期事实塞进提示词
        if self.engine is not None:
            try:
                self.engine.memory_block = long_term.format_for_prompt(
                    long_term.recall(text, k=6))
            except Exception as exc:      # noqa: BLE001
                logger.warning("检索长期记忆失败：%s", exc)
                self.engine.memory_block = ""
            # 上一次聊到哪了（越聊越长的那部分历史，已经压成摘要）
            self.engine.summary_block = chat_summary.get()
        self.worker = ChatWorker(self.engine, text, get_context(limit=12), self)
        self.worker.chunk.connect(self._on_chunk)
        self.worker.reply_ready.connect(self._on_reply)
        self.worker.start()

    def _scroll_to_bottom(self):
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_chunk(self, preview):
        """流式预览显示在输入框上方的状态行，不写进正文，避免反复删改文档块"""
        self.stream_label.setText(f"{self.oc['name']}：{preview}")
        self.stream_label.show()
        self._scroll_to_bottom()

    def _on_reply(self, reply, source, emotion, action):
        self.stream_label.clear()
        self.stream_label.hide()
        self.view.append(
            f"<p style='margin:6px 0'><b style='color:#c07a14'>{html.escape(self.oc['name'])}</b>："
            f"{html.escape(reply)}</p>"
        )
        self._scroll_to_bottom()
        save_chat(self._last_text, reply, source)
        self._set_ready(True)
        self._maybe_extract_memory()
        self._maybe_update_summary()
        prefix = emoji_for(emotion)
        self.pet.bubble.say(f"{prefix} {reply}".strip(), self.pet, 6000)
        # 开了朗读就把这句念出来（后台线程，不挡界面）
        speech.speak(reply)
        self.pet.react(emotion, action)

    def _maybe_extract_memory(self):
        """每聊够几轮就让模型回头抽一次长期事实"""
        try:
            long_term.bump_turn()
        except Exception:      # noqa: BLE001
            return
        if not self.engine or not getattr(self.engine, "available", False):
            return
        if not long_term.due_for_extract(5):
            return
        if self._mem_worker is not None and self._mem_worker.isRunning():
            return
        turns = collect_real_turns(10)
        if len(turns) < 3:
            return
        self._mem_worker = MemoryWorker(self.engine, turns, self)
        self._mem_worker.done.connect(self._on_memory_added)
        self._mem_worker.start()

    def _on_memory_added(self, added):
        if added:
            logger.info("长期记忆新增 %d 条（共 %d 条）", added, long_term.count())

    def _maybe_update_summary(self):
        """真实对话攒够一批就更新一次「聊到哪了」"""
        if not self.engine or not getattr(self.engine, "available", False):
            return
        if getattr(self, "_sum_worker", None) is not None and self._sum_worker.isRunning():
            return
        turns = collect_real_turns(1000)
        # 历史被裁剪过的话索引会错位，直接重置重来
        if chat_summary.covered() > len(turns):
            chat_summary.reset()
        if not chat_summary.due(len(turns)):
            return
        start = chat_summary.covered()
        chunk = turns[start:start + chat_summary.CHUNK]
        if len(chunk) < 4:
            return
        self._sum_worker = SummaryWorker(self.engine, chunk, self)
        self._sum_worker.done.connect(
            lambda text: logger.info("对话摘要已更新（%d 字）", len(text))
        )
        self._sum_worker.start()

    def closeEvent(self, event):
        event.ignore()
        self.hide()


def _safe(fn):
    """菜单 / 按钮回调的保护罩。

    PyQt6 里槽函数抛出未捕获异常，Qt 会调用 qFatal 直接结束进程——用户侧只看到
    「桌宠突然消失」，日志里一行 traceback。套上这层之后：异常只记日志 + 气泡说一句，
    桌宠继续活着，不至于因为一个小 bug 整个崩掉。
    """

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:      # noqa: BLE001
            logger.exception("菜单操作失败：%s", exc)
            try:
                self.bubble.say("这步我没做成，已经记到日志里了。", self, 4000)
            except Exception:         # noqa: BLE001
                pass
            return None

    return wrapper


class PetWindow(QWidget):
    def __init__(self, character_id=None):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("桌宠")

        self.character_id = character_id
        self.oc = (
            load_character_config(character_id) if character_id else load_oc_config()
        ) or {}
        self.system_prompt = build_system_prompt(self.oc)
        if character_id:
            # 每个角色独立的聊天记录，避免串味
            set_memory_file(
                os.path.join(BASE_DIR, "memory", f"chat_history_{character_id}.json")
            )
            # 长期记忆也按角色分开：换一个 OC 不该记得另一个 OC 的事
            long_term.set_store_path(
                os.path.join(BASE_DIR, "memory", f"long_term_{character_id}.json")
            )
            # 对话脉络（聊到哪了）同样按角色分开
            chat_summary.set_store_path(
                os.path.join(BASE_DIR, "memory", f"chat_summary_{character_id}.json")
            )
        init_memory()
        self.setWindowTitle(pet_title(self.oc))

        self.sprite_path = find_sprite(self.oc)
        if not self.sprite_path:
            logger.error("没有找到可用的透明立绘，目录：%s", PORTRAIT_HINT)
            raise FileNotFoundError(
                "没有找到透明立绘。请把抠好的 PNG 放到 assets/oc_portraits/，"
                "命名为「角色名_chibi_transparent.png」，或在 assets/oc_config.json 里指定 sprite 字段。"
            )
        pixmap = QPixmap(self.sprite_path)
        if pixmap.isNull():
            logger.error("立绘读取失败：%s", self.sprite_path)
            raise FileNotFoundError(f"立绘无法读取：{self.sprite_path}")
        logger.info(
            "角色=%s 立绘=%s %sx%s 缩放到宽 %s",
            self.oc.get("name"), os.path.basename(self.sprite_path),
            pixmap.width(), pixmap.height(), PET_WIDTH,
        )
        self.sprite = pixmap.scaledToWidth(PET_WIDTH, Qt.TransformationMode.SmoothTransformation)

        # 窗口比立绘大一圈：拉伸、压扁、倾斜都在窗口内完成，不会被裁掉
        self.pad_x = max(16, int(self.sprite.width() * 0.23))
        self.pad_y = max(22, int(self.sprite.height() * 0.21))
        self.setFixedSize(
            self.sprite.width() + self.pad_x * 2,
            self.sprite.height() + self.pad_y * 2,
        )
        self._pose = (1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)

        # 姿势图（挥手、鞠躬…）：与基础立绘同画布同基线，切换时只换图不改尺寸
        self.base_sprite = self.sprite
        self.poses = {}
        for action_name, path in find_poses(character_id).items():
            pixmap_pose = QPixmap(path)
            if pixmap_pose.isNull():
                logger.warning("姿势图读取失败：%s", path)
                continue
            self.poses[action_name] = pixmap_pose.scaledToWidth(
                PET_WIDTH, Qt.TransformationMode.SmoothTransformation
            )
        if self.poses:
            logger.info("已加载姿势图：%s", "、".join(sorted(self.poses)))

        self._pose_name = None
        self._layer = self.base_sprite
        self._fade_from_layer = None

        # 表情贴图：点击时把对应情绪的脸叠上去（不需要 Live2D，也不需要连贯过渡）
        self._expressions = {}
        self._expr_panel = None      # 表情面板（懒加载，关掉只是隐藏）
        self._expression = None
        self._expression_until = 0.0
        self._load_expressions()
        self._fade = 1.0

        self.bubble = SpeechBubble()
        self.chat_window = None
        self.engine = None
        self.server_worker = None
        self.started_server = False
        self._dragging = False
        self._drag_offset = None
        self._moved = 0
        self._reaction = None
        self._reaction_until = 0.0

        # 主动搭话：闲置够了才开口，一天有上限，免得变骚扰
        self._last_interact = time.time()
        self._last_proactive = 0.0
        self._proactive_count = 0
        self._proactive_day = time.strftime("%Y-%m-%d")
        self._proactive_worker = None
        self._proactive_idle_min = 25
        self._proactive_gap = 90 * 60
        self._proactive_daily = 3

        self._restore_position()
        self._motion = PetMotion(
            self.x(),
            self.y(),
            self.width(),
            self.height(),
            QApplication.primaryScreen().availableGeometry(),
        )
        self._accumulator = 0.0
        self._last_tick = time.perf_counter()
        self._tick_timer = QTimer(self)
        self._tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start(TICK_MS)

        if "--demo" in sys.argv:
            # 预览模式：每 2.4 秒自己做一个动作；也可以 --demo wave 固定一个动作
            index = sys.argv.index("--demo")
            fixed = None
            if index + 1 < len(sys.argv) and not sys.argv[index + 1].startswith("--"):
                fixed = sys.argv[index + 1]
            pool = (fixed,) if fixed else (
                "bow", "hop_twice", "shake_head", "stretch",
            )
            self._demo_timer = QTimer(self)
            self._demo_timer.timeout.connect(
                lambda: self.react("happy", random.choice(pool))
            )
            self._demo_timer.start(2400)
            logger.info("预览模式 动作池=%s", "、".join(pool))

        if "--smoke-test" not in sys.argv and "--no-model" not in sys.argv:
            self._start_server()

    def _restore_position(self):
        screen = QApplication.primaryScreen().availableGeometry()
        x = screen.right() - self.width() - 50
        y = screen.bottom() - self.height() - 30
        if os.path.exists(STATE_PATH):
            try:
                with open(STATE_PATH, "r", encoding="utf-8") as handle:
                    state = json.load(handle)
                x = int(state.get("x", x))
                y = int(state.get("y", y))
            except Exception:
                pass
        x = max(screen.left(), min(x, screen.right() - self.width()))
        y = max(screen.top(), min(y, screen.bottom() - self.height()))
        self.move(x, y)

    def _save_position(self):
        motion = getattr(self, "_motion", None)
        x = int(round(motion.rest_x)) if motion else self.x()
        y = int(round(motion.rest_y)) if motion else self.y()
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as handle:
            json.dump({"x": x, "y": y}, handle, ensure_ascii=False, indent=2)

    def _on_tick(self):
        """高频率推进：固定步长积分，避免定时器抖动让弹簧忽快忽慢"""
        now = time.perf_counter()
        elapsed = now - self._last_tick
        self._last_tick = now
        if elapsed > 0.12:          # 休眠/卡顿恢复时别一次补太多
            elapsed = 0.12
        self._accumulator += elapsed

        center = (self.x() + self.width() // 2, self.y() + self.height() // 2)
        cursor = QCursor.pos()
        frame = None
        steps = 0
        while self._accumulator >= FIXED_DT and steps < 8:
            frame = self._motion.update(FIXED_DT, cursor, center)
            self._accumulator -= FIXED_DT
            steps += 1
        if frame is None:
            return

        # 表情到期自动收起。必须放在下面「姿势没变就不重绘」的判断之前，
        # 否则待机静止时会把收起动作一起跳过，脸就一直挂着不消失。
        if self._expression and time.time() >= self._expression_until:
            self._expression = None
            self.update()

        pose = (
            frame.scale_x, frame.scale_y, frame.angle,
            frame.draw_dx, frame.draw_dy, frame.spin, frame.bend,
        )
        switched = self._sync_pose_sprite()
        if pose == self._pose and not switched and self._fade >= 1.0:
            return
        self._pose = pose
        if self._fade < 1.0:
            self._fade = min(1.0, self._fade + elapsed / POSE_FADE)
            if self._fade >= 1.0:
                self._fade_from_layer = None

        x, y = int(round(frame.x)), int(round(frame.y))
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)
            self.bubble.reposition(self)
        # 待机浮动只改绘制偏移，窗口不动，所以这里一定要重绘
        self.update()

        if self._reaction and time.time() > self._reaction_until:
            self._reaction = None

        self._maybe_proactive()

    def _maybe_proactive(self):
        """闲置够久就自己说一句话。

        条件都放进来了，宁可不说话也别刷屏：
        用户 25 分钟没搭理 + 距上次主动 90 分钟 + 今天不超过 3 次 +
        没在拖拽/做动作 + 模型可用。
        """
        if self._dragging or getattr(self._motion, "action", None):
            return
        now = time.time()
        if now - self._last_interact < self._proactive_idle_min * 60:
            return
        if now - self._last_proactive < self._proactive_gap:
            return
        if self._proactive_worker is not None and self._proactive_worker.isRunning():
            return
        today = time.strftime("%Y-%m-%d")
        if self._proactive_day != today:
            self._proactive_day, self._proactive_count = today, 0
        if self._proactive_count >= self._proactive_daily:
            return
        engine = self.engine
        if engine is None or not getattr(engine, "available", False):
            return

        idle_min = int((now - self._last_interact) / 60)
        facts = long_term.recent(4)
        summary = ""
        try:
            summary, _covered, _updated = chat_summary.stats()
        except Exception:      # noqa: BLE001
            summary = ""
        self._last_proactive = now
        self._proactive_count += 1
        self._proactive_worker = ProactiveWorker(
            engine, self.system_prompt, idle_min, facts, summary, self
        )
        self._proactive_worker.done.connect(self._on_proactive)
        self._proactive_worker.start()

    def _on_proactive(self, text, emotion, action):
        self.bubble.say(text, self, 5200)
        if emotion or action:
            self.react(emotion or None, action or None)
        speech.speak(text)
        logger.info("主动搭话：%s", text)

    def _layer_for(self, pose_name):
        """某个姿势该画哪张图：没有姿势图就退回基础立绘"""
        if not pose_name:
            return self.base_sprite
        return self.poses.get(pose_name) or self.base_sprite

    def _sync_pose_sprite(self):
        """动作开始/结束时换图，返回是否发生了切换"""
        pose_name = self._motion.pose_key
        if pose_name == self._pose_name or self._fade < 1.0:
            return False
        # 姿势图与立绘同画布同基线，交叉淡化一次就够，不会看到两个头
        self._fade_from_layer = self._layer
        self._fade = 0.0
        self._layer = self._layer_for(pose_name)
        self._pose_name = pose_name
        self.sprite = self._layer     # 尺寸不变，这里只是保持引用一致
        return True

    def _draw_sprite(self, painter, pixmap):
        width = pixmap.width()
        height = pixmap.height()
        painter.drawPixmap(QPointF(-width / 2.0, -height), pixmap)

    # ------------------------------------------------------------ 表情
    def _load_expressions(self):
        """加载表情贴图（只含脸部的小图），按立绘显示比例一起缩放"""
        try:
            root = os.path.dirname(self.sprite_path)
            idx_path = os.path.join(root, "expressions", "index.json")
            if not os.path.exists(idx_path):
                return
            with open(idx_path, "r", encoding="utf-8") as handle:
                index = json.load(handle)
            sprite_size = index.get("sprite_size") or [739, 974]
            scale = self.base_sprite.width() / float(sprite_size[0] or 739)
            for name, item in (index.get("items") or {}).items():
                path = os.path.join(root, "expressions", f"{name}.png")
                if not os.path.exists(path):
                    continue
                pixmap = QPixmap(path)
                if pixmap.isNull():
                    continue
                bx, by, bw, bh = item["bbox"]
                w = max(1, int(round(bw * scale)))
                h = max(1, int(round(bh * scale)))
                self._expressions[name] = (
                    pixmap.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation),
                    bx * scale, by * scale)
            if self._expressions:
                logger.info("已加载表情：%s", "、".join(sorted(self._expressions)))
        except Exception as exc:      # noqa: BLE001
            logger.warning("加载表情失败：%s", exc)

    def show_expression(self, name, duration=2.4):
        """显示一个表情，duration 秒后自动消失"""
        if name not in self._expressions:
            return False
        self._expression = name
        self._expression_until = time.time() + duration
        self.update()
        return True

    def _draw_expression(self, painter, body_w, body_h, dx=0.0, dy=0.0):
        """把当前表情贴到脸上；和立绘用同一套坐标（原点在脚底中心）"""
        if not self._expression:
            return
        data = self._expressions.get(self._expression)
        if not data:
            return
        pixmap, bx, by = data
        painter.drawPixmap(
            QPointF(-body_w / 2.0 + bx + dx, -body_h + by + dy), pixmap
        )

    def _draw_layer(self, painter, layer, bend=0.0):
        """画一张姿势图（或立绘）。

        - bend <= 0：整张图画一次，表情贴上去
        - bend > 0：腰线以上绕腰线压缩（正面视角的"折腰"）
        """
        body = layer
        if bend <= 0.005:
            self._draw_sprite(painter, body)
            self._draw_expression(painter, body.width(), body.height())
            return

        width = body.width()
        height = body.height()
        waist_y = -height * (1.0 - WAIST_POS)

        # 腰以下：保持不动（脚钉在地上）
        painter.save()
        painter.setClipRect(QRectF(-width * 0.85, waist_y, width * 1.7, height * 1.2))
        self._draw_sprite(painter, body)
        painter.restore()

        # 腰以上：以腰线为不动点压短、略微加宽，模拟上身向前折下去
        painter.save()
        painter.setClipRect(QRectF(-width * 0.85, -height * 1.8,
                                   width * 1.7, waist_y + height * 1.8))
        painter.translate(0.0, waist_y)
        painter.scale(1.0 + BEND_WIDEN * bend, 1.0 - BEND_SQUASH * bend)
        painter.translate(0.0, -waist_y)
        self._draw_sprite(painter, body)
        painter.restore()

    def paintEvent(self, event):
        """以脚底为支点做非等比缩放 + 旋转，得到 squash & stretch 的效果"""
        scale_x, scale_y, angle, draw_dx, draw_dy, spin, bend = self._pose
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.translate(
            self.width() / 2.0 + draw_dx,
            self.height() - self.pad_y + draw_dy,
        )
        painter.rotate(angle + spin)
        painter.scale(scale_x, scale_y)

        # 换姿势图时交叉淡化，避免"啪"地一下换脸
        if self._fade_from_layer is not None and self._fade < 1.0:
            painter.setOpacity(1.0 - self._fade)
            self._draw_layer(painter, self._fade_from_layer, 0.0)
            painter.setOpacity(self._fade)
            self._draw_layer(painter, self._layer, bend)
            painter.setOpacity(1.0)
        else:
            self._draw_layer(painter, self._layer, bend)
        painter.end()

    def react(self, emotion=None, action=None):
        """把模型给的情绪/动作标签变成立刻能看到的形体反应。

        情绪标签现在就是表情 id（两边同一套命名），所以能直接换脸——
        以前只播动作不换脸，"开心"和"难过"看起来一模一样。
        """
        if not emotion and not action:
            return
        if emotion and emotion in self._expressions:
            self.show_expression(emotion, 2.6)
        kind = action or ""
        if kind in ACTIONS:
            self._motion.play(kind)
        self._reaction = kind or emotion
        self._reaction_until = time.time() + 2.0
        logger.info("形象反馈 emo=%s act=%s", emotion or "-", action or "-")

    def _start_server(self):
        logger.info("开始加载本地模型服务")
        self.bubble.say("唔……我先醒一醒，马上就好！", self, 5000)
        self.server_worker = ServerWorker(self.oc, self.system_prompt, self)
        self.server_worker.ready.connect(self._on_server_ready)
        self.server_worker.start()

    def _on_server_ready(self, available, status, engine, started_here):
        logger.info("模型服务就绪 available=%s started_here=%s status=%s", available, started_here, status)
        self.engine = engine
        self.started_server = started_here
        if self.chat_window:
            self.chat_window.attach_engine(available, status, engine)
        if available:
            self.bubble.say("我醒啦！点我一下，或者双击我聊天～", self, 5000)
        else:
            self.bubble.say("本地模型没起来，我先用规则回复陪你。", self, 6000)

    @_safe
    def open_chat(self):
        if self.chat_window is None:
            self.chat_window = ChatWindow(self)
        if self.engine:
            self.chat_window.attach_engine(True, "", self.engine)
        screen = QApplication.primaryScreen().availableGeometry()
        x = min(self.x() + self.width() + 12, screen.right() - self.chat_window.width() - 12)
        y = max(screen.top() + 12, self.y() + self.height() - self.chat_window.height())
        self.chat_window.move(max(screen.left() + 12, x), y)
        self.chat_window.show()
        self.chat_window.raise_()
        self.chat_window.activateWindow()

    @_safe
    def interact(self):
        """点一下：随机来一个表情 + 配套动作 + 对应的话"""
        available = [name for name in EXPRESSIONS if name in self._expressions]
        if not available:
            # 没有表情贴图时退回原来的随机互动
            reply = get_random_interaction(self.oc)
            self.bubble.say(reply, self, 6000)
            self.react("happy", "hop")
            save_chat("[互动]", reply, "interaction")
            return
        # 别连着两次给同一个表情：11 个里随机，重复一次会显得很呆
        pool = [n for n in available if n != getattr(self, "_last_expr", None)] or available
        name = random.choice(pool)
        self._last_expr = name
        info = EXPRESSIONS[name]
        line = random.choice(info["lines"])
        self.show_expression(name, 2.4)
        self.bubble.say(line, self, 4500)
        self._motion.play(info["action"])
        logger.info("点击表情 %s（动作 %s）：%s", info["label"], info["action"], line)
        save_chat("[互动]", line, "interaction")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_interact = time.time()
            self._dragging = True
            self._moved = 0
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._motion.begin_drag()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging and self._drag_offset is not None:
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            self._moved += abs(new_pos.x() - self.x()) + abs(new_pos.y() - self.y())
            self._motion.drag_to(new_pos.x(), new_pos.y())
            self.move(new_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._motion.end_drag()
            self._save_position()
            if self._moved < 6:
                self.interact()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.open_chat()
            event.accept()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: white; border: 1px solid #cfe6f8; padding: 6px; }"
            "QMenu::item { padding: 7px 22px; border-radius: 6px; color: #1f3446; }"
            "QMenu::item:selected { background: #e4f2ff; }"
        )
        chat_action = QAction(f"和{self.oc['name']}聊天", self)
        chat_action.triggered.connect(self.open_chat)
        touch_action = QAction("摸摸头", self)
        touch_action.triggered.connect(self.interact)
        edit_action = QAction("修改人设…", self)
        edit_action.triggered.connect(self.open_creator_panel)

        hide_action = QAction("隐藏 1 分钟", self)
        hide_action.triggered.connect(self._hide_temporarily)
        quit_action = QAction("退出桌宠", self)
        quit_action.triggered.connect(self.quit_app)

        # 菜单顺序按「常用 → 少用」排：先聊天/摸摸，再表情/动作，最后设置和退出
        menu.addAction(chat_action)
        menu.addAction(touch_action)
        menu.addSeparator()

        # 表情：可以自己挑，不用等随机
        expr_menu = menu.addMenu("做个表情")
        available = [k for k in EXPRESSIONS if k in self._expressions]
        if available:
            random_item = QAction("随机一个", self)
            random_item.triggered.connect(lambda _checked=False: self.interact())
            expr_menu.addAction(random_item)
            expr_menu.addSeparator()
            for key in available:
                item = QAction(EXPRESSIONS[key]["label"], self)
                item.triggered.connect(
                    lambda _checked=False, k=key: self.do_expression(k))
                expr_menu.addAction(item)
        else:
            empty = QAction("（这个角色还没有表情）", self)
            empty.setEnabled(False)
            expr_menu.addAction(empty)

        action_menu = menu.addMenu("做个动作")
        for key, label in ACTION_LABELS.items():
            item = QAction(label, self)
            item.triggered.connect(lambda _checked=False, k=key: self.do_action(k))
            action_menu.addAction(item)

        panel_action = QAction("表情面板…", self)
        panel_action.triggered.connect(self.open_expression_panel)

        menu.addSeparator()
        if available:
            menu.addAction(panel_action)
        menu.addAction(edit_action)
        menu.addSeparator()
        menu.addAction(hide_action)
        menu.addAction(quit_action)
        menu.exec(event.globalPos())

    @_safe
    def do_expression(self, name):
        """右键菜单里指定的表情：表情 + 配套动作 + 对应台词"""
        info = EXPRESSIONS.get(name)
        if not info or name not in self._expressions:
            return
        line = random.choice(info["lines"])
        self._last_interact = time.time()
        self.show_expression(name, 2.4)
        self.bubble.say(line, self, 4500)
        self._motion.play(info["action"])
        self._last_expr = name
        logger.info("菜单表情 %s（动作 %s）：%s", info["label"], info["action"], line)
        save_chat("[表情]", line, "expression")

    @_safe
    def open_expression_panel(self):
        """打开表情面板小窗口；已经开着就刷新内容并置顶"""
        try:
            from expression_panel import ExpressionPanel
        except Exception as exc:      # noqa: BLE001
            logger.error("加载表情面板失败：%s", exc)
            return
        if self._expr_panel is None:
            self._expr_panel = ExpressionPanel(self)
        else:
            self._expr_panel.refresh()
        self._expr_panel.show_near_pet()
        logger.info("已打开表情面板")

    @_safe
    def toggle_voice(self, checked):
        """开关朗读。第一次打开时说一句，确认真的有声音。"""
        speech.set_enabled(checked)
        if checked:
            speech.speak(f"我是{self.oc.get('name', '桌宠')}。")
            self.bubble.say("好，我以后说话会念出来～", self, 3200)
        else:
            self.bubble.say("那我先闭麦啦。", self, 2600)

    @_safe
    def remember_thing(self):
        """手动教它记一件事：一句「我每天早上七点半起床」就够了"""
        text, ok = QInputDialog.getText(
            self, "让它记住", f"要{self.oc['name']}记住关于你的什么？",
            QLineEdit.EchoMode.Normal, "")
        if not ok:
            return
        text = (text or "").strip()
        if not text:
            return
        added = long_term.add_fact(text)
        if added:
            self.bubble.say(f"记住啦：{text}", self, 4200)
        else:
            self.bubble.say("这个我已经记着了～", self, 3200)

    @_safe
    def review_memory(self):
        """看看它记住了多少条"""
        facts = long_term.all_facts()
        if not facts:
            QMessageBox.information(self, "它的记性",
                                    "还没记住什么。\n\n聊天时会自动记，"
                                    "也可以右键「记住这件事…」直接告诉它。")
            return
        lines = [f"{i + 1}. {text}" for i, (text, _kind, _time) in enumerate(facts[-40:])]
        head = f"一共记住了 {len(facts)} 条"
        if len(facts) > 40:
            head += "（下面只显示最近 40 条）"
        QMessageBox.information(self, "它的记性", head + "\n\n" + "\n".join(lines))

    @_safe
    def clear_memory(self):
        if not long_term.count():
            self.bubble.say("现在什么都没记住呢。", self, 3000)
            return
        ok = QMessageBox.question(
            self, "清空记忆",
            f"确定要忘掉全部 {long_term.count()} 条记忆吗？这个操作不能撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok != QMessageBox.StandardButton.Yes:
            return
        data = long_term._read()
        data["facts"] = []
        long_term._write(data)
        self.bubble.say("好，都忘掉了。", self, 3000)

    @_safe
    def open_creator_panel(self):
        """打开创作台并选中当前角色，直接改设定，保存即可生效。"""
        # slug() 收的是人设字典，传名字字符串会 AttributeError；
        # 这个异常在 PyQt6 里会把整个进程 abort，表现为「桌宠突然消失」
        char_id = self.character_id or slug(self.oc)
        python_exe = sys.executable
        executable = (python_exe.replace("python.exe", "pythonw.exe")
                      if python_exe.endswith("python.exe") else python_exe)
        script = os.path.join(BASE_DIR, "creator_panel.py")
        try:
            subprocess.Popen([executable, script, "--character", char_id],
                             cwd=BASE_DIR)
            logger.info("打开创作台编辑角色 %s", char_id)
        except Exception as exc:      # noqa: BLE001
            logger.error("打开创作台失败：%s", exc)

    @_safe
    def do_action(self, key):
        """菜单里手动让桌宠做一个动作"""
        self._motion.play(key)
        logger.info("手动动作 %s", key)

    def _hide_temporarily(self):
        self.bubble.hide()
        if self._expr_panel is not None:
            self._expr_panel.hide()
        self.hide()
        self._tick_timer.stop()
        QTimer.singleShot(60000, self._resume)

    def _resume(self):
        self._last_tick = time.perf_counter()
        self._accumulator = 0.0
        self._tick_timer.start(TICK_MS)
        self.show()

    def quit_app(self):
        self._save_position()
        if self.server_worker and self.server_worker.isRunning():
            self.server_worker.wait(2000)
        if self.chat_window and self.chat_window.worker and self.chat_window.worker.isRunning():
            self.chat_window.worker.wait(2000)
        if self.started_server:
            llama_runtime.stop_server()
        self.bubble.close()
        if self.chat_window:
            self.chat_window.hide()
        if self._expr_panel is not None:
            self._expr_panel.close()
        QApplication.quit()

    def closeEvent(self, event):
        self.quit_app()
        event.accept()


def _answer_ping(server):
    """回应其他实例的握手，证明自己真的活着（而不是残留的僵尸管道）"""
    while server.hasPendingConnections():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(200)
        conn.readAll()
        conn.write(b"pong")
        conn.flush()
        conn.waitForBytesWritten(200)
        conn.disconnectFromServer()


def _is_running_already():
    """用本地套接字 + 握手判断是否已有实例在跑。

    只靠 connectToServer 会把进程被强杀后残留的管道当成“活着”，
    导致新实例永远启动不了，所以这里要求对方回一个 pong。
    """
    socket = QLocalSocket()
    socket.connectToServer(_instance_key)
    if not socket.waitForConnected(300):
        return False
    socket.write(b"ping")
    socket.waitForBytesWritten(200)
    alive = socket.waitForReadyRead(400) and socket.readAll() == b"pong"
    socket.abort()
    if not alive:
        logger.info("发现残留的实例管道，已清理")
        QLocalServer.removeServer(_instance_key)
    return bool(alive)


def _claim_instance():
    QLocalServer.removeServer(_instance_key)
    server = QLocalServer()
    server.listen(_instance_key)
    server.newConnection.connect(lambda: _answer_ping(server))
    return server


def _arg_value(flag, default=None):
    """取 `--flag 值` 形式的命令行参数"""
    if flag in sys.argv:
        index = sys.argv.index(flag)
        if index + 1 < len(sys.argv):
            return sys.argv[index + 1]
    return default


def _apply_width_override():
    """支持 --width 150 临时改大小，不用改代码。"""
    global PET_WIDTH
    if "--width" in sys.argv:
        index = sys.argv.index("--width")
        try:
            value = int(sys.argv[index + 1])
        except (IndexError, ValueError):
            logger.warning("--width 参数无效，沿用默认 %s", PET_WIDTH)
            return
        PET_WIDTH = max(60, min(600, value))
        logger.info("使用命令行指定宽度 %s", PET_WIDTH)


PET_PID_PATH = os.path.join(BASE_DIR, "assets", "pet.pid")


def _write_pet_pid():
    """记录当前桌宠 PID。创作台改完设定后靠它精确重启，不会误杀别的进程。

    为什么不用 psutil 枚举进程：实测 psutil 7.x 在 Windows 上 process_iter()
    枚举不到 pythonw 进程（只能按 PID 直接访问），所以用 PID 文件最稳。
    """
    try:
        os.makedirs(os.path.dirname(PET_PID_PATH), exist_ok=True)
        with open(PET_PID_PATH, "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
    except Exception as exc:      # noqa: BLE001
        logger.warning("写 PID 文件失败：%s", exc)


def _clear_pet_pid():
    """退出时删掉 PID 文件；只删自己的，避免误删新实例写的"""
    try:
        if not os.path.exists(PET_PID_PATH):
            return
        with open(PET_PID_PATH, "r", encoding="utf-8") as handle:
            if handle.read().strip() == str(os.getpid()):
                os.remove(PET_PID_PATH)
    except Exception:             # noqa: BLE001
        pass


def main():
    global _instance_key
    setup_logging()
    _apply_width_override()

    # 角色信息决定窗口标题、单实例标识，先读配置
    character_id = _arg_value("--character")
    oc = (load_character_config(character_id) if character_id else load_oc_config()) or {}
    title = pet_title(oc)
    _instance_key = f"oc_pet_{slug(oc)}"
    logger.info("角色=%s（id=%s）标题=%s", oc.get("name") or "(未配置)", character_id or "active", title)
    logger.info("桌宠宽度=%s 逻辑像素（≈ %s 个图标格宽）", PET_WIDTH, round(PET_WIDTH / ICON_CELL, 1))
    app = None
    try:
        app = QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)
        app.setApplicationName(title)
        app.setFont(app.font())

        if _is_running_already():
            logger.info("已有实例在运行，本次退出")
            if "--smoke-test" not in sys.argv:
                QMessageBox.information(None, title, "我已经在桌面上啦～")
            return

        global _instance_server
        _instance_server = _claim_instance()

        pet = PetWindow(character_id)
        pet.show()
        _write_pet_pid()
        atexit.register(_clear_pet_pid)
        logger.info(
            "窗口已显示 visible=%s geometry=%s screen=%s",
            pet.isVisible(),
            pet.geometry().getRect(),
            QApplication.primaryScreen().availableGeometry().getRect(),
        )

        if "--smoke-test" in sys.argv:
            QTimer.singleShot(1500, pet.quit_app)
        else:
            pet.bubble.say("嗨！我在这儿～", pet, 4000)

        sys.exit(app.exec())
    except Exception:
        detail = traceback.format_exc()
        logger.error("启动失败：\n%s", detail)
        logging.shutdown()
        if app is not None:
            try:
                QMessageBox.critical(
                    None,
                    f"{title}启动失败",
                    f"详细信息已写入：\n{LOG_PATH}\n\n{detail.strip().splitlines()[-1]}",
                )
            except Exception:
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
