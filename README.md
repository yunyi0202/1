# 自定义 OC 专属 AI 桌宠

录一次人设，就能得到一个「只属于你的角色」的桌面桌宠：它会用符合人设的语气聊天、会做表情和动作、会被你拖着甩来甩去、会记住你说过的事，断网也能跑。

对话大脑是本地 **llama.cpp + Qwen2.5**（也兼容 Ollama / 任意 OpenAI 兼容接口），全程离线，聊天内容不出本机。

![待机演示](assets/pet_motion_demo.gif)

---

## 现在能做到什么

| 能力 | 说明 |
|---|---|
| 自由对话 | 本地 7B 模型，流式输出，首字约 0.3 秒 |
| 11 个表情 | 开心 / 苦笑 / 生气 / 难过 / 害羞 / 惊讶 / 得意 / 困惑 / 困倦 / 兴奋 / 委屈，可点菜单、可从面板自选 |
| 8 个动作 | 鞠躬、蹦两下、摇头、伸懒腰，以及表情专属的跺脚、垂头、惊吓、晃身、歪头、打瞌睡、挺胸 |
| Q 弹物理 | 静止呼吸、被戳回弹、拖动、甩出去走抛物线、撞墙反弹、落地压扁、贴边吸附 |
| 长期记忆 | 跨天提炼事实，按话题召回，20 天半衰期衰减 |
| 长对话摘要 | 每 8 轮把更早的对话压成一段 120 字摘要，聊到 20 轮也不失忆 |
| 主动搭话 | 闲置 25 分钟、且距上次超过 90 分钟、一天不超过 3 次 |
| 离线朗读 | Windows 自带 SAPI，零依赖、不联网 |
| 创作台 | 角色库 + 13 项人设表单，新建/切换/删除角色，一键召唤到桌面 |

---

## 快速开始

**依赖**：Python 3.10+、`PyQt6`、`Pillow`。系统里没有就 `python -m pip install PyQt6 Pillow`。

**模型（可选，没有也能跑）**：

1. llama.cpp 的 Windows Vulkan 构建解压到 `llama_runtime/`（需要 `llama-server.exe`）
2. 任意 GGUF 中文对话模型放到 `models/`，例如 `Qwen2.5-7B-Instruct-Q4_K_M.gguf`
3. 启动时程序会自动拉起 `llama-server`（`-ngl 99`），在 `127.0.0.1:8090` 提供 OpenAI 兼容接口

没有模型时自动降级为规则回复，形象和物理仍然正常。

**启动**：

```bash
python creator_panel.py        # 创作台（推荐入口，可选角色后召唤到桌面）
python desktop_pet.py          # 直接启动当前角色
python desktop_pet.py --character 凨逸
python desktop_pet.py --width 120   # 临时改大小
python desktop_pet.py --no-model    # 不加载模型，纯形象
python integrated_start.py     # 命令行版（录入人设 + 终端对话）
```

`assets/llm_config.json` 控制后端与采样参数：

```json
{ "provider": "llamacpp", "model": "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
  "temperature": 0.72, "top_p": 0.85, "top_k": 30, "repeat_penalty": 1.15 }
```

`provider` 支持 `llamacpp` / `ollama` / `openai_compatible`。

---

## 架构

| 模块 | 文件 | 职责 |
|---|---|---|
| 人设标准化 | `core/oc_profile.py` | 13 项人设字段 → 配置 + System Prompt + 立绘提示词；定位立绘/图标/姿势图 |
| 角色库 | `core/character_store.py` | `assets/characters/<id>/` 的读写、当前角色记录、旧版单角色迁移 |
| 对话大脑 | `core/llm_bridge.py` | 后端探测、流式对话、上下文拼装（人设 + 摘要 + 场景 + 记忆） |
| 情绪协议 | `core/emotion_tags.py` | 解析 `<emo:*><act:*>`，流式输出时扣住半截标签，关键词兜底 |
| 场景示例 | `core/scene_examples.py` | 按用户这句话的类型，只注入一组对应语气示例 |
| 回复润色 | `core/reply_polish.py` | 去 AI 腔、去 markdown、压复读标点、超长截断 |
| 形体物理 | `core/pet_motion.py` | 弹簧形变、跳跃、拖拽/抛掷、动作库（纯数值，不依赖 Qt） |
| 绘制规则 | `core/pet_render.py` | 脚底为支点的非等比绘制 + 折腰，桌面端与离屏预览共用 |
| 短期记忆 | `memory/chat_memory.py` | 聊天记录持久化、最近若干轮上下文 |
| 长期记忆 | `memory/long_term.py` | 事实提炼、检索打分、去重、衰减 |
| 对话摘要 | `memory/chat_summary.py` | 滚动摘要，覆盖窗口之外的历史 |
| 语音 | `core/sapi_voice.py`、`core/speech.py` | 队列 + 后台线程调用 SAPI 朗读 |
| 互动台词 | `interaction/pet_interaction.py` | 点一下、摸一下时的随机台词 |
| 提醒 | `reminder/desktop_reminder.py` | 每日/一次性提醒（命令行版与创作台使用） |

### 数据放在哪

```
assets/characters/<角色id>/
├── oc_config.json     # 人设
├── sprite.png         # 透明立绘
├── prompt.txt         # 保存时生成的 System Prompt
├── poses/bow.png      # 姿势图（可选）
├── face/face.json     # 眼睛位置、毛色、眼线色（生成表情用）
└── expressions/       # 表情贴图 + index.json
assets/active_character.json        # 当前角色
assets/llm_config.json              # 模型配置
assets/pet_settings.json            # 朗读开关等运行时设置
memory/chat_history_<id>.json       # 聊天记录
memory/long_term_<id>.json          # 长期记忆
memory/chat_summary_<id>.json       # 对话摘要
```

---

## 桌面桌宠

- 无边框、透明、始终置顶，可拖到任意位置；宽约 150 逻辑像素（`ICON_CELL × ICON_SPAN`）
- **单击**：随机互动台词 + 表情；**双击**：聊天窗口；**右键**：菜单
- 右键菜单：聊天 / 摸摸头 / 做个表情 / 做个动作 / 表情面板 / 朗读开关 / 它的记性 / 修改人设 / 隐藏 1 分钟 / 退出
- 退出时只关闭自己启动的模型服务，不影响其他程序

### Q 弹与轻物理

窗口按二阶弹簧算出一组 `(缩放x, 缩放y, 旋转角, 绘制偏移)`，以**脚底为支点**做非等比绘制，所以落地会压扁、回弹会过冲。

- 节奏：125Hz 定时器（8ms）+ **1/120 秒固定步长**积分（不固定步长会被 Windows 调度抖动带成"掉帧感"）
- 待机浮动只改绘制偏移、不移动窗口，省掉每帧 `move()` 的合成开销
- 松手速度大于 `THROW_MIN`（420px/s）才进入抛物线飞行，否则就是想放哪放哪
- 飞行中撞墙反弹（`WALL_BOUNCE`）、落地压扁（`FLOOR_BOUNCE`），停稳后距边缘 34px 内自动贴边

### 动作

| 动作 | 说明 |
|---|---|
| 鞠躬 `bow` | 腰线以上压短加宽（`BEND_SQUASH`），脚不动，配 `poses/bow.png` 换图 |
| 蹦两下 `hop_twice` | 真实位移跳跃，落地压扁 |
| 摇头 `shake_head` | 高频小幅摆动 |
| 伸懒腰 `stretch` | 拉长变窄再回正 |
| 表情配套 | `stomp` 跺脚 / `droop` 垂头 / `startle` 惊吓 / `sway` 晃身 / `tilt` 歪头 / `nod_off` 打瞌睡 / `puff` 挺胸 |

---

## 表情系统

11 个表情不是画上去的一整张脸，而是**只覆盖五官的小贴图**：原图的眼睛一个像素都不动，只重画眉毛、嘴、腮红和符号，按 `expressions/index.json` 里的 `bbox` 和 `face` 锚点贴回脸上。

![表情总览](assets/pet_expressions_preview.png)

```
expressions/
├── index.json      # sprite_size / 每个表情的 bbox 与脸部锚点
├── happy.png  bitter.png  angry.png  sad.png  shy.png  surprised.png
├── smug.png   confused.png  sleepy.png  excited.png  pout.png
```

重新生成（需要 `face/face.json`）：

```bash
python tools/make_face_rig.py            # 先定位眼睛、取毛色
python tools/make_expressions.py         # 再生成 11 张表情贴图
python tools/test_expressions.py         # 出对比图检查
```

用法：

- 右键 →「做个表情」逐个试，或「随机一个」
- 右键 →「表情面板…」小窗口里点选（`expression_panel.py`）
- 聊天时模型输出 `<emo:happy>` 会直接换脸，动作标签配形体反应

---

## 对话系统

### 情绪标签协议

Prompt 要求模型在正文末尾追加 `<emo:happy><act:hop>`：

- 情绪 12 个，与表情表一一对应：`happy / bitter / angry / sad / shy / surprised / smug / confused / sleepy / excited / pout / neutral`
- 动作：`wag_tail / ear_twitch / hop / nod / shake_head / bow / stretch`
- 标签不会显示在界面里，流式输出时半截标签会被扣住；模型忘打标签时用关键词兜底

### 采样参数

当前 `temperature 0.72 / top_p 0.85 / top_k 30 / repeat_penalty 1.15`。7B 在 0.85 以上容易跑题和自我加设定，1.08 的复读抑制对中文短句偏弱。嫌太呆就把温度调到 0.78。

### 上下文怎么拼

```
System = 人设 prompt
       + 滚动摘要（更早的对话，≤120 字）
       + 场景示例（按这句话的类型只挑一组）
       + 长期记忆（按话题检索出的 3~6 条）
       + 最近 12 轮真实对话
```

- **历史过滤**：点击、摸头、表情触发的台词不进入上下文（否则模型会学着对"用户：[互动]"说话）
- **输出润色**：去「希望对你有所帮助」这类 AI 腔、去 markdown 残留、压重复标点、超过 4 句截到 3 句
- **保守原则**：如果一整段被误清空，直接回退原文，不会出现空回复

### 长期记忆

- 每 5 轮真实对话，后台线程让模型从最近的对话里提炼事实，只保留偏好 / 作息 / 人际关系 / 持续计划 / 稳定事实
- 检索打分 = 字符二元组重合 + 0.45×单字重合 + 0.12×新鲜度（20 天半衰期）+ 0.03×被提到次数，取前 6 条
- 手动：右键 →「它的记性」→「记住这件事…」；也可以查看、清空
- 不依赖向量库，几百条量级够用

### 主动搭话

闲置 25 分钟 + 距上次主动 90 分钟 + 当天 ≤3 次 + 没在拖拽/做动作 + 模型可用，才会开口。素材是最近 4 条长期记忆 + 摘要 + 当前时间，让模型自己组织一句话。

---

## 离线朗读

- 用 Windows 自带 SAPI（ctypes 调 COM），**不装任何第三方包**、不联网
- 后台线程 + 队列最长 3 句，连续回复时只念最新的，不会追着念
- 右键 →「朗读台词（离线语音）」开关，状态存在 `assets/pet_settings.json`

---

## 换一个 OC

代码里没有写死任何角色名，所有文案、窗口标题、单实例标识、立绘路径都由配置推导。

**1. 新建角色**：打开 `creator_panel.py` →「＋ 新建」→ 填 13 项 + 选画风/物种 → 保存

**改造已有角色的形象**（用图片辅助重新生成）：载入角色 → 改「外貌特征」→
「添加参考图…」换掉旧设定图（想保持同一角色就别清空，想实质换样子就换掉）→
「用本地模型生成」→ 生成的图点「把白底变成透明」（右上角有小头像框就勾上裁掉）→
「选择立绘图片…」选中它 → 保存。保存时会问要不要按新立绘重画表情，选「是」等约 1 分钟。
旧立绘留在 `sprite_prev.png`。

**2. 放立绘**：透明背景 PNG，命名为 `sprite.png` 放进角色目录，或在 `oc_config.json` 里写 `"sprite": "..."`。没有透明版就跑：

```bash
python tools/make_transparent.py 原图.png 输出.png
python tools/make_transparent.py 原图.png 输出.png --trim-inset   # 参考图带小头像框时
```

没有现成立绘也可以让本地模型生成，见下一节。

**3. 生成表情**（可选）：

```bash
python tools/make_face_rig.py --character 新角色
python tools/make_expressions.py --character 新角色
```

**4. 桌面快捷方式**：

```bash
python tools/make_shortcut.py          # 创作台 + 当前角色
python tools/make_shortcut.py --all    # 每个角色一个
python tools/make_shortcut.py --list / --remove
```

也可以直接双击 `create_shortcuts.bat`。图标优先用配置里的 `icon`，否则用立绘现场生成 `.ico`，并读回校验 + 刷新图标缓存。

---

## 本地生图（ComfyUI + SDXL）

创作台右上「用本地模型生成（ComfyUI）」会按当前人设拼提示词，画一张白底全身立绘。

### 参考图：可传可不传

- 点「添加参考图…」选 1~3 张（正面 / 侧面 / 细节都行），保存时复制进 `assets/characters/<id>/refs/`
- 勾上「生成时用参考图辅助」才会真的用；不勾就走纯文字生成
- 生成时走 IP-Adapter，权重默认 **0.65**。给满 1.0 会压过文字描述——换个角色也会被画成参考图里的角色
- 权重可在 `oc_config.json` 里改：`"reference_strength": 0.5`

### 画风与物种

表单最上面两行决定提示词结构，不再写死「兽人 + Q 版」：

| 选项 | 可选值 |
|---|---|
| 画风 `art_style` | `chibi` Q 版 / `anime` 二次元 / `semi_real` 半写实 |
| 物种 `species_kind` | `auto` 按设定猜 / `furry` 兽人 / `human` 人类 / `creature` 非人生物 |

选 `auto` 时会从「种族 / 外貌 / 背景」里找关键词判断，判断错了就手动指定。

### 提示词从哪来

```
取景（full body / solo / 白底）
+ 画风片段
+ 物种片段
+ 外貌（优先 appearance_en，没有就用 appearance）
+ 专属标记（markings）
```

- 中文外貌描述 CLIP 读不懂，所以留了 `appearance_en` / `markings_en` 两个可选字段，写了就用英文
- 某个角色想手调提示词：在角色目录放 `portrait_prompt_en.txt`，它只对这个角色生效（旧版是全局的，会把所有角色画成同一个人）

### 命令行

```bash
python tools/generate_portrait.py                 # 当前角色
python tools/generate_portrait.py --refs a.png,b.png
python tools/generate_portrait.py --no-reference  # 本次不用参考图
python tools/generate_portrait.py --no-ipadapter
```

输出在 `assets/oc_portraits/local_<画风>_portrait_<时间>.png`，满意就「选择立绘图片…」选中它再保存。

> 8GB 显存下 SDXL 单张约 30~60 秒；同时开着对话模型会抢显存，生图前建议先关桌宠。

---

## 工具脚本

**角色资源**

| 脚本 | 用途 |
|---|---|
| `tools/make_transparent.py` | 白底图转透明（可选去掉设定图里的小头像框） |
| `tools/prepare_pose.py` | 把新姿势图对齐到与立绘同画布、同脚底基线 |
| `tools/bake_pose.py` | 把一段形变烘焙成静态姿势图（`bow.png` 就是这么来的） |
| `tools/make_face_rig.py` | 自动找眼睛，写 `face/face.json` |
| `tools/make_expressions.py` | 生成 11 张表情贴图 + `index.json` |

**本地生图（可选）**

| 脚本 | 用途 |
|---|---|
| `tools/setup_comfyui.py` / `run_portrait.bat` | 部署 ComfyUI + SDXL，生成本地立绘（画风可选） |
| `tools/setup_ipadapter.py` | 安装 IP-Adapter，用参考图锁住角色长相 |
| `tools/generate_portrait.py`、`tools/generate_pose.py` | 按人设生成立绘（可带参考图）/ 姿势 |

**调试与预览**

| 脚本 | 用途 |
|---|---|
| `tools/render_action_gif.py bow` | 把动作渲染成 GIF，检查连贯性 |
| `tools/test_pet_actions.py`、`tools/test_pet_motion.py` | 动作/形变的分格对比图 |
| `tools/test_expressions.py` | 表情对比图 |
| `tools/test_dialogue.py`、`tools/test_desktop_stream.py` | 对话链路自测 |
| `tools/test_v4_dialogue.py` | 标签、场景示例、润色、摘要的综合自测 |
| `tools/verify_llm.py` | 检查后端是否可用 |

**维护**

| 脚本 | 用途 |
|---|---|
| `tools/make_shortcut.py`、`tools/manage_startup.py` | 快捷方式与开机自启 |
| `tools/rebuild_memory.py` | 用历史对话补跑长期记忆提炼 |
| `tools/sync_vtuber.py` | 把模型配置同步给 Open-LLM-VTuber（可选） |

---

## Live2D 路线（可选，需手工绑骨一次）

现在的表情是贴图、动作是整图变换，所以没有"顶点级"的肉感。要做到真 Live2D，需要一次人工绑骨：

1. `assets/characters/凨逸/live2d_source.psd` 是**内容互斥的 9 层**素材（尾巴 / 身体 / 双臂 / 头 / 双耳 / 双眼 / 眼皮），前层从后层挖走并补了底色，所以部件转开时露出的是毛色而不是白洞。重新生成：`python tools/make_live2d_layers.py`
2. 用 Cubism Editor（FREE 版够用）打开 PSD，按 `docs/LIVE2D_绑骨说明.md` 建变形器、加参数、导出 `.moc3`
3. 把导出的文件夹放到 `assets/characters/凨逸/live2d/`

这一步必须在图形界面里拖变形器，无法脚本代劳。不绑也能用——现在的贴图表情和整图动作就是完整可用的方案。

---

## 已经移除的功能

为了让代码只保留"现在真的在用"的部分，下面几项被删掉了（需要时可以从 git 历史里取回）：

| 功能 | 为什么移除 |
|---|---|
| 挥手 / 摇晃动作 | 单图旋转手臂在"手举在脸旁"这个姿势下，肩部接缝无法彻底消除，叠加待机晃动后更明显 |
| 眨眼（眼皮贴图 / Live2D 眨眼 demo） | 用毛色盖出来的眼皮不够自然，原画眼皮需要绑骨才能用 |
| 内部骨骼层（`core/pet_rig.py`） | 整块刚体转头，脖子和耳根只能靠补色糊过去，实际观感"很怪"，已回滚 |
| 手臂绑定层（`poses/rig/`、`stand_arm.png`） | 只服务挥手，挥手下线后成为死代码 |

---

## 目录结构

```
oc-integrated-pet/
├── core/                      # 人设、对话、情绪、形体、绘制、语音
├── memory/                    # 聊天记录、长期记忆、滚动摘要
├── interaction/               # 点击/触摸的互动台词
├── reminder/                  # 提醒
├── assets/
│   ├── characters/<id>/       # 角色库（人设 + 立绘 + 姿势 + 表情 + 脸部参数）
│   ├── oc_portraits/          # 立绘与提示词
│   ├── llm_config.json        # 模型配置
│   └── fengyi.ico             # 快捷方式图标
├── docs/
│   ├── LIVE2D_绑骨说明.md      # Cubism 逐步操作说明
│   └── CHANGELOG.md           # 改动与被移除功能的记录
├── tools/                     # 资源生成 + 调试 + 维护脚本
├── models/                    # GGUF 模型（不入库）
├── llama_runtime/             # llama.cpp 运行时（不入库）
├── comfyui/                   # ComfyUI 便携版（不入库）
├── desktop_pet.py             # 桌面悬浮窗
├── creator_panel.py           # 创作台
├── expression_panel.py        # 表情面板
├── integrated_start.py        # 命令行版
└── run_*.bat                  # 一键启动
```

---

## 本机环境（Windows / RTX 5050 Laptop 8GB）

| 项目 | 位置 |
|---|---|
| 对话模型 | `models/Qwen2.5-7B-Instruct-Q4_K_M.gguf`（4.68GB） |
| 推理运行时 | `llama_runtime/llama-server.exe`（llama.cpp Vulkan x64） |
| 服务端口 | `127.0.0.1:8090`（避开 Steam 占用的 8080） |
| 本地生图 | `comfyui/ComfyUI_windows_portable` + `sd_xl_base_1.0.safetensors` |

8GB 显存同时跑对话和 SDXL 会吃紧，生图前建议先关掉桌宠。

## 开源项目

- [llama.cpp](https://github.com/ggml-org/llama.cpp) — 本地推理
- [Qwen2.5](https://huggingface.co/Qwen) — 中文对话模型
- [Ollama](https://github.com/ollama/ollama) — 可选后端
- [Open-LLM-VTuber](https://github.com/Open-LLM-VTuber/Open-LLM-VTuber) — 早期架构参考
