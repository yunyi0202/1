# -*- coding: utf-8 -*-
"""本地大模型对接模块

支持两种后端：
1. Ollama（默认，http://127.0.0.1:11434，完全本地离线）
2. OpenAI 兼容接口（LM Studio / vLLM / 任意兼容服务）

检测不到模型时自动降级为本地规则回复，保证程序永远能跑。
"""

import json
import os
import urllib.request
import urllib.error

try:
    from core.emotion_tags import split_tags
    from core.scene_examples import render_scene_block
except ImportError:  # 以脚本方式单独运行 core/ 目录时
    from emotion_tags import split_tags
    from scene_examples import render_scene_block

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "assets", "llm_config.json")

DEFAULT_CONFIG = {
    "provider": "llamacpp",
    "base_url": "http://127.0.0.1:8090/v1",
    "model": "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
    "temperature": 0.72,
    "top_p": 0.85,
    "top_k": 30,
    "repeat_penalty": 1.15,
    "max_tokens": 220,
    "timeout": 90,
    "stream": True,
    # 模型容易自问自答地续写对话，遇到这些就截断
    "stop": ["\n你：", "\n用户：", "\nUser:", "\nHuman:", "<|im_end|>"],
}

PROVIDER_CANDIDATES = [
    ("llamacpp", "http://127.0.0.1:8090/v1"),
    ("ollama", "http://127.0.0.1:11434"),
]


def load_config():
    cfg = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _http_post(url, payload, timeout=60):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def detect_backend(cfg=None):
    """检测可用后端，返回 (可用?, 说明, 已安装的模型列表)

    依次尝试：配置里的后端 → 其他已知后端（llama.cpp 8080 / Ollama 11434）
    """
    cfg = cfg or load_config()
    order = [(cfg.get("provider", "llamacpp"), cfg.get("base_url", ""))]
    for provider, base in PROVIDER_CANDIDATES:
        if provider != order[0][0]:
            order.append((provider, base))

    last_error = ""
    for provider, base in order:
        base = (base or "").rstrip("/")
        if not base:
            continue
        try:
            if provider == "ollama":
                tags = _http_get(base + "/api/tags", timeout=4)
                models = [m.get("name", "") for m in tags.get("models", [])]
                if models:
                    cfg["provider"], cfg["base_url"] = "ollama", base
                    return True, f"Ollama 就绪：{'、'.join(models[:5])}", models
                last_error = "Ollama 运行中但没有下载模型"
                continue
            resp = _http_get(base + "/models", timeout=4)
            names = [m.get("id", "") for m in resp.get("data", [])]
            if names:
                cfg["provider"], cfg["base_url"] = provider, base
                return True, f"{provider} 本地服务就绪：{'、'.join(os.path.basename(n) for n in names[:3])}", names
            last_error = f"{provider} 服务已启动但未加载模型"
        except urllib.error.URLError:
            last_error = last_error or "未检测到本地模型服务"
        except Exception as e:
            last_error = f"检测失败：{e}"
    return False, last_error or "未检测到本地模型服务", []


def _endpoint(cfg, stream=False):
    provider = cfg.get("provider", "llamacpp")
    base = cfg["base_url"].rstrip("/")
    if provider == "ollama":
        return base + "/api/chat"
    return base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"


def _build_payload(messages, cfg, stream=False):
    """按后端拼请求体。llama.cpp 的 OpenAI 兼容接口额外认 top_k / repeat_penalty。"""
    temperature = cfg.get("temperature", 0.85)
    max_tokens = cfg.get("max_tokens", 220)
    top_p = cfg.get("top_p", 0.9)
    top_k = cfg.get("top_k", 40)
    repeat_penalty = cfg.get("repeat_penalty", 1.08)
    stop = cfg.get("stop") or []

    if cfg.get("provider", "llamacpp") == "ollama":
        options = {
            "temperature": temperature,
            "num_predict": max_tokens,
            "top_p": top_p,
            "top_k": top_k,
            "repeat_penalty": repeat_penalty,
        }
        if stop:
            options["stop"] = stop
        return {"model": cfg["model"], "messages": messages, "stream": stream, "options": options}

    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "top_p": top_p,
        "top_k": top_k,
        "repeat_penalty": repeat_penalty,
        "stream": stream,
    }
    if stop:
        payload["stop"] = stop
    return payload


def chat(messages, cfg=None):
    """发送对话请求，返回文本；失败抛异常"""
    cfg = cfg or load_config()
    payload = _build_payload(messages, cfg, stream=False)
    result = _http_post(_endpoint(cfg), payload, cfg.get("timeout", 60))
    if cfg.get("provider", "llamacpp") == "ollama":
        content = result.get("message", {}).get("content", "").strip()
    else:
        content = result["choices"][0]["message"]["content"].strip()
    if not content:
        raise RuntimeError("模型返回空内容")
    return content


def chat_stream(messages, cfg=None):
    """流式对话，逐段 yield 文本增量。后端不支持流式时调用方应回退到 chat()。"""
    cfg = cfg or load_config()
    is_ollama = cfg.get("provider", "llamacpp") == "ollama"
    payload = _build_payload(messages, cfg, stream=True)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        _endpoint(cfg), data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=cfg.get("timeout", 90)) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "ignore").strip()
            if not line:
                continue
            if line.startswith("data:"):
                line = line[5:].strip()
            if line in ("[DONE]", "data: [DONE]"):
                break
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if is_ollama:
                piece = (obj.get("message") or {}).get("content", "")
                finished = bool(obj.get("done"))
            else:
                choices = obj.get("choices") or []
                choice = choices[0] if choices else {}
                piece = (choice.get("delta") or {}).get("content", "")
                finished = bool(choice.get("finish_reason"))
            if piece:
                yield piece
            if finished:
                return


def is_real_turn(item):
    """这条历史是不是「用户真的打了字」的一轮。

    点击、摸头、表情触发的台词，user 字段是 "[互动]" 这类占位符，不是用户发言。
    把它们当对话塞进上下文，模型会看到一串没头没尾的 "[互动]"，
    聊久了语气会跑偏；提炼长期记忆时也会因此抽不出任何事实。
    """
    source = item.get("source") or ""
    if source and source != "llm":
        return False
    user = (item.get("user") or "").strip()
    return bool(user) and not user.startswith("[")


def build_messages(system_prompt, history, user_input, history_limit=8):
    """拼装上下文：人设 + 最近对话 + 当前输入（跳过互动占位轮）"""
    messages = [{"role": "system", "content": system_prompt}]
    real = [item for item in history if is_real_turn(item)]
    for item in real[-history_limit:]:
        messages.append({"role": "user", "content": item.get("user", "")})
        if item.get("oc"):
            messages.append({"role": "assistant", "content": item["oc"]})
    messages.append({"role": "user", "content": user_input})
    return messages


class ChatEngine:
    """对话引擎：优先本地大模型，失败自动降级到规则回复"""

    def __init__(self, oc, system_prompt):
        self.oc = oc
        self.system_prompt = system_prompt
        # 长期记忆块：每次发消息前由桌宠侧填进来（相关的那几条），
        # 不直接塞进 system_prompt，避免聊天越久 prompt 越大。
        self.memory_block = ""
        # 场景示例：按用户这句话的类型挑一组（累/被夸/被推开/试探身份…），
        # 只放两轮，长度控制在 200 字内，不影响人设本身的比重。
        self.scene_block = ""
        # 长对话摘要：越聊越长的历史压成一段「我们聊到哪了」，由桌宠侧填。
        self.summary_block = ""
        self.cfg = load_config()
        self.last_emotion = None
        self.last_action = None
        self.available, self.status, self.models = detect_backend(self.cfg)
        # 模型名不在已安装列表里时尝试自动匹配
        if self.available and self.models:
            current = self.cfg.get("model", "")
            if current not in self.models:
                preferred = next(
                    (m for m in self.models if any(k in m for k in ("qwen", "chinese", "zh"))),
                    self.models[0],
                )
                self.cfg["model"] = preferred
                self.status += f"（已自动选用 {preferred}）"

    def _system(self):
        # 顺序有讲究：人设最重，然后是「聊到哪了」的脉络，再是这次话题的语气参照，
        # 最后才是事实条目。记忆放最后是因为它最容易被当成资料来念，而不是用来对话。
        parts = [self.system_prompt]
        if self.summary_block:
            parts.append(self.summary_block)
        if self.scene_block:
            parts.append(self.scene_block)
        if self.memory_block:
            parts.append(self.memory_block)
        return "\n\n".join(parts)

    def _pick_scene(self, user_input):
        try:
            self.scene_block = render_scene_block(user_input, self.oc.get("name", ""))
        except Exception:      # noqa: BLE001
            self.scene_block = ""

    def reply(self, user_input, history):
        """返回 (回复文本, 来源标记)；文本已去掉情绪标签，标签存在 last_emotion/last_action"""
        self._pick_scene(user_input)
        if self.available:
            try:
                messages = build_messages(self._system(), history, user_input)
                clean, emo, act = split_tags(chat(messages, self.cfg))
                self.last_emotion, self.last_action = emo, act
                if clean:
                    return clean, "llm"
            except Exception as e:
                self.status = f"模型调用失败：{e}"
        self.last_emotion = self.last_action = None
        # 降级：本地规则回复
        from interaction.pet_interaction import get_personality_reply
        return get_personality_reply(user_input, self.oc), "rule"

    def stream(self, user_input, history):
        """流式产出原始文本片段（含标签），由调用方负责清洗与解析"""
        self._pick_scene(user_input)
        messages = build_messages(self._system(), history, user_input)
        yield from chat_stream(messages, self.cfg)
