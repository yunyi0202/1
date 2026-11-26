# -*- coding: utf-8 -*-
"""回复收尾清洗：把 7B 偶尔漏出来的"AI 腔"和排版噪音擦掉。

原则是**宁可少改**：只在明显能判定为噪音时才动手，正常的语气、口头禅、
省略号一律不碰。判断不了的一律保留原文。
"""

import re

# 整句丢弃：这些短语一旦出现，整句都不是角色会说的话
_TEMPLATE = (
    "希望对你有所帮助", "希望对你有帮助", "希望这些对你有帮助", "希望这能帮到你",
    "作为ai", "作为一个人工智能", "我是一个ai", "我是ai语言模型", "我是一个语言模型",
    "有什么我可以帮", "还有什么可以帮", "还有其他问题", "如果你有其他问题",
    "以上是", "综上所述", "需要注意的是",
)

# 句中噪音：只删词不删句
_FILLER = ("首先，", "首先,", "其次，", "其次,", "最后，", "最后,",
           "总的来说，", "总之，", "不过呢，")

_SENT_END = "。！？!?…"


def _split_sentences(text):
    parts, buf = [], ""
    for char in text:
        buf += char
        if char in _SENT_END:
            parts.append(buf)
            buf = ""
    if buf.strip():
        parts.append(buf)
    return parts


def _join_lines(text):
    """模型列清单时的硬换行，直接拼成一句口语。"""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines:
        return ""
    out = lines[0]
    for line in lines[1:]:
        if out and out[-1] in _SENT_END + "，、；,;":
            out += line
        else:
            out += "，" + line
    return out


def polish(text, max_sentences=3, hard_limit=4):
    """返回清洗后的回复。参数说明：

    max_sentences：超过 hard_limit 句时保留几句
    hard_limit：多少句以上算"话太多"
    """
    if not text:
        return text
    original = text.strip()

    # 模型有时会自己带上名字前缀，也会把整句包在引号里
    text = re.sub(r"^\s*[^\s：:]{1,8}[：:]\s*", "", original)
    text = re.sub(r"^[「\"“'](.*)[」\"”']$", r"\1", text.strip(), flags=re.S)
    text = text.lstrip("「\"“'")        # 只包了半截引号的情况

    # markdown 残留
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*·]\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*\d+[.、)]\s+", "", text, flags=re.M)

    # 硬换行拼成一句口语（模型列清单时读起来像在念 PPT）
    text = _join_lines(text.strip())

    for filler in _FILLER:
        text = text.replace(filler, "")

    # 去整句模板话
    sentences = _split_sentences(text)
    kept = [s for s in sentences
            if not any(tpl in s.lower() for tpl in _TEMPLATE)]
    if kept:
        text = "".join(kept)
    else:
        text = original          # 全被清掉了，说明判断失误，退回原文

    # 连续标点压缩：？？？ ！！！ 这种保留一个
    text = re.sub(r"([。！？!?])\1{1,}", r"\1", text)
    text = re.sub(r"\.{3,}", "…", text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()

    # 话太多就截断（保留前 max_sentences 句）
    sentences = _split_sentences(text)
    if len(sentences) > hard_limit:
        text = "".join(sentences[:max_sentences]).rstrip(_SENT_END) + "…"

    return text.strip() or original
