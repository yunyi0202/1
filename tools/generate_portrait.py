# -*- coding: utf-8 -*-
"""用本地 ComfyUI + SDXL 根据当前 OC 人设生成 Q 版立绘。

用法：
1. 先运行 python tools/setup_comfyui.py 完成部署
2. 再运行 python tools/generate_portrait.py（脚本会自动启动 ComfyUI）
"""

import json
import os
import random
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.oc_profile import build_portrait_prompt, load_config, slug  # noqa: E402
from tools.setup_comfyui import find_comfy_root  # noqa: E402

COMFY_HOST = "http://127.0.0.1:8188"
PORTRAIT_DIR = os.path.join(BASE_DIR, "assets", "oc_portraits")
PROMPT_FILE = os.path.join(PORTRAIT_DIR, "portrait_prompt.txt")
CHECKPOINT = "sd_xl_base_1.0.safetensors"
IPADAPTER_FILE = "ip-adapter-plus_sdxl_vit-h.safetensors"
CLIP_VISION_FILE = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"

# 由 configure() 按当前 OC 填充
REFERENCE_IMAGE = None
REF_INPUT_NAME = "reference.png"


def find_reference(oc):
    """找当前 OC 的参考图：配置字段 → 名字约定 → 目录里唯一的一张"""
    explicit = oc.get("reference")
    if explicit:
        path = explicit if os.path.isabs(explicit) else os.path.join(BASE_DIR, explicit)
        if os.path.exists(path):
            return path
    name = slug(oc)
    for candidate in (f"{name}_chibi_ref.png", f"{name}_ref.png"):
        path = os.path.join(PORTRAIT_DIR, candidate)
        if os.path.exists(path):
            return path
    import glob

    found = sorted(glob.glob(os.path.join(PORTRAIT_DIR, "*_ref.png")))
    return found[0] if len(found) == 1 else None


def configure(oc):
    """按当前 OC 设定参考图与 ComfyUI input 里的文件名"""
    global REFERENCE_IMAGE, REF_INPUT_NAME
    REFERENCE_IMAGE = find_reference(oc)
    REF_INPUT_NAME = f"{slug(oc)}_ref.png"
    return REFERENCE_IMAGE

NEGATIVE_PROMPT = (
    "yellow body, yellow fur, white body, human, human face, human skin, human hair, "
    "anime girl, armor, helmet, horns, multiple tails, background scenery, night sky, "
    "moon in background, stars in background, lowres, bad anatomy, bad hands, extra fingers, "
    "missing fingers, deformed, blurry, watermark, text, signature, jpeg artifacts, ugly, duplicate"
)


def http_get_json(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def http_post_json(url, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def server_alive():
    try:
        http_get_json(COMFY_HOST + "/system_stats", timeout=3)
        return True
    except Exception:
        return False


_comfy_proc = None


def comfy_pid():
    """从 netstat 里找到监听 8188 的进程，ComfyUI 是 bat 拉起的，靠端口找更靠谱"""
    try:
        output = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True,
            timeout=15, encoding="utf-8", errors="ignore",
        ).stdout or ""
    except Exception:
        return None
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(":8188") and parts[3] == "LISTENING":
            return parts[-1]
    return None


def stop_comfyui():
    """释放 ComfyUI 占用的内存/显存"""
    pid = comfy_pid()
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, text=True)
        print("已关闭 ComfyUI，释放内存与显存")
        return True
    print("ComfyUI 未在运行")
    return False


def start_comfyui():
    global _comfy_proc
    comfy_root = find_comfy_root()
    if not comfy_root:
        raise RuntimeError("未找到 ComfyUI，请先运行 python tools/setup_comfyui.py")

    portable_root = os.path.dirname(comfy_root)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    bat = os.path.join(portable_root, "run_nvidia_gpu.bat")

    if os.path.exists(bat):
        print(f"正在启动本地 ComfyUI：{bat}")
        _comfy_proc = subprocess.Popen(
            f'"{bat}"', cwd=portable_root, shell=True, creationflags=flags
        )
    else:
        python_exe = os.path.join(portable_root, "python_embeded", "python.exe")
        main_py = os.path.join(comfy_root, "main.py")
        if not os.path.exists(python_exe) or not os.path.exists(main_py):
            raise FileNotFoundError("未找到 ComfyUI 启动脚本或内置 Python，请先完整解压。")
        print("正在启动本地 ComfyUI（python_embeded）...")
        _comfy_proc = subprocess.Popen(
            [python_exe, "-s", main_py, "--windows-standalone-build"],
            cwd=portable_root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )

    for _ in range(120):
        if server_alive():
            print("ComfyUI 已就绪")
            return
        time.sleep(2)
    raise TimeoutError("ComfyUI 启动超时，请手动运行 run_nvidia_gpu.bat 检查报错")


def read_positive_prompt():
    english_prompt = os.path.join(PORTRAIT_DIR, "portrait_prompt_en.txt")
    if os.path.exists(english_prompt):
        with open(english_prompt, "r", encoding="utf-8") as handle:
            base = handle.read().strip()
    elif os.path.exists(PROMPT_FILE):
        with open(PROMPT_FILE, "r", encoding="utf-8") as handle:
            base = handle.read().strip()
    else:
        oc = load_config() or {}
        base = build_portrait_prompt(oc)

    return (
        f"{base}, best quality, highly detailed, vibrant colors, sharp focus, "
        "consistent character design, cute chibi mascot"
    )


def ipadapter_ready():
    root = find_comfy_root()
    if not root:
        return False
    ipadapter_path = os.path.join(root, "models", "ipadapter", IPADAPTER_FILE)
    clip_path = os.path.join(root, "models", "clip_vision", CLIP_VISION_FILE)
    node_path = os.path.join(root, "custom_nodes", "ComfyUI_IPAdapter_plus")
    return os.path.exists(ipadapter_path) and os.path.exists(clip_path) and os.path.isdir(node_path)


def prepare_reference():
    """把参考立绘放进 ComfyUI 的 input 目录，供 LoadImage 读取。"""
    root = find_comfy_root()
    if not root:
        raise RuntimeError("未找到 ComfyUI")
    input_dir = os.path.join(root, "input")
    os.makedirs(input_dir, exist_ok=True)
    destination = os.path.join(input_dir, REF_INPUT_NAME)
    shutil.copy2(REFERENCE_IMAGE, destination)
    return REF_INPUT_NAME


def build_workflow(positive, negative, seed, use_ipadapter=False):
    model_ref = ["1", 0]
    workflow = {
        "1": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": CHECKPOINT},
        },
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": positive, "clip": ["1", 1]},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": negative, "clip": ["1", 1]},
        },
        "4": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": 832, "height": 1216, "batch_size": 1},
        },
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": 28,
                "cfg": 7.0,
                "sampler_name": "euler",
                "scheduler": "normal",
                "model": model_ref,
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0],
                "denoise": 1.0,
            },
        },
        "6": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["5", 0], "vae": ["1", 2]},
        },
        "7": {
            "class_type": "SaveImage",
            "inputs": {"images": ["6", 0], "filename_prefix": "OC_Chibi_Portrait"},
        },
    }

    if use_ipadapter:
        workflow["10"] = {
            "class_type": "LoadImage",
            "inputs": {"image": REF_INPUT_NAME},
        }
        workflow["11"] = {
            "class_type": "IPAdapterUnifiedLoader",
            "inputs": {
                "model": ["1", 0],
                "preset": "PLUS (high strength)",
            },
        }
        workflow["12"] = {
            "class_type": "IPAdapterAdvanced",
            "inputs": {
                "model": ["11", 0],
                "ipadapter": ["11", 1],
                "image": ["10", 0],
                "weight": 1.0,
                "weight_type": "linear",
                "combine_embeds": "concat",
                "start_at": 0.0,
                "end_at": 1.0,
                "embeds_scaling": "K+mean(V) w/ C penalty",
            },
        }
        workflow["5"]["inputs"]["model"] = ["12", 0]

    return workflow


def wait_for_result(prompt_id, timeout=900):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            history = http_get_json(f"{COMFY_HOST}/history/{prompt_id}", timeout=5)
            if prompt_id in history:
                outputs = history[prompt_id].get("outputs", {})
                for node in outputs.values():
                    images = node.get("images", [])
                    if images:
                        return images[0]
        except Exception:
            pass
        time.sleep(2)
    raise TimeoutError("等待 ComfyUI 生成结果超时")


def download_image(image_info, destination):
    params = (
        f"filename={urllib.parse.quote(image_info['filename'])}"
        f"&subfolder={urllib.parse.quote(image_info.get('subfolder', ''))}"
        f"&type={urllib.parse.quote(image_info.get('type', 'output'))}"
    )
    url = f"{COMFY_HOST}/view?{params}"
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    with open(destination, "wb") as handle:
        handle.write(data)


def main():
    oc = load_config() or {}
    reference = configure(oc)
    started_here = False
    if not server_alive():
        start_comfyui()
        started_here = True

    use_ipadapter = (
        "--no-ipadapter" not in sys.argv and ipadapter_ready() and bool(reference)
    )
    positive = read_positive_prompt()
    if use_ipadapter:
        prepare_reference()
        positive += (
            ", exact same character design as the reference image, "
            "same fur colors, same markings, same outfit"
        )
        print(f"已启用 IP-Adapter：参考图 {os.path.basename(reference)} 将约束角色毛色、花纹和配色。")
    elif not reference:
        print("没有找到当前角色的参考图，使用纯文字提示词生成。")
        print("  参考图请放到 assets/oc_portraits/{角色名}_chibi_ref.png，或在 oc_config.json 里写 reference 字段。")
    else:
        print("未检测到 IP-Adapter，使用纯文字提示词生成。")

    seed = random.randint(1, 2 ** 31 - 1)
    payload = {
        "prompt": build_workflow(positive, NEGATIVE_PROMPT, seed, use_ipadapter),
        "client_id": str(uuid.uuid4()),
    }

    print("已提交生成任务，本地 SDXL 正在绘制（首次约需几十秒到数分钟）...")
    result = http_post_json(f"{COMFY_HOST}/prompt", payload, timeout=30)
    prompt_id = result.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"提交任务失败：{result}")

    image_info = wait_for_result(prompt_id)
    os.makedirs(PORTRAIT_DIR, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    destination = os.path.join(PORTRAIT_DIR, f"local_chibi_portrait_{timestamp}.png")
    download_image(image_info, destination)
    print(f"\n✅ 本地立绘已生成：{destination}")

    if started_here and "--keep-server" not in sys.argv:
        stop_comfyui()
    elif started_here:
        print("（保留 ComfyUI 运行中；不需要时运行 --stop-server 关闭）")

    if "--stop-server" in sys.argv:
        stop_comfyui()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
