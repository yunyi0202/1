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

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "assets", "llm_config.json")

DEFAULT_CONFIG = {
    "provider": "llamacpp",
    "base_url": "http://127.0.0.1:8080/v1",
    "model": "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
    "temperature": 0.85,
    "max_tokens": 220,
    "timeout": 90,
}

PROVIDER_CANDIDATES = [
    ("llamacpp", "http://127.0.0.1:8080/v1"),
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


def chat(messages, cfg=None):
    """发送对话请求，返回文本；失败抛异常"""
    cfg = cfg or load_config()
    provider = cfg.get("provider", "ollama")
    base = cfg["base_url"].rstrip("/")
    if provider == "ollama":
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": cfg.get("temperature", 0.85),
                "num_predict": cfg.get("max_tokens", 220),
            },
        }
        result = _http_post(base + "/api/chat", payload, cfg.get("timeout", 60))
        content = result.get("message", {}).get("content", "").strip()
        if not content:
            raise RuntimeError("模型返回空内容")
        return content

    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg.get("temperature", 0.85),
        "max_tokens": cfg.get("max_tokens", 220),
    }
    url = base + "/chat/completions" if base.endswith("/v1") else base + "/v1/chat/completions"
    result = _http_post(url, payload, cfg.get("timeout", 60))
    return result["choices"][0]["message"]["content"].strip()


def build_messages(system_prompt, history, user_input, history_limit=8):
    """拼装上下文：人设 + 最近对话 + 当前输入"""
    messages = [{"role": "system", "content": system_prompt}]
    for item in history[-history_limit:]:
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
        self.cfg = load_config()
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

    def reply(self, user_input, history):
        """返回 (回复文本, 来源标记)"""
        if self.available:
            try:
                messages = build_messages(self.system_prompt, history, user_input)
                return chat(messages, self.cfg), "llm"
            except Exception as e:
                self.status = f"模型调用失败：{e}"
        # 降级：本地规则回复
        from interaction.pet_interaction import get_personality_reply
        return get_personality_reply(user_input, self.oc), "rule"
