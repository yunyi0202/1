# -*- coding: utf-8 -*-
"""把 OC 人设注入 Open-LLM-VTuber 核心配置

用法：python tools/sync_vtuber.py
作用：
1. 自动定位 core_vtuber 下的 conf*.yaml
2. 备份原配置
3. 写入 character_name / human_name / persona_prompt
4. 把 LLM 后端切到本地 ollama，并对齐 assets/llm_config.json 里的模型名
"""

import json
import os
import re
import shutil

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_DIR = os.path.join(BASE_DIR, "core_vtuber")
ASSETS = os.path.join(BASE_DIR, "assets")


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def find_confs():
    found = []
    for root, _, files in os.walk(CORE_DIR):
        for name in files:
            if name.lower().endswith((".yaml", ".yml")) and "conf" in name.lower():
                if "template" in root.lower() or "default" in name.lower():
                    continue
                found.append(os.path.join(root, name))
    return found


def replace_scalar(text, key, value):
    """把 key: 行替换为新的标量值（保留缩进）"""
    pattern = re.compile(rf"(^\s*{key}:\s*)(.*)$", re.MULTILINE)
    # 只替换第一次出现的未注释行
    return pattern.sub(lambda m: f"{m.group(1)}{value}", text, count=1)


def replace_block(text, key, new_value):
    """替换 key: | 形式的块内容"""
    pattern = re.compile(rf"(^\s*{key}:\s*[|>]?\s*\n)((?:.+\n)+?)", re.MULTILINE)
    match = pattern.search(text)
    if not match:
        return None
    indent = re.match(r"^\s*", match.group(0)).group(0)
    block = "".join(indent + line if line.strip() else "\n" for line in new_value.splitlines(True))
    return text[:match.start(2)] + block + text[match.end(2):]


def sync(conf_path, oc, prompt, llm_cfg):
    with open(conf_path, "r", encoding="utf-8") as f:
        text = f.read()

    backup = conf_path + ".bak"
    if not os.path.exists(backup):
        shutil.copy2(conf_path, backup)

    text = replace_scalar(text, "character_name", f"'{oc['name']}'")
    text = replace_scalar(text, "human_name", f"'{oc.get('user_call', '你')}'")
    text = replace_scalar(text, "llm_provider", "'ollama_llm'")
    text = replace_scalar(text, "model", f"'{llm_cfg.get('model', 'qwen2.5:7b')}'")
    text = replace_scalar(text, "base_url", f"'{llm_cfg.get('base_url', 'http://localhost:11434').rstrip('/')}/v1'")

    new_text = replace_block(text, "persona_prompt", prompt)
    if new_text:
        text = new_text
    else:
        text = text.rstrip() + f"\npersona_prompt: |\n" + "".join(
            "  " + line + "\n" for line in prompt.splitlines()
        )

    with open(conf_path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


def main():
    if not os.path.isdir(CORE_DIR):
        print("未找到 core_vtuber 目录")
        return
    confs = find_confs()
    if not confs:
        print("未在 core_vtuber 中找到可用的 conf yaml，可能预编译包尚未解压")
        return

    oc = load_json(os.path.join(ASSETS, "oc_config.json"))
    with open(os.path.join(ASSETS, "character_prompt.txt"), encoding="utf-8") as f:
        prompt = f.read().strip()
    llm_cfg = load_json(os.path.join(ASSETS, "llm_config.json"))

    for path in confs:
        sync(path, oc, prompt, llm_cfg)
        print(f"✅ 已同步人设 → {path}（原文件备份为 .bak）")
    print(f"\n角色名：{oc['name']} / 模型：{llm_cfg.get('model')}")
    print("现在启动 core_vtuber 里的启动脚本，窗口里的桌宠就是这个 OC 人设。")


if __name__ == "__main__":
    main()
