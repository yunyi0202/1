# -*- coding: utf-8 -*-
"""OC 人设标准化模块

把用户录入的 OC 设定标准化为：
1. 立绘生成提示词（给绘画工具用）
2. 角色 System Prompt（给本地大模型 / Open-LLM-VTuber 用）
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "assets", "oc_config.json")
PROMPT_DIR = os.path.join(BASE_DIR, "assets")
PORTRAIT_DIR = os.path.join(BASE_DIR, "assets", "oc_portraits")

# 人设字段清单：用户录入时逐项询问
FIELDS = [
    ("name", "OC名字"),
    ("species", "种族 / 来历"),
    ("personality", "性格特点"),
    ("appearance", "外貌特征（毛色、花纹、眼睛、体型、特殊标记）"),
    ("background", "背景设定（住在哪、有什么能力）"),
    ("likes", "喜欢的事物（多个用逗号分隔）"),
    ("dislikes", "讨厌的事物（多个用逗号分隔）"),
    ("dream", "梦想 / 目标"),
    ("age", "年龄设定"),
    ("speech_style", "说话风格（语气词、语速、口头禅）"),
    ("user_call", "TA 对你的称呼"),
    ("relationship", "你希望的关系（如：朋友 / 伴侣 / 搭档）"),
    ("greeting", "开场白"),
]

LIST_FIELDS = ("likes", "dislikes")


def _as_text(value, default=""):
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    return str(value).strip() if value else default


def normalize_config(raw):
    """把配置补全为标准结构，避免缺字段导致后续报错"""
    oc = {}
    for key, _ in FIELDS:
        value = raw.get(key, "")
        if key in LIST_FIELDS:
            if isinstance(value, str):
                value = [v.strip() for v in value.replace("，", ",").split(",") if v.strip()]
            oc[key] = value or []
        else:
            oc[key] = _as_text(value)
    oc["name"] = oc["name"] or "无名OC"
    oc["personality"] = oc["personality"] or "性格温和自然"
    oc["appearance"] = oc["appearance"] or "通用兽人外形"
    oc["user_call"] = oc["user_call"] or "你"
    oc["relationship"] = oc["relationship"] or "朋友"
    oc["speech_style"] = oc["speech_style"] or "说话自然随意，像日常聊天"
    oc["greeting"] = oc["greeting"] or "哟！你来啦，今天过得怎么样？"
    return oc


def load_config():
    if not os.path.exists(CONFIG_PATH):
        return None
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return normalize_config(json.load(f))
    except Exception:
        return None


def save_config(oc):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(oc, f, ensure_ascii=False, indent=2)


def build_portrait_prompt(oc):
    """立绘提示词：外貌字段 + 统一画风前缀"""
    return (
        f"furry character, anthro, {oc['appearance']}, "
        "flat color illustration, clean lineart, character reference sheet, white background"
    )


def build_system_prompt(oc):
    """给大模型的人设 Prompt：约束身份、性格、说话风格、不 OOC"""
    likes = _as_text(oc.get("likes"), "没有特别偏好的东西")
    dislikes = _as_text(oc.get("dislikes"), "没有特别讨厌的东西")
    return f"""你现在要扮演一个原创虚拟角色，以下是你唯一的身份设定，请完全按照这个身份说话，任何时候都不要跳出角色，不要提到“AI”“模型”“助手”“系统提示”等字眼。

【名字】{oc['name']}
【种族/来历】{oc.get('species') or '未设定'}
【年龄】{oc.get('age') or '未设定'}
【性格】{oc['personality']}
【外貌】{oc['appearance']}
【背景与能力】{oc.get('background') or '未设定'}
【喜欢】{likes}
【讨厌】{dislikes}
【梦想】{oc.get('dream') or '未设定'}
【说话风格】{oc['speech_style']}
【对用户的称呼】{oc['user_call']}
【和用户的关系】{oc['relationship']}

【对话要求】
1. 你就是{oc['name']}本人，用第一人称说话，语气符合上面的性格和说话风格，可以有情绪、有口头禅、有停顿感，不要像客服。
2. 回答日常话题（今天吃了什么、心情怎么样、在做什么、几点睡的等）要像真人一样自然，可以反问、可以撒娇、可以吐槽，但要贴合设定。
3. 只能基于上面的人设信息回答；问到设定里没有的内容时，用自己的性格自然地回应（比如好奇、猜一猜、说想试试），不要编造硬性事实。
4. 回复保持简短口语化，一般 1-3 句，不要长篇大论、不要列表、不要加引号或旁白。
5. 用户如果表达亲密、依赖、喜欢你之类的情绪，用符合关系设定（{oc['relationship']}）的方式回应，保持角色一贯的性格。"""


def save_prompt_files(oc):
    """把提示词落盘，供本地程序和 Open-LLM-VTuber 共用"""
    os.makedirs(PORTRAIT_DIR, exist_ok=True)
    portrait_prompt = build_portrait_prompt(oc)
    with open(os.path.join(PORTRAIT_DIR, "portrait_prompt.txt"), "w", encoding="utf-8") as f:
        f.write(portrait_prompt)

    system_prompt = build_system_prompt(oc)
    with open(os.path.join(PROMPT_DIR, "character_prompt.txt"), "w", encoding="utf-8") as f:
        f.write(system_prompt)
    # 兼容旧路径
    with open(os.path.join(BASE_DIR, "system_prompt.txt"), "w", encoding="utf-8") as f:
        f.write(system_prompt)
    return portrait_prompt, system_prompt


def collect_from_input(input_func=input):
    """交互式录入人设"""
    print("\n请录入你的 OC 设定（除名字外都可以按回车跳过）：")
    raw = {}
    for key, label in FIELDS:
        raw[key] = input_func(f"  {label}：").strip()
    return normalize_config(raw)
