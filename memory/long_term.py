# -*- coding: utf-8 -*-
"""长期记忆：把「用户说过的事」沉淀成事实条目，下次对话自动带上。

和 chat_memory 的区别：
  · chat_memory 存原始对话，只给最近 8 轮做上下文，聊完就滑出窗口；
  · 这里存**提炼过的长期事实**（喜好、习惯、重要的人和事），跨天、跨会话都在。

两条写入路径：
  1. 自动：每聊几轮，让本地模型从最近对话里抽一次事实（consolidate）；
  2. 手动：右键菜单「记住这件事…」直接写一条。

读取走「关键词重叠 + 时间衰减」的轻量检索，不引入向量库——几百条事实的量级
用不着 embedding，也省掉一个依赖。

文件按角色分开存：memory/long_term_<角色>.json
"""

import json
import os
import re
import time
from datetime import datetime

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "long_term.json")

MAX_FACTS = 400          # 上限，超了按"最久没被用到"淘汰
DEDUP_SIM = 0.72         # 字符二元组重合度超过这个就算重复
KEEP_KINDS = ("preference", "habit", "relation", "event", "fact")


def set_store_path(path):
    """按角色切换记忆文件"""
    global STORE
    STORE = path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        _write({"facts": [], "turns_since_extract": 0})


# ------------------------------------------------------------------ 读写

def _read():
    if not os.path.exists(STORE):
        return {"facts": [], "turns_since_extract": 0}
    try:
        with open(STORE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return {"facts": [], "turns_since_extract": 0}
    if isinstance(data, list):          # 兼容早期只有数组的格式
        return {"facts": data, "turns_since_extract": 0}
    data.setdefault("facts", [])
    data.setdefault("turns_since_extract", 0)
    return data


def _write(data):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


# ------------------------------------------------------------------ 文本相似

def _bigrams(text):
    clean = re.sub(r"[\s，。！？、,.!?~…—\"'（）()【】\[\]]+", "", text or "")
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


_STOP = set("的了是我你他她它在有和就也都吗呢啊吧这那个一不很太真可什怎样么些")


def _char_overlap(a, b):
    """单字重合度（去掉虚词）。

    只用二元组会漏掉「喝可乐」对「想喝什么」这种短查询——中文一个词的边界
    常常跨在二元组上。单字重合兜底，权重压低一点，避免过度匹配。
    """
    ca = {c for c in (a or "") if c not in _STOP and c.strip()}
    cb = {c for c in (b or "") if c not in _STOP and c.strip()}
    if not ca or not cb:
        return 0.0
    return len(ca & cb) / min(len(ca), len(cb))


def _related(a, b):
    return max(_similarity(a, b), 0.45 * _char_overlap(a, b))


def _similarity(a, b):
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


# ------------------------------------------------------------------ 写入

def add_fact(text, kind="fact"):
    """写一条事实。太短的、和已有的重复的都会跳过。返回是否真的写入。"""
    text = (text or "").strip(" 。.，,")
    if len(text) < 4:
        return False
    data = _read()
    for item in data["facts"]:
        if _similarity(text, item.get("text", "")) >= DEDUP_SIM:
            item["hits"] = int(item.get("hits", 0)) + 1      # 被重复提到 = 更重要
            _write(data)
            return False
    if kind not in KEEP_KINDS:
        kind = "fact"
    data["facts"].append({
        "text": text,
        "kind": kind,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "hits": 0,
    })
    if len(data["facts"]) > MAX_FACTS:
        data["facts"].sort(key=lambda it: (it.get("hits", 0), it.get("time", "")))
        data["facts"] = data["facts"][-MAX_FACTS:]
    _write(data)
    return True


def add_facts(items):
    """批量写入 [(text, kind), ...]，返回实际新增条数"""
    added = 0
    for text, kind in items:
        if add_fact(text, kind):
            added += 1
    return added


def forget(text):
    data = _read()
    before = len(data["facts"])
    data["facts"] = [it for it in data["facts"]
                     if _similarity(text, it.get("text", "")) < DEDUP_SIM]
    _write(data)
    return before - len(data["facts"])


# ------------------------------------------------------------------ 读取

def recall(query, k=6):
    """找出和当前话题相关的几条事实，按相关度排序"""
    facts = _read()["facts"]
    if not facts:
        return []
    now = time.time()
    scored = []
    for item in facts:
        text = item.get("text", "")
        sim = _related(query, text) if query else 0.0
        # 时间衰减：越久没被提到越靠后（半衰期约 20 天）
        try:
            stamp = datetime.strptime(item.get("time", ""), "%Y-%m-%d %H:%M").timestamp()
        except Exception:
            stamp = now - 86400
        age_days = max(0.0, (now - stamp) / 86400.0)
        freshness = 0.5 ** (age_days / 20.0)
        score = sim + 0.12 * freshness + 0.03 * min(3, int(item.get("hits", 0)))
        if query and sim < 0.05:
            continue                      # 有明确话题时只要沾边的
        scored.append((score, text))
    scored.sort(key=lambda pair: -pair[0])
    return [text for _, text in scored[:k]]


def recent(limit=8):
    facts = _read()["facts"]
    facts.sort(key=lambda it: it.get("time", ""), reverse=True)
    return [it["text"] for it in facts[:limit]]


def all_facts():
    return [(it.get("text", ""), it.get("kind", "fact"), it.get("time", ""))
            for it in _read()["facts"]]


def count():
    return len(_read()["facts"])


def format_for_prompt(texts):
    """拼成给模型看的一段「你记得的事」"""
    texts = [t for t in (texts or []) if t]
    if not texts:
        return ""
    lines = "\n".join(f"- {t}" for t in texts)
    return (f"【你记得关于对方的事】（之前聊天里你自己了解到的，可以自然带出，"
            f"但不要生硬复述、不要逐条列举）\n{lines}")


# ------------------------------------------------------------------ 自动提炼

PROMPT = """从下面这段对话里，提取关于「用户」的**长期有效**信息。

只提取这些类型：preference 喜好 / habit 作息 / relation 重要的人和关系 /
event 持续一段时间的计划 / fact 关于用户的稳定事实（名字、职业、城市、宠物等）。

不要提取：
- 一次性的状态和感受（冷、饿、困、累、今天心情不好）
- 角色自己说的话、角色的设定和状态（不要写「角色…」开头的条目）
- 寒暄、玩笑、试探性的话、你不确定是不是真的的内容
- 任何猜测

每条一句话、不超过 25 字、主语必须是「用户」。
只输出 JSON 数组，不要解释、不要代码块。没有可提取的就输出 []。
格式：[{"text": "...", "kind": "preference"}]

示例：
对话：
用户：我养了只猫叫团子
角色：好可爱
用户：我一般十二点才睡
角色：别熬夜呀
用户：今天好冷
角色：多穿点
输出：
[{"text":"用户养了一只叫团子的猫","kind":"relation"},{"text":"用户一般十二点睡","kind":"habit"}]

现在提取这段对话：
%s
"""


def build_extract_prompt(turns):
    lines = []
    for item in turns:
        user = (item.get("user") or "").strip()
        oc = (item.get("oc") or "").strip()
        if user:
            lines.append(f"用户：{user}")
        if oc:
            lines.append(f"角色：{oc}")
    return PROMPT % "\n".join(lines)


def parse_extract(text):
    """把模型输出解析成 [(text, kind), ...]，容忍多余文字和代码块"""
    if not text:
        return []
    raw = text.strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(raw[start:end + 1])
    except Exception:
        return []
    items = []
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, str):
            items.append((entry, "fact"))
        elif isinstance(entry, dict):
            text = (entry.get("text") or entry.get("fact") or "").strip()
            if text:
                items.append((text, entry.get("kind") or "fact"))
    return items


def due_for_extract(threshold=5):
    """聊够几轮了该抽一次"""
    return _read().get("turns_since_extract", 0) >= threshold


def bump_turn():
    data = _read()
    data["turns_since_extract"] = int(data.get("turns_since_extract", 0)) + 1
    _write(data)


def mark_extracted():
    data = _read()
    data["turns_since_extract"] = 0
    _write(data)
