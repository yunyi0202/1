# -*- coding: utf-8 -*-
"""llama.cpp 本地推理运行时管理

- 定位 llama_runtime 目录下的 llama-server.exe 与 models 目录下的 GGUF 模型
- 按需自动启动本地服务（OpenAI 兼容接口 http://127.0.0.1:8090/v1）
- 提供就绪检测与关闭
"""

import glob
import json
import os
import socket
import subprocess

from core import sysinfo
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME_DIR = os.path.join(BASE_DIR, "llama_runtime")
MODEL_DIR = os.path.join(BASE_DIR, "models")
PORT = 8090
BASE_URL = f"http://127.0.0.1:{PORT}/v1"
SERVER_PID_FILE = os.path.join(BASE_DIR, "assets", "llama.pid")

_proc = None
_owned = False       # 这个服务是不是本次启动的（决定退出时要不要关掉）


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


def port_in_use(timeout=0.35):
    """端口有人监听就算 True（哪怕模型还没加载完）。

    只看 /models 是不够的：llama-server 从监听端口到能应答有十几秒空窗，
    这个窗口里再启动一次就会拉起第二个 llama-server，两个都绑 8090，
    内存白吃 3GB，桌宠反而因为「可用内存不足」放弃加载模型。
    """
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=timeout):
            return True
    except OSError:
        return False


def start_server(model_path=None, gpu_layers=99, ctx=4096):
    """启动 llama-server，返回 (成功?, 说明)"""
    global _proc, _owned
    if is_server_up():
        _owned = False
        return True, "本地推理服务已在运行"

    # 端口已被占用但还没应答：说明有别处（或上次退出后残留）的 llama-server
    # 正在加载模型。这时必须等它，不能再起一个。
    if port_in_use():
        for _ in range(60):
            if is_server_up():
                _owned = False
                sysinfo.trim_working_set()
                return True, "已连接到正在加载的本地推理服务"
            time.sleep(1)
        return False, (
            f"端口 {PORT} 被占用但服务无响应。可能是上次异常退出残留的 llama-server，"
            "在任务管理器结束 llama-server.exe 后重启桌宠即可"
        )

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

    _owned = True
    _write_pid(_proc.pid)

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


def _write_pid(pid):
    try:
        os.makedirs(os.path.dirname(SERVER_PID_FILE), exist_ok=True)
        with open(SERVER_PID_FILE, "w", encoding="utf-8") as handle:
            handle.write(str(pid))
    except Exception:
        pass


def force_stop():
    """无条件结束本机那份 llama-server（哪怕它是本次进程之外启动的）。

    生图需要 5~6GB 显存，对话模型正占着时 SDXL 会 OOM 或出黑图，
    所以在跑 ComfyUI 之前要能把它让出来。
    """
    try:
        with open(SERVER_PID_FILE, "r", encoding="utf-8") as handle:
            pid = int((handle.read() or "0").strip() or 0)
    except Exception:
        pid = 0
    if not pid:
        return False
    killed = _kill_pid(pid)
    # 只有确实死了才清 pid 文件：之前无论成败都清，结果服务还活着、pid 却丢了，
    # 之后再也找不到这个孤儿，它就一直占着 8090 和几 GB 显存
    if not killed:
        return False
    try:
        os.remove(SERVER_PID_FILE)
    except OSError:
        pass
    global _proc, _owned
    _proc = None
    _owned = False
    return True


def _kill_pid(pid):
    """结束进程并确认它真的没了（taskkill 可能因权限静默失败）"""
    try:
        import psutil
        proc = psutil.Process(pid)
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:      # noqa: BLE001
            proc.kill()
            try:
                proc.wait(timeout=3)
            except Exception:  # noqa: BLE001
                pass
        return not psutil.pid_exists(pid)
    except ImportError:
        pass
    except Exception:          # noqa: BLE001
        return False
    try:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       capture_output=True, timeout=10)
    except Exception:          # noqa: BLE001
        return False
    time.sleep(0.6)
    return not port_in_use()


def kill_orphans():
    """结束「上次异常退出」留下的 llama-server。

    桌宠被强杀（任务管理器、taskkill）时不会走 closeEvent，llama-server 就成了
    孤儿进程：仍占着 8090 和 3GB 内存，下次启动只能再起一个，两个一起把内存吃光，
    最后桌宠判定「内存不足」直接不加载模型。这里在启动前按 pid 文件清掉自己那份。
    """
    killed = 0
    try:
        with open(SERVER_PID_FILE, "r", encoding="utf-8") as handle:
            pid = int((handle.read() or "0").strip() or 0)
    except Exception:
        pid = 0
    if pid and is_server_up(timeout=1):
        return 0          # 服务是活的，可能是别处共用，别动
    if pid:
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=10)
            killed += 1
        except Exception:
            pass
    try:
        os.remove(SERVER_PID_FILE)
    except OSError:
        pass
    return killed


def stop_server():
    global _proc, _owned
    if _proc and _proc.poll() is None:
        _proc.terminate()
        _proc = None
        _owned = False
        try:
            os.remove(SERVER_PID_FILE)
        except OSError:
            pass
        return True
    return False


def owns_server():
    """当前跑着的服务是不是本次启动的（退出时只有自己起的才关）"""
    return _owned


def status():
    """返回运行时状态摘要"""
    return {
        "server_exe": find_server_exe(),
        "model": find_model(),
        "running": is_server_up(1),
        "base_url": BASE_URL,
    }
