# -*- coding: utf-8 -*-
"""对话链路自测：验证流式输出、情绪标签解析、非流式回退。

用法：python tools/test_dialogue.py
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core import llama_runtime
from core.emotion_tags import TagStreamFilter, split_tags
from core.llm_bridge import ChatEngine
from core.oc_profile import build_system_prompt, load_config

QUESTIONS = [
    "今天过得怎么样？",
    "我有点累，不想干活了。",
    "你刚才是不是又偷偷跑出去玩了？",
]


def main():
    if not llama_runtime.is_server_up():
        ok, msg = llama_runtime.start_server()
        print(f"[server] {ok} {msg}")
        if not ok:
            return
    oc = load_config()
    engine = ChatEngine(oc, build_system_prompt(oc))
    print(f"[engine] available={engine.available} stream={engine.cfg.get('stream')}")
    print(f"[params] temp={engine.cfg.get('temperature')} top_p={engine.cfg.get('top_p')} "
          f"top_k={engine.cfg.get('top_k')} rep={engine.cfg.get('repeat_penalty')}")

    for question in QUESTIONS:
        print("\n" + "-" * 60)
        print("用户：", question)
        print(f"{oc.get('name', 'OC')}（流式）：", end="", flush=True)
        pieces, printer = [], TagStreamFilter()
        for piece in engine.stream(question, []):
            pieces.append(piece)
            text = printer.feed(piece)
            if text:
                print(text, end="", flush=True)
        print(printer.flush())
        clean, emo, act = split_tags("".join(pieces))
        print(f"  → 解析：emo={emo} act={act}")
        print(f"  → 干净文本：{clean!r}")
        assert "<" not in clean and "emo:" not in clean, "标签泄漏进正文了"

    print("\n" + "-" * 60)
    reply, source = engine.reply("用一句话跟我打个招呼", [])
    print(f"[非流式] source={source} emo={engine.last_emotion} act={engine.last_action}")
    print("  ", reply)


if __name__ == "__main__":
    main()
