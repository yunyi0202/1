# -*- coding: utf-8 -*-
"""把历史里「用户真的说过的话」重新提炼一遍，补成长期记忆。

修掉「提炼时把 [互动] 台词也喂进去」的问题之后，历史里那些真实对话还没沉淀，
用它补一次。可以反复跑，重复的事实会被去重。

python tools/rebuild_memory.py [角色名]
"""

import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.llm_bridge import chat  # noqa: E402
from memory import long_term  # noqa: E402

BATCH = 8


def main():
    char = sys.argv[1] if len(sys.argv) > 1 else "凨逸"
    history_path = os.path.join(BASE_DIR, "memory", f"chat_history_{char}.json")
    if not os.path.exists(history_path):
        print(f"[ERROR] 找不到历史：{history_path}")
        return 1
    long_term.set_store_path(os.path.join(BASE_DIR, "memory", f"long_term_{char}.json"))

    history = json.load(open(history_path, encoding="utf-8"))
    turns = []
    for item in history:
        source = item.get("source") or ""
        if source and source != "llm":
            continue
        user = (item.get("user") or "").strip()
        if not user or user.startswith("["):
            continue
        turns.append({"user": user, "oc": item.get("oc", "")})

    print(f"{char}：真实对话 {len(turns)} 轮，现有长期记忆 {long_term.count()} 条")
    if not turns:
        print("没有可提炼的真实对话。")
        return 0

    total_added = 0
    for start in range(0, len(turns), BATCH):
        chunk = turns[start:start + BATCH]
        if len(chunk) < 2:
            continue
        prompt = long_term.build_extract_prompt(chunk)
        try:
            text = chat([{"role": "user", "content": prompt}])
        except Exception as exc:      # noqa: BLE001
            print(f"  第 {start // BATCH + 1} 批请求失败：{exc}")
            continue
        items = long_term.parse_extract(text)
        added = long_term.add_facts(items)
        total_added += added
        print(f"  第 {start // BATCH + 1} 批：抽出 {len(items)} 条，新增 {added} 条")

    print(f"\n完成：本次新增 {total_added} 条，现在共 {long_term.count()} 条")
    print("内容：")
    for text, kind, stamp in long_term.all_facts():
        print(f"  [{kind}] {text}   ({stamp})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
