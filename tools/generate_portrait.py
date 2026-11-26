# -*- coding: utf-8 -*-
"""用本地 ComfyUI + SDXL 按当前 OC 人设生成立绘。

画风与物种来自人设（art_style / species_kind），参考图可选：
- 有参考图且开着 use_reference：叠加 IP-Adapter，约束配色与花纹
- 没有参考图：纯文字提示词生成

用法：
1. 先运行 python tools/setup_comfyui.py 完成部署
2. python tools/generate_portrait.py
   --refs a.png,b.png     临时指定参考图（覆盖配置）
   --no-reference         本次不用参考图
   --no-ipadapter         连 IP-Adapter 都不加载
   --keep-server / --stop-server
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

from core import character_store  # noqa: E402
from core.oc_profile import (  # noqa: E402
    build_negative_prompt,
    build_portrait_prompt,
    load_config,
    resolve_art_style,
    slug,
)
from tools.setup_comfyui import find_comfy_root  # noqa: E402

COMFY_HOST = "http://127.0.0.1:8188"
PORTRAIT_DIR = os.path.join(BASE_DIR, "assets", "oc_portraits")
PROMPT_FILE = os.path.join(PORTRAIT_DIR, "portrait_prompt.txt")
CHECKPOINT = "sd_xl_base_1.0.safetensors"
IPADAPTER_FILE = "ip-adapter-plus_sdxl_vit-h.safetensors"
CLIP_VISION_FILE = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"

MAX_REFERENCES = 3

# 由 configure() 按当前 OC 填充：本地绝对路径 / ComfyUI input 里的文件名
REFERENCE_IMAGES = []
REF_INPUT_NAMES = []


def find_references(oc):
    """收集参考图：命令行 --refs > 配置 references > 旧的 reference/命名约定"""
    if "--no-reference" in sys.argv:
        return []
    if "--refs" in sys.argv:
        index = sys.argv.index("--refs")
        if index + 1 < len(sys.argv):
            raw = sys.argv[index + 1].split(",")
            return [p.strip() for p in raw if p.strip() and os.path.exists(p.strip())][:MAX_REFERENCES]

    if oc.get("use_reference") is False:
        return []

    char_id = oc.get("_char_id") or slug(oc)
    found = character_store.reference_paths(char_id, oc)
    if found:
        return found[:MAX_REFERENCES]

    # 兼容旧约定：assets/oc_portraits/{名字}_chibi_ref.png
    name = slug(oc)
    for candidate in (f"{name}_chibi_ref.png", f"{name}_ref.png"):
        path = os.path.join(PORTRAIT_DIR, candidate)
        if os.path.exists(path):
            return [path]
    return []


def configure(oc):
    """按当前 OC 决定参考图与它们在 ComfyUI input 里的文件名"""
    global REFERENCE_IMAGES
    REFERENCE_IMAGES = find_references(oc)
    return REFERENCE_IMAGES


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
            timeout=15, encoding="utf-8", errors="replace",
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
                       capture_output=True, text=True, errors="replace")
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
    """提示词：角色自己的英文覆盖 > 由人设现拼 > 旧的全局缓存。

    旧版本这里优先读 assets/oc_portraits/portrait_prompt_en.txt，那是当初手写给
    某一个角色用的，结果所有角色都被画成那个角色。现在只认角色目录里的同名文件。
    """
    oc = load_config() or {}
    char_id = oc.get("_char_id") or slug(oc)
    override = os.path.join(character_store.char_dir(char_id), "portrait_prompt_en.txt")
    if os.path.exists(override):
        with open(override, "r", encoding="utf-8") as handle:
            base = handle.read().strip()
    else:
        base = build_portrait_prompt(oc)

    tail = {
        "chibi": "cute chibi mascot",
        "anime": "anime illustration",
        "semi_real": "detailed illustration",
    }.get(resolve_art_style(oc), "character illustration")
    return (
        f"{base}, best quality, highly detailed, vibrant colors, sharp focus, "
        f"consistent character design, {tail}"
    )


def ipadapter_ready():
    root = find_comfy_root()
    if not root:
        return False
    ipadapter_path = os.path.join(root, "models", "ipadapter", IPADAPTER_FILE)
    clip_path = os.path.join(root, "models", "clip_vision", CLIP_VISION_FILE)
    node_path = os.path.join(root, "custom_nodes", "ComfyUI_IPAdapter_plus")
    return os.path.exists(ipadapter_path) and os.path.exists(clip_path) and os.path.isdir(node_path)


def prepare_references():
    """把参考图复制进 ComfyUI 的 input 目录，返回文件名列表。"""
    root = find_comfy_root()
    if not root:
        raise RuntimeError("未找到 ComfyUI")
    input_dir = os.path.join(root, "input")
    os.makedirs(input_dir, exist_ok=True)
    names = []
    for index, source in enumerate(REFERENCE_IMAGES, start=1):
        ext = os.path.splitext(source)[1].lower() or ".png"
        name = f"ref_{index}{ext}"
        shutil.copy2(source, os.path.join(input_dir, name))
        names.append(name)
    return names


def build_workflow(positive, negative, seed, ref_names=None, ipadapter_ready_=False, oc=None):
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

    names = list(ref_names or [])
    if names and ipadapter_ready_:
        workflow["11"] = {
            "class_type": "IPAdapterUnifiedLoader",
            "inputs": {
                "model": ["1", 0],
                "preset": "PLUS (high strength)",
            },
        }
        model_ref = ["11", 0]
        # 权重不宜给满：1.0 时参考图会压过文字（换个角色也会被画成参考图里的角色）。
        # 0.65 左右既能锁配色，又留给提示词发挥空间。
        strength = float(oc.get("reference_strength") or 0.65)
        weight = round(min(1.0, strength / max(1, len(names)) ** 0.5), 3)
        for index, name in enumerate(names):
            load_id = f"2{index}0"
            adapter_id = f"2{index}1"
            workflow[load_id] = {
                "class_type": "LoadImage",
                "inputs": {"image": name},
            }
            workflow[adapter_id] = {
                "class_type": "IPAdapterAdvanced",
                "inputs": {
                    "model": model_ref,
                    "ipadapter": ["11", 1],
                    "image": [load_id, 0],
                    "weight": weight,
                    "weight_type": "linear",
                    "combine_embeds": "concat",
                    "start_at": 0.0,
                    "end_at": 1.0,
                    "embeds_scaling": "K+mean(V) w/ C penalty",
                },
            }
            model_ref = [adapter_id, 0]
        workflow["5"]["inputs"]["model"] = model_ref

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
    references = configure(oc)
    style = resolve_art_style(oc)
    negative = build_negative_prompt(oc)
    started_here = False
    if not server_alive():
        start_comfyui()
        started_here = True

    use_ipadapter = (
        "--no-ipadapter" not in sys.argv and ipadapter_ready() and bool(references)
    )
    positive = read_positive_prompt()
    ref_names = []
    if use_ipadapter:
        ref_names = prepare_references()
        positive += (
            ", exact same character design as the reference image, "
            "same colors, same markings, same outfit, consistent proportions"
        )
        print(f"已启用 IP-Adapter：{len(references)} 张参考图（"
              + "、".join(os.path.basename(p) for p in references)
              + "）将约束配色与花纹。")
    elif not references:
        print("本次不使用参考图，纯文字提示词生成。")
        print("  想用参考图：在创作台点「添加参考图」，或写进 oc_config.json 的 references 字段。")
    else:
        print("检测到参考图，但 IP-Adapter 未就绪（缺模型或缺节点），退回纯文字生成。")

    print(f"画风：{style}｜物种：{oc.get('species_kind') or 'auto'}")

    seed = random.randint(1, 2 ** 31 - 1)
    payload = {
        "prompt": build_workflow(positive, negative, seed, ref_names, use_ipadapter, oc),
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
    destination = os.path.join(PORTRAIT_DIR, f"local_{style}_portrait_{timestamp}.png")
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
