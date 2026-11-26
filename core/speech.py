# -*- coding: utf-8 -*-
"""离线朗读：把台词念出来（Windows 自带 SAPI，不依赖任何第三方包）。

为什么不用 pyttsx3 / edge-tts：
  · pyttsx3、comtypes 需要联网装包，本项目坚持「拿到就能跑」；
  · edge-tts 是云端的，和「全程离线」的定位冲突。
SAPI 是系统组件，ctypes 直接调即可，零安装。

实现要点：
  · COM 的 STA 是**按线程**初始化的，所以 Voice 必须在朗读线程里创建，
    不能在主线程建好再丢给子线程用；
  · 朗读是阻塞的（一句话读完才返回），必须放后台线程，否则界面会卡；
  · 队列深度做限制，连续来十句话时只念最新的，避免积压成"追着念"。
"""

import os
import queue
import re
import threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.path.join(BASE_DIR, "assets", "pet_settings.json")

DEFAULT = {"voice": False, "voice_rate": 0, "voice_volume": 100}

_queue = queue.Queue(maxsize=3)
_worker = None
_lock = threading.Lock()
_voice = None
_settings = None


# ------------------------------------------------------------------ 设置

def settings():
    global _settings
    if _settings is None:
        import json
        data = dict(DEFAULT)
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as handle:
                data.update(json.load(handle) or {})
        except Exception:
            pass
        _settings = data
    return _settings


def save_settings(**kwargs):
    import json
    data = settings()
    data.update(kwargs)
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
    except Exception:
        pass


def enabled():
    return bool(settings().get("voice"))


def set_enabled(flag):
    save_settings(voice=bool(flag))
    if not flag:
        stop()


# ------------------------------------------------------------------ 文本清洗

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\uFE0F\u2600-\u26FF]")
_TAGS = re.compile(r"<[^>]{1,20}>")


def clean(text):
    """去掉表情、情绪标签和多余的舞台提示——念出来只需要正文。"""
    text = _TAGS.sub("", text or "")
    text = _EMOJI.sub("", text)
    text = text.replace("……", "…").replace("~", "，")
    text = re.sub(r"[*_#`>]+", "", text)
    return text.strip()


# ------------------------------------------------------------------ 朗读线程

def _run():
    global _voice
    from core.sapi_voice import Voice          # 延迟导入：非 Windows 上直接不可用
    try:
        _voice = Voice(rate=int(settings().get("voice_rate", 0)),
                       volume=int(settings().get("voice_volume", 100)))
    except Exception:
        _voice = None
        return
    while True:
        text = _queue.get()
        if text is None:
            break
        try:
            _voice.speak(text, wait=True)
        except Exception:
            pass
    try:
        _voice.close()
    except Exception:
        pass
    _voice = None


def _ensure_worker():
    global _worker
    with _lock:
        if _worker is not None and _worker.is_alive():
            return
        # 清掉队列里没念的，避免重启后突然念出很久以前的话
        while not _queue.empty():
            try:
                _queue.get_nowait()
            except queue.Empty:
                break
        _worker = threading.Thread(target=_run, name="pet-voice", daemon=True)
        _worker.start()


def speak(text):
    """把一句话排进朗读队列（不阻塞）。只有开启朗读时才生效。"""
    if not enabled():
        return False
    line = clean(text)
    if len(line) < 1:
        return False
    _ensure_worker()
    try:
        _queue.put_nowait(line)
    except queue.Full:
        # 积压时丢掉最旧的一条，保证念的永远是较新的话
        try:
            _queue.get_nowait()
            _queue.put_nowait(line)
        except Exception:
            return False
    return True


def stop():
    try:
        while True:
            _queue.get_nowait()
    except Exception:
        pass
    if _voice is not None:
        try:
            _voice.stop()
        except Exception:
            pass


def available():
    """能不能用（只在 Windows 上、且系统有 SAPI）"""
    if os.name != "nt":
        return False
    try:
        from core.sapi_voice import Voice      # noqa: F401
        return True
    except Exception:
        return False
