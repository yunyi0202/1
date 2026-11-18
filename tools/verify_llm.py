# -*- coding: utf-8 -*-
"""下载完成后实测：起 llama-server，用人设 Prompt 跑一轮真实对话"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = r"C:\Users\34211\Doubao\chats\2026-11-05\new-chat\oc-integrated-pet"
sys.path.insert(0, ROOT)
LOG = os.path.join(ROOT, "verify_log.txt")


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")


def find_exe():
    for root, _, files in os.walk(os.path.join(ROOT, "llama_runtime")):
        for n in files:
            if n.lower() == "llama-server.exe":
                return os.path.join(root, n)
    return None


def find_model():
    p = os.path.join(ROOT, "models", "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf")
    if os.path.exists(p) and os.path.getsize(p) > 3500 * 1024 * 1024:
        return p
    return None


def wait_up(timeout=120):
    for _ in range(timeout):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8080/v1/models", timeout=2) as r:
                if json.loads(r.read().decode()).get("data"):
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


log("==== 开始收尾验证 ====")
exe = find_exe()
model = find_model()
log(f"llama-server: {exe}")
log(f"模型: {model}")

if not exe or not model:
    log("依赖不完整，退出")
    sys.exit(0)

proc = subprocess.Popen(
    [exe, "-m", model, "--host", "127.0.0.1", "--port", "8080", "-c", "4096",
     "-ngl", "99", "--no-warmup"],
    cwd=os.path.dirname(exe),
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
)
log("已启动 llama-server，等待加载")
if not wait_up(180):
    log("服务未就绪（可能显存不足或加载慢）")
    sys.exit(0)
log("服务就绪")

from core.oc_profile import load_config, build_system_prompt
from core.llm_bridge import ChatEngine, load_config as load_llm

oc = load_config()
prompt = build_system_prompt(oc)
engine = ChatEngine(oc, prompt)
log(f"引擎状态：{engine.status}")

for q in ["今天吃了什么？", "你今天过得怎么样？"]:
    try:
        reply, source = engine.reply(q, [])
        log(f"问：{q} → [{source}] {reply}")
    except Exception as e:
        log(f"问：{q} → 失败 {e}")

log("==== 验证结束 ====")
