# -*- coding: utf-8 -*-
"""安装 ComfyUI IP-Adapter 节点和 SDXL Plus 模型。

用法：python tools/setup_ipadapter.py
"""

import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from tools.setup_comfyui import find_comfy_root  # noqa: E402

NODE_REPO = "https://github.com/cubiq/ComfyUI_IPAdapter_plus.git"
MODELS = [
    (
        "https://hf-mirror.com/h94/IP-Adapter/resolve/main/models/image_encoder/model.safetensors",
        "models/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors",
        2528373448,
        "6ca9667da1ca9e0b0f75e46bb030f7e011f44f86cbfb8d5a36590fcd7507b030",
    ),
    (
        "https://hf-mirror.com/h94/IP-Adapter/resolve/main/sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors",
        "models/ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors",
        847517512,
        "3f5062b8400c94b7159665b21ba5c62acdcd7682262743d7f2aefedef00e6581",
    ),
]


def main():
    root = find_comfy_root()
    if not root:
        raise RuntimeError("未找到 ComfyUI，请先运行 python tools/setup_comfyui.py")

    node_dir = os.path.join(root, "custom_nodes", "ComfyUI_IPAdapter_plus")
    if not os.path.isdir(node_dir):
        print("正在克隆 ComfyUI_IPAdapter_plus ...")
        subprocess.run(["git", "clone", "--depth", "1", NODE_REPO, node_dir], check=True)
    else:
        print(f"IP-Adapter 节点已存在：{node_dir}")

    downloader = os.path.join(BASE_DIR, "tools", "fast_download.py")
    for url, relative, size, sha256 in MODELS:
        destination = os.path.join(root, relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        print(f"下载 {os.path.basename(destination)} ...")
        subprocess.run(
            [sys.executable, downloader, url, destination, "24", str(size), sha256],
            check=True,
        )

    print("\n✅ IP-Adapter 部署完成")
    print(f"   节点：{node_dir}")
    print("   重启 ComfyUI 后生效；generate_portrait.py 会自动启用。")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
