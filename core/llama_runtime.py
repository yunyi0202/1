# -*- coding: utf-8 -*-
"""llama.cpp 本地推理运行时管理

- 定位 llama_runtime 目录下的 llama-server.exe 与 models 目录下的 GGUF 模型
- 按需自动启动本地服务（OpenAI 兼容接口 http://127.0.0.1:8080/v1）
- 提供就绪检测与关闭
"""

import glob
import json
import os
import subprocess

from core import sysinfo
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(BASE_DIR, "llama_runtime")
MODEL_DIR = os.path.join(BASE_DIR, "models")
PORT = 8090
BASE_URL = f"http://127.0.0.1:{PORT}/v1"

_proc = None


def find_server_exe():
    """递归查找 llama-server.exe"""
    if not os.path.isdir(RUNTIME_DIR):
        return None
    for root, _, files in os.walk(RUNTIME_DIR):
        for name in files:
            if name.lower() in ("llama-server.exe", "llama-server"):
                return os.path.join(root, name)
    return None


def find_model():
    """优先选择第一个分片的 GGUF"""
    if not os.path.isdir(MODEL_DIR):
        return None
    candidates = []
    for path in glob.glob(os.path.join(MODEL_DIR, "*.gguf")):
        name = os.path.basename(path)
        # 分片模型只取 00001
        if "of-0000" in name and "00001" not in name:
            continue
        candidates.append(path)
    candidates.sort(key=lambda p: os.path.getsize(p), reverse=True)
    return candidates[0] if candidates else None


def is_server_up(timeout=2):
    try:
        with urllib.request.urlopen(BASE_URL + "/models", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return bool(data.get("data"))
    except Exception:
        return False


def start_server(model_path=None, gpu_layers=99, ctx=4096):
    """启动 llama-server，返回 (成功?, 说明)"""
    global _proc
    if is_server_up():
        return True, "本地推理服务已在运行"

    exe = find_server_exe()
    if not exe:
        return False, "未找到 llama-server.exe（llama_runtime 目录为空或未解压）"
    model_path = model_path or find_model()
    if not model_path:
        return False, "未找到 GGUF 模型文件（models 目录为空）"

    avail = sysinfo.available_mb()
    # 加载 Qwen 7B 实测要吃掉约 3GB 系统内存，低于这个数会直接触发系统内存告警
    if avail is not None and avail < 2800:
        return False, (
            f"可用内存只剩 {avail}MB（加载模型约需 3000MB）。"
            "先关掉浏览器/游戏/ComfyUI 等程序再启动桌宠"
        )

    args = [
        exe,
        "-m", model_path,
        "--host", "127.0.0.1",
        "--port", str(PORT),
        "-c", str(ctx),
        "-ngl", str(gpu_layers),
        "--no-warmup",
    ]
    try:
        _proc = subprocess.Popen(
            args,
            cwd=os.path.dirname(exe),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        return False, f"启动 llama-server 失败：{e}"

    for _ in range(90):
        if is_server_up():
            # mmap 加载完会有 1-2GB 文件页留在工作集里，刷一次立刻还回去
            freed = sysinfo.trim_working_set()
            note = f"，回收 {freed}MB 工作集" if freed else ""
            return True, f"本地推理服务已启动（模型 {os.path.basename(model_path)}{note}）"
        if _proc.poll() is not None:
            return False, "llama-server 进程已退出，可能是显存不足或模型文件损坏"
        time.sleep(1)
    return False, "本地推理服务启动超时（模型加载较慢，可稍等再试）"


def stop_server():
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
        _proc = None
        return True
    return False


def status():
    """返回运行时状态摘要"""
    return {
        "server_exe": find_server_exe(),
        "model": find_model(),
        "running": is_server_up(1),
        "base_url": BASE_URL,
    }
