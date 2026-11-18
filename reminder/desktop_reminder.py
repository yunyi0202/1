# -*- coding: utf-8 -*-
"""桌面提醒模块（含本地持久化）

- 提醒任务落盘，重启不丢
- 支持每日重复 / 一次性
- 程序运行期间可检测到点提醒
"""

import json
import os
from datetime import datetime, timedelta

REMINDER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reminders.json")


def _read():
    if not os.path.exists(REMINDER_FILE):
        return []
    try:
        with open(REMINDER_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def _write(tasks):
    os.makedirs(os.path.dirname(REMINDER_FILE), exist_ok=True)
    with open(REMINDER_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)


def add_reminder(reminder_time, content, repeat="daily"):
    """repeat: daily 每天重复 / once 只提醒一次"""
    tasks = _read()
    for t in tasks:
        # 同时间同内容不重复添加，避免多次启动堆叠
        if t.get("time") == reminder_time and t.get("content") == content:
            t["repeat"] = repeat
            t["enabled"] = True
            _write(tasks)
            return t
    task = {
        "time": reminder_time,
        "content": content,
        "repeat": repeat,
        "enabled": True,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "last_triggered": "",
    }
    tasks.append(task)
    _write(tasks)
    return task


def get_today_reminders():
    return [t for t in _read() if t.get("enabled", True)]


def delete_reminder(index):
    tasks = _read()
    if 0 <= index < len(tasks):
        removed = tasks.pop(index)
        _write(tasks)
        return removed
    return None


def pop_due_reminder(now=None):
    """取出当前应触发的提醒，没有则返回 None"""
    now = now or datetime.now()
    tasks = _read()
    for t in tasks:
        if not t.get("enabled", True):
            continue
        try:
            hh, mm = [int(x) for x in t["time"].split(":")]
        except Exception:
            continue
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        last = t.get("last_triggered") or ""
        # 触发窗口：到点后 10 分钟内，且当天没触发过
        if target <= now <= target + timedelta(minutes=10) and last[:10] != now.strftime("%Y-%m-%d"):
            t["last_triggered"] = now.strftime("%Y-%m-%d %H:%M")
            if t.get("repeat") == "once":
                t["enabled"] = False
            _write(tasks)
            return t
    return None
