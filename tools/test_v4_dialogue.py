# -*- coding: utf-8 -*-
"""验证 4/5/6/7 四项：标签多样性、场景注入、摘要注入、主动搭话。

python tools/test_v4_dialogue.py
"""

import io
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import os
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.emotion_tags import split_tags  # noqa: E402
from core.llm_bridge import ChatEngine, chat  # noqa: E402
from core.oc_profile import build_system_prompt, load_character_config  # noqa: E402
from core.reply_polish import polish  # noqa: E402
from core.scene_examples import render_scene_block  # noqa: E402
from memory import chat_summary, long_term  # noqa: E402


def main():
    oc = load_character_config("凨逸")
    system = build_system_prompt(oc)
    engine = ChatEngine(oc, system)
    long_term.set_store_path(os.path.join(BASE_DIR, "memory", "long_term_凨逸.json"))
    chat_summary.set_store_path(os.path.join(BASE_DIR, "memory", "chat_summary_凨逸.json"))

    print("=" * 66)
    print("① 标签多样性（同一批问题，看情绪/动作是否还都一个样）")
    history = [{"user": "我最近作业好多", "oc": "啊……那要熬到几点啊", "source": "llm"}]
    for question in ("今天被老师夸了！", "我有点撑不住了", "你在干嘛", "我明天要考试"):
        engine.memory_block = long_term.format_for_prompt(long_term.recall(question, k=4))
        engine.summary_block = chat_summary.get()
        reply, source = engine.reply(question, history)
        scene = "有场景示例" if engine.scene_block else "无"
        print(f"\n  你：{question}   [{scene}]")
        print(f"  它：{reply}")
        print(f"  标签：emo={engine.last_emotion}  act={engine.last_action}")

    print("\n" + "=" * 66)
    print("② 主动搭话（模拟闲置 40 分钟）")
    facts = long_term.recent(4)
    summary = chat_summary.stats()[0]
    for _ in range(2):
        hints = []
        if facts:
            hints.append("你知道的这些事：" + "；".join(facts[:4]))
        if summary:
            hints.append("你们上次聊到：" + summary)
        context = "\n".join(hints) or "（你对他还没有多少了解）"
        prompt = (
            f"现在是{time.strftime('%H:%M')}，你已经 40 分钟没跟他说话了。\n"
            f"{context}\n\n"
            "请主动跟他说一句话，像随口搭话那样自然：\n"
            "- 20 字以内，一句话，不要提问式开场（不要「在吗」「你好」）\n"
            "- 可以从上面的信息里挑一个由头，但不要复述资料、不要列举\n"
            "- 不要在句子里出现「根据」「你之前说」这种转述口吻\n"
            "- 结尾带情绪和动作标签，格式 <emo:xxx><act:xxx>"
        )
        raw = chat([
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ], engine.cfg)
        reply, emo, act = split_tags(raw)
        print(f"\n  主动：{polish(reply)}   [emo={emo} act={act}]")


if __name__ == "__main__":
    main()
