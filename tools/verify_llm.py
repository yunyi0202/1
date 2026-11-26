# -*- coding: utf-8 -*-
"""检查本地对话后端是否可用，并真的跑一轮问答。

不自己起服务、不写死路径：直接复用 core.llm_bridge 的探测逻辑，
读 assets/llm_config.json，所以结果和桌宠里看到的一致。

用法：
    python tools/verify_llm.py                     # 默认问一句
    python tools/verify_llm.py "你今天心情怎么样"   # 自定义问题
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.llm_bridge import ChatEngine  # noqa: E402
from core.oc_profile import build_system_prompt, load_config  # noqa: E402


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    oc = load_config()
    engine = ChatEngine(oc, build_system_prompt(oc))

    print(f"角色：{oc.get('name') or '（未配置）'}")
    print(f"后端：{'可用' if engine.available else '不可用'}")
    print(f"说明：{engine.status}")
    print(f"模型：{engine.cfg.get('model') or '（未指定）'}")
    print(f"地址：{engine.cfg.get('base_url')}")

    question = args[0] if args else "用一句话介绍一下你自己"
    reply, source = engine.reply(question, [])
    print(f"\n问：{question}")
    print(f"答[{source}]：{reply}")
    if not engine.available:
        print("\n提示：后端不可用时走的是规则回复（interaction/pet_interaction.py），")
        print("      想让角色自由聊天，按 README「快速开始」放好 llama.cpp 与 GGUF 模型。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
