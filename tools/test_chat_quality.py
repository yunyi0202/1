# -*- coding: utf-8 -*-
"""验证对话三项改动：清洗规则 / 历史过滤 / 新采样参数。

python tools/test_chat_quality.py
"""

import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.llm_bridge import build_messages, chat, is_real_turn, split_tags  # noqa: E402
from core.oc_profile import load_character_config, build_system_prompt  # noqa: E402
from core.reply_polish import polish  # noqa: E402

CASES = [
    "凨逸：「哇！你今天怎么这么开心呀？**首先**我要说你笑起来真好看。其次，我也跟着开心了。希望对你有所帮助！",
    "- 你是我的伙伴\n- 我一直都在\n我们还是一起去吹风吧",
    "诶！你也喜欢巧克力吗？？？太好了！！！",
    "哇——这个我可太懂了。我平时就爱躺在云上看星星，风一吹整个人都轻飘飘的。"
    "你也可以试试，晚上找个高一点的地方。不过记得穿厚点，别着凉了。风大的时候要注意安全。",
    "今天天气不错。",
]


def test_polish():
    print("=" * 64)
    print("① 清洗规则")
    for text in CASES:
        out = polish(text)
        flag = "相同" if out == text else "已改"
        print(f"\n  原文({flag})：{text}")
        print(f"  结果      ：{out}")


def test_filter():
    print("\n" + "=" * 64)
    print("② 历史过滤")
    history = [
        {"user": "[互动]", "oc": "哇！吓我一跳！", "source": "interaction"},
        {"user": "[互动]", "oc": "摸头好舒服", "source": "interaction"},
        {"user": "我今天吃了火锅", "oc": "哇！辣不辣？", "source": "llm"},
        {"user": "[表情]惊讶", "oc": "诶？！真的假的？", "source": "expression"},
        {"user": "你猜猜我今天吃的上面", "oc": "猜不着哎…", "source": "llm"},
    ]
    kept = [h for h in history if is_real_turn(h)]
    print(f"  输入 {len(history)} 条，保留 {len(kept)} 条：")
    for h in kept:
        print("   ", h["user"])


def test_chat():
    print("\n" + "=" * 64)
    print("③ 真实对话（新采样参数 + 过滤后的历史）")
    oc = load_character_config("凨逸")
    system = build_system_prompt(oc)
    history = [
        {"user": "[互动]", "oc": "哇！吓我一跳！", "source": "interaction"},
        {"user": "[互动]", "oc": "摸头好舒服", "source": "interaction"},
        {"user": "我最近作业好多", "oc": "啊……那要熬到几点啊", "source": "llm"},
    ]
    for question in ("你在干嘛呀", "我有点累", "你还记得我喜欢吃什么吗"):
        messages = build_messages(system, history, question)
        raw = chat(messages)
        reply, emo, act = split_tags(raw)
        print(f"\n  你：{question}")
        print(f"  原始：{raw!r}")
        print(f"  清洗：{polish(reply)}   [emo={emo} act={act}]")


if __name__ == "__main__":
    test_polish()
    test_filter()
    test_chat()
