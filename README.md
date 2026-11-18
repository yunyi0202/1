# 自定义 OC 专属 AI 桌宠（整合版 v2）

## 项目简介
一个"输入人设 → 自动生成角色"的 Furry 兽设桌宠项目。用户录入自己原创 OC 的名字、种族、性格、外貌、喜好、说话风格与关系设定，程序自动生成角色 Prompt 与立绘提示词，并让 OC 以符合人设的语气进行日常对话、互动和提醒提醒。

技术底座对接开源项目 **Open-LLM-VTuber**（GitHub 10k+ star，本地离线 AI 伴侣 / Live2D 桌宠），对话大脑使用本地 **Ollama** 小模型，全程离线运行，不联网、不打开任何外部网页。

## 架构与模块

| 模块 | 文件 | 说明 |
|---|---|---|
| 人设标准化 | `core/oc_profile.py` | 录入 13 项人设字段，标准化为配置；生成角色 System Prompt 与立绘提示词 |
| 对话大脑 | `core/llm_bridge.py` | 对接本地 Ollama / OpenAI 兼容接口，带上下文记忆；模型不可用时自动降级规则回复 |
| 对话记忆 | `memory/chat_memory.py` | 聊天记录 JSON 持久化，向模型提供最近 8 轮上下文 |
| 桌宠互动 | `interaction/pet_interaction.py` | 随机互动台词 + 规则版人设回复（模型不可用时的兜底） |
| 桌面提醒 | `reminder/desktop_reminder.py` | 提醒持久化、每日/一次性、运行时到点触发 |
| 桌宠核心 | `core_vtuber/` | Open-LLM-VTuber Windows 预编译包（Live2D 桌宠窗口模式） |
| 立绘资源 | `assets/oc_portraits/`、`live2d_resources/` | 立绘提示词与 Live2D 模型资源目录 |

## 使用方式

1. 双击桌面快捷方式 `OC全功能桌宠`（或运行 `python integrated_start.py`）
2. 首次运行按提示录入 OC 设定（除名字外均可跳过）；已保存过会询问是否继续使用
3. 程序自动完成：
   - 生成 `assets/oc_portraits/portrait_prompt.txt`（立绘提示词）
   - 生成 `assets/character_prompt.txt`（角色 Prompt，可同步给 Open-LLM-VTuber）
   - 检测本地模型，可用则进入大模型对话，不可用则规则模式
4. 进入聊天，支持指令：

```
/t      触发一次桌宠互动
/i      查看当前人设
/r      查看提醒清单
/a HH:MM 内容    新增每日提醒
/d 序号          删除提醒
/m      查看聊天记忆统计
/clear  清空聊天记忆
/llm    查看本地模型状态
/q      退出
```

## 让 OC 像真人一样自由聊天（关键一步）

规则模式只能回答设定内话题。要"今天吃了什么"这种自由闲聊，需要本地大模型。项目支持两种后端，任选其一：

### 方式一：llama.cpp（推荐，免安装、直接吃显卡）

1. 下载 llama.cpp 的 Windows Vulkan 构建（`llama-*-bin-win-vulkan-x64.zip`，约 37MB），解压到 `llama_runtime/`
2. 下载中文对话模型 GGUF（如 `qwen2.5-7b-instruct-q4_k_m-*.gguf`，约 4.4GB）放到 `models/`
3. 直接重启本程序：会自动拉起 `llama-server`（`-ngl 99` 显卡全量卸载），并在 `127.0.0.1:8080` 提供 OpenAI 兼容接口

### 方式二：Ollama

```powershell
ollama pull qwen2.5:7b
```

程序会自动检测 `127.0.0.1:11434`，优先使用已就绪的后端。

模型配置在 `assets/llm_config.json`：`provider` 支持 `llamacpp` / `ollama` / `openai_compatible`，`model` 指定模型名，显存吃紧时可换 `qwen2.5:1.5b` 这类小模型。

## 与 Open-LLM-VTuber 的配合

- `integrated_start.py`：命令行版，跑通人设、Prompt、对话、记忆、提醒、互动全流程
- `core_vtuber/`：解压后的 Open-LLM-VTuber，提供带 Live2D 形象的透明桌宠窗口
- `assets/character_prompt.txt`：直接填入 VTuber 角色配置的 persona prompt，让窗口版桌宠沿用同一人设

## 项目创新点
- 一键人设化：13 项设定 → 自动生成角色 Prompt + 立绘提示词，不需要改代码
- 双层对话引擎：本地大模型为主，规则回复兜底，断网/无模型也能跑
- 全本地离线：对话数据不出本机
- 持久化记忆与提醒：重启不丢，能跨天延续相处

## 目录结构
```
oc-integrated-pet/
├── core/                    # 人设标准化 + 本地大模型对接
├── assets/
│   ├── oc_config.json       # 已录入的人设
│   ├── character_prompt.txt # 角色 Prompt
│   ├── llm_config.json      # 模型配置
│   └── oc_portraits/        # 立绘提示词/立绘
├── memory/                  # 对话记忆 + chat_history.json
├── interaction/             # 互动台词 + 规则回复
├── reminder/                # 提醒模块 + reminders.json
├── core_vtuber/             # Open-LLM-VTuber 核心
├── live2d_resources/        # Live2D 模型
├── integrated_start.py      # 整合启动入口
└── README.md
```

## 使用的开源项目
- [Open-LLM-VTuber](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber) — 本地 AI 伴侣 / Live2D 桌宠核心
- [Ollama](https://github.com/ollama/ollama) — 本地大模型运行时
- [Qwen2.5](https://huggingface.co/Qwen) — 中文对话模型
