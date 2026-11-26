# -*- coding: utf-8 -*-
"""本地对话记忆模块

- 聊天记录落盘为 JSON，重启不丢
- 提供最近上下文给大模型使用
- 记录会话统计（总轮次、首次对话时间）
"""

import json
import os
from datetime import datetime

MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_history.json")


def set_memory_file(path):
    """切换记忆文件（多角色时各自独立，避免聊天记录串味）"""
    global MEMORY_FILE
    MEMORY_FILE = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        _write([])


def _read():
    if not os.path.exists(MEMORY_FILE):
        return []
    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def _write(history):
    os.makedirs(os.path.dirname(MEMORY_FILE), exist_ok=True)
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def init_memory():
    if not os.path.exists(MEMORY_FILE):
        _write([])


MAX_HISTORY = 3000


def save_chat(user_input, oc_reply, source="rule"):
    history = _read()
    history.append({
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "user": user_input,
        "oc": oc_reply,
        "source": source,
    })
    if len(history) > MAX_HISTORY:
        history = history[-MAX_HISTORY:]
    _write(history)


def get_recent_chat(limit=20):
    return _read()[-limit:]


def get_context(limit=8):
    """给大模型用的上下文，按时间正序"""
    return _read()[-limit:]


def get_stats():
    history = _read()
    if not history:
        return {"total": 0, "first_time": "", "last_time": ""}
    return {
        "total": len(history),
        "first_time": history[0].get("time", ""),
        "last_time": history[-1].get("time", ""),
    }


def clear_memory():
    _write([])
