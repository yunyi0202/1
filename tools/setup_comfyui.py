# -*- coding: utf-8 -*-
"""解压 ComfyUI 便携版，并把 SDXL 模型放入 checkpoints 目录。

用法：python tools/setup_comfyui.py
"""

import os
import shutil
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMFY_DIR = os.path.join(BASE_DIR, "comfyui")
ARCHIVE = os.path.join(COMFY_DIR, "ComfyUI_windows_portable_nvidia.7z")
MODEL_FILE = os.path.join(COMFY_DIR, "sd_xl_base_1.0.safetensors")
CHECKPOINT_NAME = "sd_xl_base_1.0.safetensors"


def find_comfy_root():
    """在 comfyui 目录下找到含 main.py 的 ComfyUI 根目录。"""
    for root, _, files in os.walk(COMFY_DIR):
        if "main.py" in files and os.path.basename(root) == "ComfyUI":
            return root
    return None


def extract_archive():
    if not os.path.exists(ARCHIVE):
        raise FileNotFoundError(f"未找到压缩包：{ARCHIVE}")

    print(f"正在解压 {os.path.basename(ARCHIVE)} ...")
    seven_zip = os.path.join(BASE_DIR, "tools", "7zr.exe")
    if os.path.exists(seven_zip):
        subprocess.run(
            [seven_zip, "x", "-y", f"-o{COMFY_DIR}", ARCHIVE],
            check=True,
        )
        return

    try:
        import py7zr
    except ImportError:
        print("未找到 7zr.exe，尝试使用系统 tar（libarchive）解压...")
        subprocess.run(["tar", "-xf", ARCHIVE, "-C", COMFY_DIR], check=True)
    else:
        try:
            with py7zr.SevenZipFile(ARCHIVE, "r") as archive:
                archive.extractall(COMFY_DIR)
        except Exception as exc:
            raise RuntimeError(
                "py7zr 无法解压该 7z（可能是 BCJ2 压缩）。请把 7zr.exe 放到 tools/ 后重试。"
            ) from exc


def install_model(root):
    checkpoint_dir = os.path.join(root, "models", "checkpoints")
    os.makedirs(checkpoint_dir, exist_ok=True)
    destination = os.path.join(checkpoint_dir, CHECKPOINT_NAME)

    if not os.path.exists(MODEL_FILE):
        if os.path.exists(destination):
            print(f"模型已就位：{destination}")
            return destination
        raise FileNotFoundError(f"未找到 SDXL 模型：{MODEL_FILE}")

    if os.path.exists(destination) and os.path.getsize(destination) == os.path.getsize(MODEL_FILE):
        print(f"模型已就位：{destination}")
        return destination

    print("正在把 SDXL 模型移动到 ComfyUI/models/checkpoints ...")
    shutil.move(MODEL_FILE, destination)
    return destination


def main():
    os.makedirs(COMFY_DIR, exist_ok=True)
    root = find_comfy_root()
    if not root:
        extract_archive()
        root = find_comfy_root()
    if not root:
        raise RuntimeError("解压完成但未找到 ComfyUI 目录（应包含 main.py）")

    destination = install_model(root)
    print("\n✅ ComfyUI 部署完成")
    print(f"   ComfyUI 目录：{root}")
    print(f"   SDXL 模型：{destination}")
    portable_root = os.path.dirname(root)
    print(f"   下一步：双击 {os.path.join(portable_root, 'run_nvidia_gpu.bat')} 启动，或运行 run_portrait.bat 自动生成。")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
