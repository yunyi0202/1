# -*- coding: utf-8 -*-
"""自定义 OC 桌宠 · 整合启动入口

模块：
1. 人设录入与标准化（core/oc_profile.py）
2. 立绘提示词 + 角色 Prompt 自动生成
3. 本地大模型对话（core/llm_bridge.py → Ollama），不可用时自动降级规则回复
4. 本地对话记忆（memory/chat_memory.py）
5. 桌宠互动台词（interaction/pet_interaction.py）
6. 桌面提醒（reminder/desktop_reminder.py）
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from core.oc_profile import (
    load_config, save_config, collect_from_input, save_prompt_files,
)
from core.llm_bridge import ChatEngine, load_config as load_llm_config, detect_backend
from core.emotion_tags import TagStreamFilter, split_tags
from core import llama_runtime
from memory.chat_memory import init_memory, save_chat, get_context, get_stats, clear_memory
from interaction.pet_interaction import get_random_interaction
from reminder.desktop_reminder import (
    add_reminder, get_today_reminders, pop_due_reminder, delete_reminder,
)

LINE = "=" * 56


def show_banner():
    print(LINE)
    print("        自定义 OC 桌宠 · 整合版 v2")
    print(LINE)


def setup_oc():
    existing = load_config()
    if existing:
        print(f"\n检测到已保存的 OC 人设：{existing['name']}")
        print(f"  性格：{existing['personality']}")
        print(f"  外貌：{existing['appearance']}")
        choice = input("使用这个人设请回车；输入 n 重新录入：").strip().lower()
        if choice != "n":
            return existing
    oc = collect_from_input()
    save_config(oc)
    print("\n✅ 人设已保存到 assets/oc_config.json")
    return oc


def setup_reminders(oc):
    tasks = get_today_reminders()
    if not tasks:
        add_reminder("19:00", f"{oc['name']}想跟你说说话，别忙忘了", repeat="daily")
        tasks = get_today_reminders()
    print("\n✅ 模块4 - 桌面提醒（已持久化，重启不丢）：")
    for i, t in enumerate(tasks, 1):
        repeat = "每天" if t.get("repeat") == "daily" else "一次"
        print(f"   {i}. {t['time']}（{repeat}）- {t['content']}")


def show_help():
    print("""
可用指令：
  /t      触发一次桌宠互动（摸头、戳一下等）
  /i      查看当前 OC 人设
  /r      查看提醒清单
  /a HH:MM 内容    新增提醒（例：/a 08:30 记得吃早饭）
  /d 序号          删除第几条提醒
  /m      查看聊天记忆统计
  /clear  清空本地聊天记忆
  /llm    查看本地模型状态
  /q      退出
""")


def chat_loop(oc, engine):
    print(LINE)
    print(f"开始和 {oc['name']} 聊天（输入 /help 查看指令）")
    print(LINE)
    print(f"{oc['name']}：{oc.get('greeting')}")

    while True:
        due = pop_due_reminder()
        if due:
            print(f"\n⏰ [{oc['name']}] {due['content']}（{due['time']}）")

        try:
            raw = input(f"\n{oc['user_call']}：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n（对话结束）")
            break

        if not raw:
            continue

        cmd = raw.lower()
        if cmd == "/q":
            print(f"{oc['name']}：那我先歇会儿啦，随时来找我～")
            break
        if cmd == "/help":
            show_help()
            continue
        if cmd == "/t":
            reply = get_random_interaction(oc)
            print(f"{oc['name']}：{reply}")
            save_chat("[互动]", reply, "interaction")
            continue
        if cmd == "/i":
            print(f"\n【{oc['name']}】")
            for key, label in [
                ("species", "种族"), ("age", "年龄"), ("personality", "性格"),
                ("appearance", "外貌"), ("background", "背景"), ("likes", "喜欢"),
                ("dislikes", "讨厌"), ("dream", "梦想"), ("speech_style", "说话风格"),
                ("relationship", "关系"),
            ]:
                value = oc.get(key)
                if isinstance(value, list):
                    value = "、".join(value)
                print(f"  {label}：{value or '未设定'}")
            continue
        if cmd == "/r":
            tasks = get_today_reminders()
            print("\n提醒清单：")
            if not tasks:
                print("  （暂无）")
            for i, t in enumerate(tasks, 1):
                print(f"  {i}. {t['time']} - {t['content']}")
            continue
        if cmd.startswith("/a "):
            body = raw[3:].strip()
            parts = body.split(" ", 1)
            if len(parts) == 2 and ":" in parts[0]:
                add_reminder(parts[0], parts[1], repeat="daily")
                print(f"✅ 已添加提醒：{parts[0]} - {parts[1]}")
            else:
                print("格式：/a HH:MM 内容")
            continue
        if cmd.startswith("/d "):
            try:
                idx = int(raw[3:].strip()) - 1
                removed = delete_reminder(idx)
                print(f"✅ 已删除：{removed['content']}" if removed else "序号不存在")
            except ValueError:
                print("格式：/d 序号")
            continue
        if cmd == "/m":
            s = get_stats()
            print(f"\n聊天记忆：共 {s['total']} 轮，首次 {s['first_time'] or '-'}，最近 {s['last_time'] or '-'}")
            continue
        if cmd == "/clear":
            confirm = input("确认清空全部聊天记忆？(y/n)：").strip().lower()
            if confirm == "y":
                clear_memory()
                print("✅ 已清空")
            continue
        if cmd == "/llm":
            ok, status, models = detect_backend(load_llm_config())
            print(f"\n本地模型状态：{'可用' if ok else '不可用'}")
            print(f"  说明：{status}")
            continue

        history = get_context(limit=8)
        reply, source = "", "rule"
        if engine.available and engine.cfg.get("stream", True):
            pieces, printer = [], TagStreamFilter()
            try:
                print(f"{oc['name']}：", end="", flush=True)
                for piece in engine.stream(raw, history):
                    pieces.append(piece)
                    text = printer.feed(piece)
                    if text:
                        print(text, end="", flush=True)
                print(printer.flush())
                reply, emo, act = split_tags("".join(pieces))
                engine.last_emotion, engine.last_action = emo, act
                source = "llm" if reply else "rule"
            except Exception as exc:
                print(f"\n（流式中断，改用普通请求：{exc}）")
                reply = ""
        if not reply:
            reply, source = engine.reply(raw, history)
            print(f"{oc['name']}：{reply}")
        save_chat(raw, reply, source)


def main():
    show_banner()
    init_memory()

    oc = setup_oc()

    portrait_prompt, system_prompt = save_prompt_files(oc)
    print("\n✅ 模块1 - 立绘提示词（assets/oc_portraits/portrait_prompt.txt）")
    print(f"   {portrait_prompt}")
    print("\n✅ 模块2 - 角色 Prompt（assets/character_prompt.txt）")
    print("   已写入性格、外貌、说话风格、与用户的关系设定")

    ok, msg, _ = detect_backend(load_llm_config())
    if not ok and llama_runtime.find_server_exe() and llama_runtime.find_model():
        print("\n正在启动本地推理服务（首次加载模型需要一点时间）……")
        ok, msg = llama_runtime.start_server()

    engine = ChatEngine(oc, system_prompt)
    print("\n" + ("✅" if engine.available else "⚠️ ") + f" 模块3 - 对话大脑：{engine.status}")
    if engine.available:
        print("   完全本地运行，对话数据不出本机")
    else:
        print("   当前为本地规则模式（只能答设定内话题）。")
        print("   想自由闲聊：确认 llama_runtime/ 和 models/ 已放好运行时与 GGUF 模型后重启；")
        print("                或安装 Ollama 后执行  ollama pull qwen2.5:7b  再重启本程序。")

    setup_reminders(oc)

    print("✅ 模块5 - 桌宠互动：已就绪")

    chat_loop(oc, engine)

    core_bat = os.path.join(BASE_DIR, "core_vtuber", "start_windows.bat")
    if os.path.exists(core_bat):
        print("\n检测到 Open-LLM-VTuber 核心程序，可另行启动桌宠窗口模式。")


if __name__ == "__main__":
    main()
