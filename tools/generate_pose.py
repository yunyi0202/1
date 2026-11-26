# -*- coding: utf-8 -*-
"""按当前角色的基础立绘，生成「同一个角色、换一个姿势」的 Q 版全身图。

和 generate_portrait.py 的区别：
- generate_portrait 出的是**新角色立绘**（可以自由发挥）
- 本脚本出的是**已有角色的动作姿势图**（必须长得一模一样，只是身体姿势不同）

一致性靠 IP-Adapter 把 sprite.png 当参考图，提示词里再强调"same character"。
输出是纯白背景的方图，接着用 tools/prepare_pose.py 抠图并对齐脚底。

用法：
    # 生成鞠躬姿势，一次 4 张，自动挑
    python tools/generate_pose.py bow --batch 4

    # 自定义姿势（任意名字，英文描述姿势细节）
    python tools/generate_pose.py sit --desc "sitting on the ground, legs folded"

    # 指定角色 / 指定种子重跑某一张
    python tools/generate_pose.py wave --character 凨逸 --seed 123456

生成结果在 assets/characters/<id>/poses/_sources/，文件名带姿势名与种子，
方便重跑和比对。挑中之后运行：
    python tools/prepare_pose.py <挑中的图> bow --scale 0.86
"""

import json
import os
import random
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request
import uuid

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.character_store import active_id, char_dir, sprite_path  # noqa: E402
from tools.generate_portrait import (  # noqa: E402
    COMFY_HOST,
    NEGATIVE_PROMPT,
    build_workflow,
    ipadapter_ready,
    server_alive,
    start_comfyui,
    stop_comfyui,
    wait_for_result,
)
from tools.setup_comfyui import find_comfy_root  # noqa: E402

# 姿势词表：名字 -> 追加到正向提示词里的英文描述。
# 加新姿势只要在这里加一行，剩下的（生成→处理→桌宠自动加载）都是自动的。
POSE_PROMPTS = {
    "bow": (
        "deep respectful bow, upper body bent forward at the waist, torso folded down, "
        "head lowered looking at the ground, both arms hanging down in front of the body, "
        "tail lifted up behind, seen from the front, whole body clearly lower than standing"
    ),
    "wave": (
        "waving hello, one arm raised up beside the head with open palm, cheerful smile, "
        "other arm relaxed at the side, standing upright, front view"
    ),
    "sit": (
        "sitting on the ground with legs folded, hands resting on the lap, relaxed pose, front view"
    ),
    "stretch": (
        "stretching both arms up high above the head, body leaning back, eyes closed, "
        "yawning, standing on tiptoe, front view"
    ),
    "sleep": (
        "lying curled up asleep on the ground, eyes closed peacefully, tail wrapped "
        "around the body, side view"
    ),
}

# 基础提示词里这些词是"站着"的，做别的姿势时必须删掉，否则和姿势描述打架
STANDING_WORDS = (
    "full body standing pose",
    "standing pose",
    "standing upright",
    "character reference sheet",
)

STYLE = (
    "cute chibi kemono furry mascot, thick clean outlines, soft cel shading, "
    "vibrant flat colors, plain white background, no background scenery, "
    "full body, centered composition, no shadow on the ground"
)

SIZE = 1024          # 正方形，方便后续按内容裁切
STEPS = 30
CFG = 7.5
IPADAPTER_WEIGHT = 0.72   # 太高会锁死站立姿势，太低会换脸；0.65~0.9 之间试
IPADAPTER_END = 0.55      # 后半段完全放手，让模型敢改姿势


def http_get_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def http_post_json(url, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def download_image(image_info, destination):
    params = (
        f"filename={urllib.parse.quote(image_info['filename'])}"
        f"&subfolder={urllib.parse.quote(image_info.get('subfolder', ''))}"
        f"&type={urllib.parse.quote(image_info.get('type', 'output'))}"
    )
    with urllib.request.urlopen(f"{COMFY_HOST}/view?{params}", timeout=120) as response:
        data = response.read()
    with open(destination, "wb") as handle:
        handle.write(data)


def prepare_reference(image_path, input_name):
    """把角色立绘放进 ComfyUI 的 input 目录，供 LoadImage 读取"""
    root = find_comfy_root()
    if not root:
        raise RuntimeError("未找到 ComfyUI，请先运行 python tools/setup_comfyui.py")
    input_dir = os.path.join(root, "input")
    os.makedirs(input_dir, exist_ok=True)
    destination = os.path.join(input_dir, input_name)
    shutil.copy2(image_path, destination)
    return input_name


def pose_workflow(positive, negative, seed, ref_name, weight=None, end_at=None):
    """在基础工作流上挂 IP-Adapter，用参考图锁住角色外形"""
    workflow = build_workflow(positive, negative, seed, use_ipadapter=False)

    # 出图尺寸改成方图（动作姿势要留出弯下去的横向空间）
    workflow["4"]["inputs"]["width"] = SIZE
    workflow["4"]["inputs"]["height"] = SIZE
    workflow["5"]["inputs"]["steps"] = STEPS
    workflow["5"]["inputs"]["cfg"] = CFG
    workflow["7"]["inputs"]["filename_prefix"] = "OC_Pose"

    workflow["10"] = {"class_type": "LoadImage", "inputs": {"image": ref_name}}
    workflow["11"] = {
        "class_type": "IPAdapterUnifiedLoader",
        "inputs": {"model": ["1", 0], "preset": "PLUS (high strength)"},
    }
    workflow["12"] = {
        "class_type": "IPAdapterAdvanced",
        "inputs": {
            "model": ["11", 0],
            "ipadapter": ["11", 1],
            "image": ["10", 0],
            "weight": weight if weight is not None else IPADAPTER_WEIGHT,
            "weight_type": "linear",
            "combine_embeds": "concat",
            "start_at": 0.0,
            "end_at": end_at if end_at is not None else IPADAPTER_END,
            "embeds_scaling": "K+mean(V) w/ C penalty",
        },
    }
    workflow["5"]["inputs"]["model"] = ["12", 0]
    return workflow


def character_prompt(char_id):
    """读角色英文提示词，并把「站立」相关描述删掉——不然和姿势描述互相打架"""
    candidates = [
        os.path.join(char_dir(char_id), "prompt_en.txt"),
        os.path.join(BASE_DIR, "assets", "oc_portraits", "portrait_prompt_en.txt"),
    ]
    for path in candidates:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read().strip()
            if not text:
                continue
            lowered = text.lower()
            for word in STANDING_WORDS:
                if word in lowered:
                    text = re.sub(re.escape(word), "", text, flags=re.IGNORECASE)
                    lowered = text.lower()
            text = re.sub(r",\s*,", ",", text)
            return text.strip(" ,")
    return ""


def arg_value(name, default=None):
    if name in sys.argv:
        index = sys.argv.index(name)
        if index + 1 < len(sys.argv):
            return sys.argv[index + 1]
    return default


def main():
    global CFG
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    pose = args[0]

    desc = arg_value("--desc") or POSE_PROMPTS.get(pose)
    if not desc:
        print(f"[ERROR] 未知姿势「{pose}」，用 --desc 给一句英文描述，或者把它加进 POSE_PROMPTS。")
        print("        已有：" + "、".join(POSE_PROMPTS))
        return 1

    batch = int(arg_value("--batch", "3"))
    char_id = arg_value("--character") or active_id() or "凨逸"
    fixed_seed = arg_value("--seed")

    ref = sprite_path(char_id)
    if not ref or not os.path.exists(ref):
        print(f"[ERROR] 找不到角色「{char_id}」的基础立绘")
        return 1

    out_dir = os.path.join(char_dir(char_id), "poses", "_sources")
    os.makedirs(out_dir, exist_ok=True)

    if not ipadapter_ready():
        print("[ERROR] IP-Adapter 未装好，姿势图会换脸。先运行 python tools/setup_ipadapter.py")
        return 1

    started_here = False
    if not server_alive():
        start_comfyui()
        started_here = True

    ref_name = prepare_reference(ref, f"{pose}_ref_{char_id}.png")
    # 三段：姿势说清楚 → 角色长什么样（沿用立绘那套描述，花纹才不丢）→ 统一画风
    chars = character_prompt(char_id)
    positive = ", ".join(part for part in (desc, chars, STYLE) if part)
    weight = arg_value("--weight")
    weight = float(weight) if weight else None
    end_at = arg_value("--end-at")
    end_at = float(end_at) if end_at else None
    if "--cfg" in sys.argv:
        CFG = float(arg_value("--cfg"))

    negative = (
        NEGATIVE_PROMPT
        + ", standing straight, upright posture, standing pose, human, "
          "cropped head, out of frame, two heads, extra limbs"
    )
    print(f"姿势：{pose}\n角色：{char_id}\n参考：{os.path.basename(ref)}\n"
          f"批量：{batch} 张 {SIZE}x{SIZE}  参考强度 {weight or IPADAPTER_WEIGHT}")
    print(f"提示词：{positive[:160]}…")

    saved = []
    for index in range(batch):
        seed = int(fixed_seed) if fixed_seed else random.randint(1, 2 ** 31 - 1)
        payload = {
            "prompt": pose_workflow(positive, negative, seed, ref_name, weight, end_at),
            "client_id": str(uuid.uuid4()),
        }
        result = http_post_json(f"{COMFY_HOST}/prompt", payload, timeout=30)
        prompt_id = result.get("prompt_id")
        if not prompt_id:
            print(f"[ERROR] 第 {index + 1} 张提交失败：{result}")
            continue

        try:
            image_info = wait_for_result(prompt_id, timeout=900)
        except TimeoutError as exc:
            print(f"[WARN] 第 {index + 1} 张超时：{exc}")
            continue

        filename = f"{pose}_seed{seed}.png"
        destination = os.path.join(out_dir, filename)
        download_image(image_info, destination)
        saved.append(destination)
        print(f"  [{index + 1}/{batch}] ✅ {filename}")

    if started_here and "--keep-server" not in sys.argv:
        stop_comfyui()

    if not saved:
        print("[ERROR] 一张都没生成")
        return 1

    print("\n生成完成，挑一张最像的，然后运行：")
    for path in saved:
        print(f"  python tools/prepare_pose.py \"{path}\" {pose} --scale 0.86 --character {char_id}")
    print("\n（--scale 是总体大小微调：弯腰图内容变矮，prepare_pose 会按高度放大，")
    print("  所以弯腰类姿势实际要传小于 1 的值把它缩回去）")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[ERROR] {exc}")
        sys.exit(1)
