# -*- coding: utf-8 -*-
"""长对话摘要：把越聊越长的历史压成一段几十字的「我们聊到哪了」。

为什么不用长期记忆代替它：
  long_term 存的是**事实点**（他养了猫、他十二点睡），是去情境化的；
  这里存的是**脉络**（最近在为作业忙、聊到换工作的事、他这两天情绪低）。
  前者回答"他是谁"，后者回答"我们刚才在说什么"，两者互补。

存储按角色分开：memory/chat_summary_<角色>.json
结构：{"summary": "...", "covered": 12, "updated": "2026-11-26 21:00"}
covered 表示已摘要到第几条真实对话，避免重复摘要。
"""

import json
import os
import re
from datetime import datetime

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_summary.json")

CHUNK = 8             # 每次合并几轮
MAX_CHARS = 120       # 摘要长度上限

PROMPT = """下面是你和用户之前聊过内容的摘要，以及最近新增的几轮对话。
把两者合并成一段新的摘要，不超过 {limit} 字。

要求：
- **已有摘要里的信息不要丢**：用户的基本情况、在忙什么、你们的关系状态和重要话题，
  可以压缩措辞但要保留；空间不够时优先砍掉具体对话细节
- 新增对话里如果出现新话题、新近况，补进去
- 用第三人称写（「用户…」），一段话，不要分点、不要评论、不要建议
- 对话里的角色叫「{name}」，摘要里就用这个名字，不要写模型名
- 只输出摘要正文，不要标题、不要引号

【已有摘要】
{previous}

【新增对话】
{turns}
"""


def set_store_path(path):
    global STORE
    STORE = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        _write({"summary": "", "covered": 0, "updated": ""})


def _read():
    if not os.path.exists(STORE):
        return {"summary": "", "covered": 0, "updated": ""}
    try:
        with open(STORE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return {"summary": "", "covered": 0, "updated": ""}
    data.setdefault("summary", "")
    data.setdefault("covered", 0)
    data.setdefault("updated", "")
    return data


def _write(data):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def get():
    """给提示词用的摘要块；没有摘要时返回空串"""
    text = (_read().get("summary") or "").strip()
    if not text:
        return ""
    return f"【你们之前聊到哪了】（延续这些话题和情绪，不要生硬复述）\n{text}"


def build_merge_prompt(previous, turns, name="角色"):
    lines = "\n".join(
        f"用户：{item.get('user', '')}\n{name}：{item.get('oc', '')}" for item in turns
    )
    return PROMPT.format(
        limit=MAX_CHARS,
        name=name or "角色",
        previous=(previous or "").strip() or "（还没有摘要）",
        turns=lines,
    )


def clean(text):
    """模型有时会带「摘要：」前缀或引号，去掉"""
    text = (text or "").strip()
    text = re.sub(r"^#+\s*", "", text)
    text = re.sub(r"^(摘要|总结)[：:]\s*", "", text)
    text = text.strip("「」\"“”")
    text = re.sub(r"\s+", "", text)
    return text[:MAX_CHARS]


def commit(summary, covered):
    _write({
        "summary": summary,
        "covered": covered,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })


def due(real_turn_count):
    """真实对话比已摘要的多出 CHUNK 条才值得再跑一次"""
    return real_turn_count - int(_read().get("covered", 0)) >= CHUNK


def covered():
    return int(_read().get("covered", 0))


def reset():
    _write({"summary": "", "covered": 0, "updated": ""})


def stats():
    data = _read()
    return data.get("summary", ""), data.get("covered", 0), data.get("updated", "")
