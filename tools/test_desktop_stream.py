# -*- coding: utf-8 -*-
"""离屏验证桌面聊天窗口的流式渲染（不弹窗、不打扰用户）。

检查点：
1. 流式过程中状态行被多次刷新（不是一次性出现）
2. 结束后正文只追加一条回复，不残留“正在想”
3. 情绪标签不泄漏到正文，且形象反馈被触发
"""

import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtWidgets import QApplication

from core import llama_runtime
from core.llm_bridge import ChatEngine
from desktop_pet import PetWindow


def main():
    if not llama_runtime.is_server_up():
        print("[server]", llama_runtime.start_server())
    app = QApplication([])
    pet = PetWindow()
    pet.show()
    pet.open_chat()
    chat = pet.chat_window
    engine = ChatEngine(pet.oc, pet.system_prompt)
    print("[engine] available=", engine.available)
    chat.attach_engine(engine.available, engine.status, engine)

    previews = []
    original_chunk = chat._on_chunk

    def spy_chunk(text):
        previews.append(text)
        original_chunk(text)

    chat._on_chunk = spy_chunk

    chat.input.setText("嘿，今天有什么好玩的事吗？")
    chat.send()

    started = time.time()
    deadline = started + 120
    while time.time() < deadline:
        app.processEvents()
        if chat.worker and chat.worker.isFinished():
            app.processEvents()
            break
        time.sleep(0.05)

    final = chat.view.toPlainText()
    tail = final[-160:].replace("\n", " / ")
    leaked = "<emo" in final or "<act" in final or "emo:" in final
    print(f"[耗时] {time.time() - started:.1f}s finished={chat.worker.isFinished()}")
    print(f"[流式刷新] {len(previews)} 次")
    print(f"[正文尾部] {tail}")
    print(f"[状态行隐藏] {not chat.stream_label.isVisible()}")
    print(f"[形象反馈] {pet._reaction} 剩余={round(pet._reaction_until - time.time(), 1)}s")
    print(f"[标签泄漏] {leaked}")

    ok = (
        chat.worker.isFinished()
        and not chat.stream_label.isVisible()
        and not leaked
        and pet._reaction is not None
        and "正在想" not in final
    )
    print("[结论]", "通过" if ok else "未通过")
    pet.quit_app()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
