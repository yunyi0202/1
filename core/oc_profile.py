# -*- coding: utf-8 -*-
"""OC 人设标准化模块

把用户录入的 OC 设定标准化为：
1. 立绘生成提示词（给绘画工具用）
2. 角色 System Prompt（给本地大模型 / Open-LLM-VTuber 用）
"""

import glob
import json
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "assets", "oc_config.json")
PROMPT_DIR = os.path.join(BASE_DIR, "assets")
PORTRAIT_DIR = os.path.join(BASE_DIR, "assets", "oc_portraits")


def slug(oc):
    """把 OC 名字转成可以安全用于文件名的标识（保留中文，去掉非法字符）"""
    name = (oc or {}).get("name") or "oc"
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_")
    return cleaned or "oc"


def pet_title(oc):
    """桌宠窗口标题 / 快捷方式名，完全由角色名决定"""
    return f"{(oc or {}).get('name') or 'OC'}桌宠"


def find_sprite(oc):
    """按优先级找一个可用的透明立绘。

    1. 配置里显式写了 sprite 字段，直接用
    2. {名字}_chibi_transparent.png / {名字}_transparent.png
    3. 通用的 pet_sprite.png
    4. 目录里只有一个 *_transparent.png 时就用它
    """
    explicit = (oc or {}).get("sprite")
    if explicit:
        path = explicit if os.path.isabs(explicit) else os.path.join(BASE_DIR, explicit)
        if os.path.exists(path):
            return path

    name = slug(oc)
    candidates = [
        os.path.join(PORTRAIT_DIR, f"{name}_chibi_transparent.png"),
        os.path.join(PORTRAIT_DIR, f"{name}_transparent.png"),
        os.path.join(PORTRAIT_DIR, "pet_sprite.png"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def find_poses(character_id=None, sprite=None):
    """角色目录下的姿势图：assets/characters/<id>/poses/*.png

    返回 {动作名: 图片路径}，动作名就是文件名（bow.png -> "bow"）。
    这些图需要与基础立绘同画布、同脚底基线（用 tools/prepare_pose.py 生成）。
    """
    from core.character_store import active_id, char_dir

    ids = []
    if character_id:
        ids.append(character_id)
    active = active_id()
    if active and active not in ids:
        ids.append(active)

    found = {}
    for cid in ids:
        folder = os.path.join(char_dir(cid), "poses")
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".png"):
                continue
            if name.startswith("_") or name.startswith("."):
                continue
            pose_name, _ = os.path.splitext(name)
            # 烘焙图（bake_pose.py 产物）只是形变的快照，运行时用实时形变更连贯，
            # 所以同名 .baked 存在时不当姿势图加载，只作为素材留着
            if os.path.exists(os.path.join(folder, pose_name + ".baked")):
                continue
            found.setdefault(pose_name, os.path.join(folder, name))
    return found


def find_icon(oc):
    """桌面快捷方式图标，优先角色同名 .ico"""
    explicit = (oc or {}).get("icon")
    if explicit:
        path = explicit if os.path.isabs(explicit) else os.path.join(BASE_DIR, explicit)
        if os.path.exists(path):
            return path
    for name in (f"{slug(oc)}.ico", "pet.ico"):
        path = os.path.join(PROMPT_DIR, name)
        if os.path.exists(path):
            return path
    # 兜底：assets 下只有一个 .ico 时用它
    found = sorted(glob.glob(os.path.join(PROMPT_DIR, "*.ico")))
    return found[0] if len(found) == 1 else None


# 人设字段清单：用户录入时逐项询问
FIELDS = [
    ("name", "OC名字"),
    ("species", "种族 / 来历"),
    ("personality", "性格特点"),
    ("appearance", "外貌特征（毛色、花纹、眼睛、体型、特殊标记）"),
    ("markings", "专属标记（花纹具体位置、配饰、纹样，可留空）"),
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

# 可选资源字段：不从录入流程询问，但配置文件里写了就保留
ASSET_FIELDS = (
    "sprite", "icon",
    "reference", "references", "use_reference",   # 生图参考图
    "art_style", "species_kind",                  # 生图画风 / 物种
    "appearance_en", "markings_en",               # 可选：英文外貌，给 CLIP 更准
)

# 画风：决定提示词前缀与细节描述
ART_STYLES = {
    "chibi": "Q 版（大头小身，适合桌宠）",
    "anime": "二次元立绘",
    "semi_real": "半写实",
}

# 物种：auto 时按「种族 / 外貌 / 背景」里的关键词猜
SPECIES_KINDS = {
    "auto": "按设定自动判断",
    "furry": "兽人 / 拟人动物",
    "human": "人类",
    "creature": "非人生物（龙、精灵、机械等）",
}

_STYLE_PROMPT = {
    "chibi": (
        "chibi, Q-version, cute desktop mascot, big round head, small compact body, "
        "short limbs, super deformed, full body, standing, front view, feet visible, "
        "solo, single character"
    ),
    "anime": (
        "anime style, full body character illustration, clean lineart, cel shading, "
        "standing pose, facing viewer, solo, single character"
    ),
    "semi_real": (
        "semi-realistic character illustration, detailed texture, soft studio lighting, "
        "full body, high detail, solo, single character"
    ),
}

_SUBJECT_PROMPT = {
    "furry": "anthro furry character, animal ears and tail, non-human face",
    "human": "human character, human face, human skin",
    "creature": "non-human creature character, original species design",
}

# 关键词顺序有意义：先认兽人（「兽人」里含「人」，必须先命中），再非人生物，最后人类
_SPECIES_KEYS = {
    "furry": (
        "兽人", "兽", "毛", "尾", "狼", "狐", "猫", "犬", "兔", "熊", "虎", "狮",
        "鹿", "羊", "鼠", "furry", "anthro", "kemono", "兽娘", "兽设",
    ),
    "creature": (
        "龙", "精灵", "恶魔", "天使", "机械", "机器人", "妖精", "怪物", "异形",
        "史莱姆", "金属", "机体", "仿生", "义体", "半神", "兽化体",
        "dragon", "elf", "demon", "robot", "slime", "android", "cyborg",
    ),
    "human": (
        "人类", "人", "少年", "少女", "学生", "上班族", "骑士", "王子", "公主",
        "human", "boy", "girl",
    ),
}

_STYLE_TAIL = {
    "chibi": (
        "flat color illustration, clean lineart, cel shading, solid white background, "
        "isolated on white, no background scenery"
    ),
    "anime": (
        "clean lineart, cel shading, full body from head to toe, solid white background, "
        "isolated on white, no background scenery"
    ),
    "semi_real": (
        "detailed rendering, full body from head to toe, solid white background, "
        "isolated on white, no background scenery"
    ),
}


def _as_text(value, default=""):
    if isinstance(value, list):
        return "、".join(str(v) for v in value)
    return str(value).strip() if value else default


def resolve_species_kind(oc):
    """确定物种分类：优先用手动设置，auto 时按文本关键词猜"""
    chosen = (oc or {}).get("species_kind") or "auto"
    if chosen in ("furry", "human", "creature"):
        return chosen
    text = " ".join(
        _as_text((oc or {}).get(key)) for key in ("species", "appearance", "background")
    ).lower()
    for kind in ("furry", "creature", "human"):
        if any(key.lower() in text for key in _SPECIES_KEYS[kind]):
            return kind
    return "human"


def resolve_art_style(oc):
    """画风，非法值回退 Q 版"""
    style = (oc or {}).get("art_style") or "chibi"
    return style if style in _STYLE_PROMPT else "chibi"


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
    # 资源路径等可选字段原样保留，不被标准化丢掉
    for extra in ASSET_FIELDS:
        if extra not in raw:
            continue
        value = raw[extra]
        # use_reference 这类布尔值 False 也是有效值，不能用 if value 判断
        if extra == "use_reference" or value:
            oc[extra] = value
    return oc


def load_character_config(char_id):
    """读取角色库里指定角色的配置（不改变当前生效角色）"""
    from core.character_store import load_raw

    raw = load_raw(char_id)
    return normalize_config(raw) if raw else None


def load_config():
    """读取当前生效角色；角色库为空时回退到旧的单角色配置"""
    from core.character_store import active_character

    raw = active_character()
    if raw:
        return normalize_config(raw)
    if not os.path.exists(CONFIG_PATH):
        return None
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return normalize_config(json.load(f))
    except Exception:
        return None


def save_config(oc):
    """写回当前生效角色，并镜像一份到旧的单角色路径"""
    from core.character_store import active_id, ensure_seed, save_character

    ensure_seed()
    char_id = active_id() or slug(oc)
    save_character(char_id, oc)
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(oc, f, ensure_ascii=False, indent=2)


def _english_only(text):
    """只保留能交给 CLIP 的英文片段；中文原样塞进去只会稀释提示词"""
    text = (text or "").strip()
    if not text:
        return ""
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return ""
    return text


# 取景放最前面：CLIP 对句首的词更敏感，「full body」放后面时 SDXL 经常只画半身
_FRAMING = (
    "full body, standing, from head to toe, solo, single character, "
    "solid white background, isolated on white"
)


def build_portrait_prompt(oc):
    """立绘提示词：取景 + 画风 + 物种 + 外貌 + 专属标记，全部来自人设"""
    style = resolve_art_style(oc)
    kind = resolve_species_kind(oc)
    parts = [_FRAMING, _STYLE_PROMPT[style], _SUBJECT_PROMPT[kind]]
    species_en = _english_only(_as_text(oc.get("species")))
    if species_en:
        parts.append(species_en)
    appearance = _as_text(oc.get("appearance_en")) or _as_text(oc.get("appearance"))
    if appearance:
        parts.append(appearance)
    markings = _as_text(oc.get("markings_en")) or _as_text(oc.get("markings"))
    if markings:
        parts.append(markings)
    parts.append(_STYLE_TAIL[style])
    # 风格前缀和尾部会有重复词（clean lineart 等），去重后交给 CLIP
    seen, words = set(), []
    for part in parts:
        for word in (w.strip() for w in part.split(",")):
            if word and word.lower() not in seen:
                seen.add(word.lower())
                words.append(word)
    return ", ".join(words)


def build_negative_prompt(oc):
    """负面词：通用质量词 + 按物种排除「被画成另一种生物」"""
    words = [
        "lowres", "bad anatomy", "bad hands", "extra fingers", "missing fingers",
        "extra limbs", "deformed", "blurry", "watermark", "text", "signature",
        "jpeg artifacts", "ugly", "duplicate", "cropped", "out of frame",
        # 桌宠立绘必须是白底全身像，这两类最常被模型违反
        "close-up", "portrait crop", "background scenery", "street", "sky",
        "clouds", "landscape", "gradient background",
        "multiple views", "multiple characters", "reference sheet", "turnaround",
        "collage", "split screen", "upper body", "half body", "indoor", "wall", "door",
    ]
    kind = resolve_species_kind(oc)
    if kind == "furry":
        words += ["human face", "human skin", "human hair", "human body"]
    elif kind == "human":
        words += ["animal ears", "animal tail", "muzzle", "snout", "anthro"]
    else:
        # 非人生物很多是类人形的（精灵、机械、恶魔），只压畸形，不禁人脸
        words += ["multiple heads", "malformed anatomy", "mutated limbs"]
    return ", ".join(words)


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
5. 用户如果表达亲密、依赖、喜欢你之类的情绪，用符合关系设定（{oc['relationship']}）的方式回应，保持角色一贯的性格。

【回复格式（很重要）】
正文结束后，紧接着追加一个情绪标签和一个动作标签，格式必须完全一致，例如：<emo:happy><act:wag_tail>
- 情绪只能从这里选：happy 开心 / excited 兴奋 / smug 得意 / shy 害羞 / surprised 惊讶 / confused 困惑 / sad 难过 / pout 委屈 / bitter 苦笑 / angry 生气 / sleepy 困 / neutral 平静
- 动作只能从这里选：wag_tail 摇尾巴 / ear_twitch 抖耳朵 / nod 点头 / hop_twice 蹦两下 / shake_head 摇头 / bow 鞠躬 / stretch 伸懒腰 / droop 垂头 / sway 扭一下
- 标签是给形象渲染用的，绝对不要写进正文，也不要在正文里提到标签。
- 情绪必须跟着正文走：说累、说难过就用 sad / pout / bitter，认真解释就用 neutral，别一律 happy。
- 动作要和情绪搭配，**不要连续几条都用 wag_tail**：平静、认真、难过时用 nod / droop / sway，只有兴奋才用 hop_twice。
- 下面的示例只用来示范长度和标签写法，**不要照抄示例里的句子**，用自己的话说。

【语气示例（只示范长度和标签格式，语气必须以上面的【说话风格】为准）】
用户：外面下雨了。
{oc['name']}：哦哦，那晾在外面的东西得收一下了吧？<emo:surprised><act:ear_twitch>
用户：我明天要早起。
{oc['name']}：那我今晚少吵你一点，别又赖床起不来。<emo:neutral><act:nod>
用户：今天被老师说了，有点难受。
{oc['name']}：唔……被说了肯定不好受。要不要跟我说说是怎么回事？<emo:sad><act:droop>
用户：记得晚上提醒我早点睡。
{oc['name']}：好，到点我叫你，别装没听见哦。<emo:neutral><act:nod>"""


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
