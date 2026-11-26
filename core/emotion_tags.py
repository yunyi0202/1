# -*- coding: utf-8 -*-
"""情绪 / 动作标签解析

大模型在回复末尾追加形如 <emo:happy><act:wag_tail> 的标签，
渲染层据此切换表情、播放动作，标签本身不上屏。

设计要点：
- 只接受白名单里的取值，模型乱写的标签会被丢弃（不会污染显示）
- 同时在句中的标签也能解析，但通常约定放句尾
- 流式输出时标签可能被切断（如 `<emo:ha`），clean_preview() 负责吞掉半截标签
"""

import re

# 情绪取值必须和 assets/characters/<角色>/expressions/index.json 里的表情 id 一一对应，
# 这样模型给的标签可以直接当表情用，不需要再绕一层映射。
EMOTIONS = (
    "happy",      # 开心
    "excited",    # 兴奋
    "smug",       # 得意
    "shy",        # 害羞
    "surprised",  # 惊讶
    "confused",   # 困惑
    "sad",        # 难过
    "pout",       # 委屈
    "bitter",     # 苦笑
    "angry",      # 生气
    "sleepy",     # 困
    "neutral",    # 平静（不换表情）
)

# 动作取值必须是 core/pet_motion.py 的 ACTIONS 里真实存在的 key，
# 以前这里写的 wag_tail/ear_twitch/nod 在动作表里没有，模型给了标签也播不出来。
ACTIONS = (
    "wag_tail",    # 摇尾巴
    "ear_twitch",  # 抖耳朵
    "nod",         # 点头
    "hop_twice",   # 蹦两下
    "shake_head",  # 摇头
    "bow",         # 鞠躬
    "stretch",     # 伸懒腰
    "droop",       # 垂头
    "sway",        # 扭一下
)

# 情绪对应的气泡前缀，在没有表情帧之前先用它给即时反馈
EMOJI = {
    "happy": "😊",
    "excited": "🤩",
    "smug": "😏",
    "shy": "😳",
    "surprised": "😲",
    "confused": "🤔",
    "sad": "🥺",
    "pout": "😢",
    "bitter": "😅",
    "angry": "😤",
    "sleepy": "😴",
    "neutral": "",
}

_TAG_RE = re.compile(r"<\s*(emo|act)\s*:\s*([A-Za-z_]+)\s*>", re.IGNORECASE)


def split_tags(text):
    """把回复拆成 (干净文本, 情绪, 动作)；没有标签时后两项为 None"""
    if not text:
        return "", None, None

    found = {"emo": None, "act": None}

    def _take(match):
        kind = match.group(1).lower()
        value = match.group(2).lower()
        allowed = EMOTIONS if kind == "emo" else ACTIONS
        if value in allowed and found[kind] is None:
            found[kind] = value
        return ""

    clean = _TAG_RE.sub(_take, text)
    # 清掉标签留下的多余空格与空行
    clean = re.sub(r"[ \t]{2,}", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    return clean, found["emo"], found["act"]


def clean_preview(text):
    """流式预览用：去掉完整标签，并吞掉末尾还没闭合的半个标签"""
    if not text:
        return ""
    text = _TAG_RE.sub("", text)
    tail = text.rfind("<")
    if tail != -1 and ">" not in text[tail:]:
        text = text[:tail]
    return text.rstrip()


def emoji_for(emotion):
    return EMOJI.get(emotion or "", "")


# 模型偶尔会忘记打标签，用关键词兜底，保证形象总有反应。
# 顺序即优先级：越具体的情绪越靠前，"哼" 这种歧义大的放后面。
_KEYWORDS = (
    ("excited", ("太棒了", "好耶", "冲吧", "激动", "等不及", "走走走")),
    ("pout", ("你都不", "不理我", "凭什么", "明明", "哼……", "委屈")),
    ("smug", ("那当然", "小意思", "厉害吧", "这点小事", "不在话下")),
    ("confused", ("咦", "奇怪", "不懂", "什么意思", "搞不懂")),
    ("bitter", ("算了", "随便", "没事的", "苦笑")),
    ("happy", ("哇", "嘿嘿", "太好", "开心", "棒", "耶", "哈哈", "高兴")),
    ("sad", ("难过", "累", "对不起", "抱歉", "呜", "舍不得", "寂寞")),
    ("angry", ("讨厌", "生气", "烦", "过分", "别闹", "哼")),
    ("shy", ("害羞", "不好意思", "脸红", "别看我", "才没有")),
    ("surprised", ("吓", "惊", "突然", "竟然", "居然")),
    ("sleepy", ("困", "睡", "哈欠", "熬夜")),
)

ACTION_BY_EMOTION = {
    "happy": "wag_tail",
    "excited": "hop_twice",
    "smug": "sway",
    "shy": "sway",
    "surprised": "hop_twice",
    "confused": "nod",
    "sad": "droop",
    "pout": "droop",
    "bitter": "shake_head",
    "angry": "shake_head",
    "sleepy": "stretch",
    "neutral": "nod",
}


def guess_emotion(text):
    for emotion, keys in _KEYWORDS:
        if any(key in text for key in keys):
            return emotion
    return "neutral" if text else None


def ensure_tags(text, emotion=None, action=None):
    """优先用模型给的标签；缺失时按正文关键词补一个"""
    if emotion or action:
        return emotion, action
    emotion = guess_emotion(text)
    return emotion, ACTION_BY_EMOTION.get(emotion or "")


class TagStreamFilter:
    """逐段过滤标签，用于流式打印。

    标签可能被切断在两次产出之间（`<em` / `o:happy>`），
    这里把疑似标签开头的片段先扣住，确认不是标签再放出去。
    """

    MAX_HOLD = 24

    def __init__(self):
        self._buffer = ""

    def feed(self, piece):
        self._buffer += piece or ""
        out = []
        while True:
            start = self._buffer.find("<")
            if start == -1:
                out.append(self._buffer)
                self._buffer = ""
                break
            out.append(self._buffer[:start])
            rest = self._buffer[start:]
            end = rest.find(">")
            if end == -1:
                if len(rest) > self.MAX_HOLD:
                    out.append(rest)
                    self._buffer = ""
                else:
                    self._buffer = rest
                break
            candidate = rest[: end + 1]
            tail = rest[end + 1:]
            if _TAG_RE.fullmatch(candidate.strip()):
                self._buffer = tail
            else:
                out.append(candidate)
                self._buffer = tail
        return "".join(out)

    def flush(self):
        rest, self._buffer = self._buffer, ""
        return rest
