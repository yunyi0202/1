import random

# 示例OC（凨逸），仅作为演示默认值，可由用户自定义覆盖
example_oc = {
    "name": "凨逸",
    "species": "凨狼一脉风云狼，带有星月狼血脉",
    "personality": "平时阳光开朗超级活泼，永远精力旺盛；遇到严肃的事情会立刻收住玩心，变得认真靠谱",
    "appearance": "天蓝色皮毛、白色腹部，黄色花纹（额头龙卷风纹样、左手背月亮图案、右手背星星图案、手臂四角星），金黄色圆形眼睛，蓬松大尾巴",
    "background": "世代居住在云海之上，天生与风云亲和，拥有操控风云的力量，混有星月狼血脉可借星月力量，相当于人类18-20岁少年",
    "likes": ["吹风看云", "晚上躺云上看星空月亮", "巧克力类甜品", "肉", "云上的风云花"],
    "dislikes": ["潮湿闷人的天气", "被说小短腿", "麻烦的规矩"],
    "dream": "跑到云的尽头看看外面的世界",
    "age": "相当于人类18-20岁",
    "greeting": "哟！你终于来啦，我刚才在云上面躺了好久，正闲得慌呢！"
}

def get_random_interaction(oc_info):
    """随机互动台词，结合OC外貌/特征生成"""
    name = oc_info.get("name", "我")
    appearance = oc_info.get("appearance", "")
    base_lines = [
        "嘿嘿，别戳我呀！",
        "哇！吓我一跳！你走路怎么没声的？",
        "你在干嘛呀～陪我待一会儿好不好？",
        "好痒！别挠我耳朵！",
        "摸头好舒服，再多摸两下嘛～",
        "今天心情超棒的！"
    ]
    # 有尾巴/兽耳特征时补充对应互动台词
    if "尾巴" in appearance:
        base_lines.append("尾巴被你晃得摇起来啦！")
    if "耳" in appearance:
        base_lines.append("耳朵竖起来啦！")
    return random.choice(base_lines)

def _join_list(field):
    if isinstance(field, list):
        return "、".join(field)
    return str(field)


def _ask_you(user_call):
    """避免出现「你你呢」这类重复称呼"""
    if not user_call or user_call in ("你", "您"):
        return "你"
    return user_call

def get_personality_reply(user_input, oc_info):
    """
    根据用户输入和录入的OC人设动态生成回复，不写死固定角色台词。
    回复优先读取oc_info里的人设字段，保证回答贴合用户自定义设定。
    """
    name = oc_info.get("name", "我")
    personality = oc_info.get("personality", "性格温和自然")
    species = oc_info.get("species", "")
    appearance = oc_info.get("appearance", "")
    background = oc_info.get("background", "")
    likes = _join_list(oc_info.get("likes", []))
    dislikes = _join_list(oc_info.get("dislikes", []))
    dream = oc_info.get("dream", "")
    age = oc_info.get("age", "")
    user_call = oc_info.get("user_call", "你")

    text = user_input.lower()

    # 1. 身份/介绍类
    if any(k in text for k in ["你是谁", "介绍一下", "身份", "你叫什么"]):
        reply = f"我是{name}呀！"
        if species:
            reply += f"是{species}。"
        if appearance:
            reply += f"我长着{appearance}。"
        if age:
            reply += f"按年纪算我现在{age}啦！"
        return reply

    # 2. 背景/能力/来历类
    if any(k in text for k in ["来历", "背景", "能力", "力量", "技能", "身世", "种族", "血脉"]):
        reply = f"关于我呀，{background}"
        return reply

    # 3. 住处类
    if any(k in text for k in ["住", "哪里", "家", "在哪"]):
        import re
        loc = ""
        m = re.search(r"(?:住在|独居在|居于|生活在)([^，。；,]+)", background)
        if m:
            loc = m.group(1).strip()
        if loc:
            return f"我住在{loc}呀，那里待着挺自在的！"
        if background:
            return f"我就在自己熟悉的地方待着，{background}。"
        return "我就待在自己喜欢的地方呀，自在就好！"

    # 4. 喜好/饮食/爱好类（优先判断，避免和讨厌类串台）
    if any(k in text for k in ["喜欢什么", "爱好", "爱吃", "爱吃什么", "饿", "甜", "喝什么", "爱玩"]):
        if likes:
            return f"我最喜欢的就是{likes}啦！每次碰到都开心得不行！"
        return "我就喜欢待着舒服、自在的事，怎么开心怎么来！"

    # 5. 讨厌/反感类
    if any(k in text for k in ["讨厌什么", "烦什么", "不喜欢什么", "反感", "怕什么"]):
        if dislikes:
            return f"我最不喜欢{dislikes}了，碰上就浑身不舒服！"
        return "让我觉得别扭、不自在的事，我都不太喜欢。"

    # 6. 性格类
    if any(k in text for k in ["性格", "脾气", "认真", "平时是什么样"]):
        return f"我嘛，{personality}，跟我相处久了你就知道啦！"

    # 7. 日常/平时在做什么
    if any(k in text for k in ["平时", "日常", "干嘛", "做什么", "在干嘛"]):
        return f"我平时就做些自己喜欢的事，自在得很！你呢，今天都在忙什么呀？"

    # 8. 梦想/愿望类
    if any(k in text for k in ["梦想", "愿望", "想去", "目标"]):
        if dream:
            return f"我的梦想呀，是{dream}！想想就觉得超期待的！"
        return "我还在想自己最想去做什么呢，慢慢来呗！"

    # 9. 年龄类
    if any(k in text for k in ["多大", "年龄", "几岁"]):
        if age:
            return f"我现在{age}啦！"
        return "年纪这事儿我不太在意，开心就好！"

    # 10. 问候类
    if any(k in text for k in ["你好", "嗨", "哈喽", "在吗", "早上好", "晚上好"]):
        return f"你来啦！{oc_info.get('greeting', '有什么想聊的呀？')}"

    # 11. 日常向：今天吃了什么 / 吃了没
    likes_list = oc_info.get("likes", []) if isinstance(oc_info.get("likes"), list) else []
    if any(k in text for k in ["吃了", "吃什么", "吃饭", "好吃", "饭", "饿不饿"]):
        food = next((x for x in likes_list if any(w in x for w in ["甜", "肉", "鱼", "饭", "菜", "巧克力", "蛋糕", "水果", "汤", "面", "零食"])), "")
        what = f"吃了点{food}" if food else "随便吃了点东西"
        return f"我今天{what}，还算满足。{_ask_you(user_call)}呢，吃了什么好吃的？"

    # 12. 日常向：心情 / 累 / 烦
    if any(k in text for k in ["心情", "开心", "难过", "累", "烦", "压力", "emo", "不好"]):
        return f"我心情还行呀～{_ask_you(user_call)}要是累了，就先歇一会儿，我陪着你。"

    # 13. 日常向：睡觉 / 熬夜 / 困
    if any(k in text for k in ["睡", "困", "熬夜", "几点起", "起床"]):
        return f"我睡得还行～不过{_ask_you(user_call)}也要早点睡呀，别又熬到很晚。"

    # 14. 日常向：今天过得怎么样 / 在做什么
    if any(k in text for k in ["今天过得", "过得怎么样", "在做什么", "在干什么", "忙什么", "有空吗"]):
        return f"我今天就在附近晃悠，没什么大事。{_ask_you(user_call)}呢，今天过得顺吗？"

    # 15. 亲密表达：想你 / 喜欢你 / 抱抱
    if any(k in text for k in ["想你", "喜欢你", "爱你", "抱抱", "亲亲", "陪陪我"]):
        relationship = oc_info.get("relationship", "朋友")
        return f"诶……你这么说我会不好意思的啦！我们可是{relationship}，我当然也想你呀～"

    # 16. 早晚安
    if any(k in text for k in ["早安", "早上好"]):
        return f"早呀！{_ask_you(user_call)}今天也一起好好过吧！"
    if any(k in text for k in ["晚安", "睡了", "去睡"]):
        return f"晚安啦，{_ask_you(user_call)}做个好梦，明天见～"

    # 疑问类兜底：基于人设语气回应，不编造设定外内容
    if any(w in text for w in ["为什么", "怎么", "什么", "哪", "吗", "能不能", "会不会", "？", "?"]):
        return "唔……这个问题我想想哦，我按自己的感觉说啦！你再多跟我讲讲呗？"

    # 普通闲聊兜底
    casual = [
        "原来是这样呀，快跟我多说说！",
        "嘿嘿，你说的我懂！这事听着挺有意思的！",
        "哦！这样啊！那下次我们一起试试好不好？",
        "哈哈，你点子好多呀！"
    ]
    return random.choice(casual)
