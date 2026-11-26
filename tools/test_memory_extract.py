# -*- coding: utf-8 -*-
"""实测一次长期记忆提炼：把最近 10 轮真实对话喂给本地模型，看它到底吐了什么。

python tools/test_memory_extract.py
"""

import io
import json
import os
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.llm_bridge import chat  # noqa: E402
from memory import long_term  # noqa: E402

HISTORY = os.path.join(BASE_DIR, "memory", "chat_history_凨逸.json")


def main():
    history = json.load(open(HISTORY, encoding="utf-8"))
    real = [x for x in history
            if x.get("source") == "llm" and not (x.get("user") or "").startswith("[")]
    turns = [{"user": x.get("user", ""), "oc": x.get("oc", "")} for x in real[-10:]]
    print(f"取 {len(turns)} 轮真实对话：")
    for t in turns:
        print("  用户：", t["user"][:50])

    prompt = long_term.build_extract_prompt(turns)
    started = time.time()
    print(f"\nprompt 长度 {len(prompt)} 字，开始请求……")
    text = chat([{"role": "user", "content": prompt}])
    print(f"耗时 {time.time() - started:.1f}s")
    print("=" * 60)
    print("模型原始输出：")
    print(text)
    print("=" * 60)
    items = long_term.parse_extract(text)
    print(f"解析出 {len(items)} 条：")
    for t, kind in items:
        print("  ", kind, "|", t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
