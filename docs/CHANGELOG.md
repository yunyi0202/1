# 改动记录

这个项目从 GitHub 搬到本地之后，做了几轮较大的改造。下面按主题记录「加了什么、为什么加、后来删了什么」，方便以后回看某段代码是怎么来的。

---

## 2026-11-26 整理：删除废弃实现

目标：仓库里只留「现在真的在跑」的代码和资源。

### 删除的代码

| 文件 / 模块 | 原因 |
|---|---|
| `core/pet_rig.py`、`tools/preview_rig.py`、`tools/make_rig_gif.py` | 自研骨骼层：把 9 层部件当刚体驱动。整块转头做不出透视，脖子和耳根只能靠补色，实际观感"很怪"，已回滚 |
| `core/pet_motion.py` 的 `_wave` / `_wobble` / `pose_swing` / `has_pose` / `Frame.arm` | 只服务挥手与摇晃 |
| 眨眼链路：`BLINK_*` 常量、`_update_blink`、`Frame.blink`、`pet_render.draw_eyelids`、`face_lids.png` | 用毛色盖出来的眼皮不自然；原画眼皮要绑骨才有意义 |
| 手臂交接层：`desktop_pet` 的 `stand_arm` / `stand_body` / `_draw_arm` / `_handoff_progress`、`pose_swing` | 挥手收尾的"手臂放下"专用，挥手下线后成为死代码 |
| `core/oc_profile.find_rigs` | 读 `poses/rig/*.json` 的肢体绑定，同上 |
| `tools/test_blink.py`、`tools/make_blink_gif.py`、`tools/test_pose_rig.py`、`tools/make_pose_rig.py`、`tools/make_stand_arm.py` | 上述功能的验证/生成脚本 |
| `tools/live2d_blink_demo.py`、`tools/download_live2d_model.py`、`tools/make_live2d_source_psd.py` | moc3 渲染验证与旧版 4 层 PSD（已被 `make_live2d_layers.py` 的 9 层方案取代） |

### 删除的资源

- `_tmp_l2d/`：Live2D 排查用的临时脚本与截图
- `assets/_blink_*.png`、`_eyes_probe.png`、`_face_check.png`：眨眼调试图
- `assets/pet_wave_*.gif`、`pet_wave_frames.png`、`pet_wobble_preview.gif`：挥手/摇晃演示
- `assets/pet_*_preview.gif`（bow / hop_twice / shake_head / stretch）、`pet_action_*.png`、`pet_pose_sheet.png`、`pet_all_actions_final.png`：动作对比中间产物，可用 `tools/render_action_gif.py` 重新生成
- `assets/characters/凨逸/poses/wave.png`、`poses/rig/`、`poses/rig_backup_prefill/`、`poses/_sources/`：挥手姿势与切图中间产物
- `assets/live2d/`（官方样例模型 Haru / Mark）：只用于验证 moc3 渲染
- `assets/oc_portraits/fengyi_ipadapter_sample.png`、`fengyi_local_chibi.png`：生成过程样张

### 统一与修正

- 折腰参数（`WAIST_POS` / `BEND_SQUASH` / `BEND_WIDEN`）改为只定义在 `core/pet_render.py`，桌面端与离屏预览共用一份，之前两边数值不一致（0.58/0.40/0.10 与 0.46/0.58/0.00），预览 GIF 和真实效果对不上
- `pet_render.draw_layer` 的签名统一为 `(painter, pixmap, bend)`，与 `desktop_pet._draw_layer` 一致，不再有 `(body, arm, rig)` 三层元组
- `.gitignore` 补齐生成物、个人数据与运行时状态（见下）
- README 重写为"当前状态"文档，被移除的功能集中记在「已经移除的功能」一节

---

## 表情系统（11 个）

- 起点是"点一下就换个表情 + 播个动作 + 说句话"，不要求动作连贯
- 关键决定：**不碰原图的眼睛**。最早用毛色画眼皮盖眼球，出现直角色块，被否掉；改成只重画眉毛、嘴、腮红、符号
- 嘴部：先按颜色抠出原嘴形状做闭运算，擦掉原嘴，再把原嘴像素变形（翻转/缩放/偏移）贴回，配合锥形笔触的线条，避免"贴纸感"
- 踩过的坑：`paste` 到透明画布会预乘 RGB 让羽化边发暗（獠牙状尖角），改用 `putalpha` + `alpha_composite`；抠嘴范围不够会漏嘴角钩
- 脸上符号（问号、汗滴、怒气、星星、Zzz 等）定位在"两耳之间的额头顶点"上方，早期算错落在耳朵上像耳钉
- 结果：开心 / 苦笑 / 生气 / 难过 / 害羞 / 惊讶 / 得意 / 困惑 / 困倦 / 兴奋 / 委屈，配 `expression_panel.py` 面板自选

## 对话质量（v4）

| 项 | 改动 |
|---|---|
| 采样参数 | `0.85/0.9/1.08` → `0.72/0.85/1.15`（温度、top_p、复读抑制） |
| 历史过滤 | 点击/摸头/表情的 `[互动]` 台词不再进入上下文 |
| 输出润色 | `core/reply_polish.py`：去 AI 腔、去 markdown、压标点、超长截断，误删则回退原文 |
| 标签对齐 | 情绪白名单补齐到 12 个，与 11 张表情一一对应；补上 `wag_tail` / `ear_twitch` / `nod` 三个缺失动作；`react()` 真的会换脸 |
| 场景示例 | `core/scene_examples.py`：七类场景，按关键词只注入一组 |
| 长对话摘要 | `memory/chat_summary.py`：每 8 轮合并一次，≤120 字，窗口从 8 轮扩到 12 轮 |
| 主动搭话 | `ProactiveWorker`：闲置 25 分钟 + 间隔 90 分钟 + 每天 ≤3 次 |

## 记忆

- `memory/long_term.py`：事实提炼 + 检索打分（二元组 + 0.45×单字 + 新鲜度 + 提及次数）
- 曾经的 bug：提炼时喂的是"最近 10 条历史"，其中九成是互动台词，模型正确地判定"无可提取"，导致 22 轮真实对话 0 条记忆。改为只取真实对话后恢复
- 提炼 prompt 加了 few-shot 示例后，噪音（"用户有点冷""角色没有特别的人"）明显减少

## 物理与交互

- 轻物理：松手速度 > 420px/s 进入抛物线，撞墙反弹、落地压扁、停稳后贴边吸附
- 修过"抛到最高点就停住"（速度≈0 时判停）和"飞上屏幕顶部"两个问题
- 待机只保留 Q 弹：不晃动、不歪头、不眨眼（按需求关闭）

## 离线语音

- `core/sapi_voice.py` 直调 `SAPI.SpVoice`，零依赖
- 踩坑：`ctypes.oledll` 会截断 `SysAllocString` 指针，改 `WinDLL` + `restype=c_void_p`；`DISPPARAMS.rgvarg` 需 `cast(byref(arg), POINTER(VARIANT))`
- `core/speech.py`：队列最长 3 句、后台线程，开关存 `assets/pet_settings.json`

## Live2D

- 早期 PSD 只有 4 层，且底层是完整立绘，导入 Cubism 会重影，等于不可用
- 重做为 9 层互斥素材：前层从后层挖走、底层补色，重合成色差 0.04/255，6 组变形压力测试不露白洞
- 说明书 `docs/LIVE2D_绑骨说明.md`：变形器层级、8 个参数、眨眼、导出的逐步操作
- 未完成：`.moc3` 需要在 Cubism 里手工拖变形器，尚未产出

---

## 2026-11-27 生图：支持上传参考图，去掉「只能是兽人」

### 加的能力

- 创作台新增「添加参考图…（最多 3 张）」+「生成时用参考图辅助」勾选；保存时复制进
  `assets/characters/<id>/refs/`，配置写 `references`（旧的单张 `reference` 仍兼容）
- 多张参考图串成 IP-Adapter 链，权重按张数开方均分
- 参考图权重从写死的 1.0 改成可配 `reference_strength`，默认 0.65。
  实测 1.0 会把文字描述完全压掉：给一个人类角色的设定，出来的是参考图里那只兽人
- 画风 `art_style`（chibi / anime / semi_real）与物种 `species_kind`
  （auto / furry / human / creature）进了创作台表单，按选择拼提示词与负面词

### 修掉的写死

| 位置 | 原状 | 现状 |
|---|---|---|
| `build_portrait_prompt` | 写死 `furry character, anthro`，还把「左手背月亮、右手背星星」焊在通用函数里 | 取景 + 画风 + 物种 + 外貌 + `markings` 拼装 |
| `NEGATIVE_PROMPT` | 写死禁止 `human / human face / anime girl / armor` | 按物种生成：兽人禁人脸，人类禁兽耳兽尾，非人生物只压畸形 |
| `read_positive_prompt` | 优先读全局 `portrait_prompt_en.txt`（只属于凨逸） | 只认角色目录里的同名文件，否则按人设现拼 |
| 中文外貌直接进提示词 | CLIP 读不懂 | 支持 `appearance_en` / `markings_en`，有就用英文 |
| 出图后缀写死 `cute chibi mascot` | 半写实也被加成 Q 版 | 按画风给不同后缀 |

### 顺带修的 bug

- `normalize_config` 用 `if value` 过滤可选字段，导致 `use_reference: False` 被丢掉，
  勾掉了参考图照样会用
- 起 ComfyUI 时读子进程输出用 utf-8 解码 GBK 内容，抛 `UnicodeDecodeError`
- 立绘取景不稳定：把 `full body / solo / white background` 提到提示词最前面，
  负面词补 `upper body / multiple views / reference sheet`，实测从「三人三视图」收敛到单人全身

### 实测

同一个模型（SDXL base）、同一台机器（8GB）：

- 人类 / 二次元：黑发校服少年，单人全身，浅白背景 ✅
- 兽人 / Q 版 + 参考图 0.65：蓝毛白腹、金色眼睛、手臂星星，与参考角色一致 ✅
- 兽人 / 二次元 + 参考图 1.0（旧默认）：被参考图完全覆盖 ❌ → 已降权

### 还没解决

SDXL base 对「纯白背景」和「严格全身」只能做到七八成，偶尔仍会给灰底或压到膝盖。
要稳定出图需要换底模（二次元或兽人微调的 SDXL），或对同一角色训 LoRA。

---

## 2026-11-27 换形象：改造已有角色的立绘

### 为什么需要

换立绘不只是「换张图」：`expressions/` 里的 11 张五官贴图和 `face/face.json` 的
眼睛坐标都是按**旧立绘**算出来的。运行时会按立绘宽度整体缩放，但脸的绝对位置、
比例、五官间距全变了，贴上去眉毛和嘴就飘。旧流程保存后直接重启桌宠，表情必然错位。

### 改了什么（`creator_panel.py`）

- 保存时若换了立绘：旧图先备份成 `sprite_prev.png`（不满意可退回）
- 换图后弹窗询问是否按新立绘重画 11 张表情；确认后后台跑
  `make_face_rig.py`（重新定位眼睛）→ `make_expressions.py`（算嘴/眉/腮红/符号坐标），
  完成后重启桌宠
- 重画前把 `face/`、`expressions/` 整份复制到 `_face_prev/`，中途失败还能取回
- 新增「按当前立绘重画表情」按钮，随时可补救（比如当时选了「稍后」）
- 「把白底变成透明」加勾选「生成图里带小头像框，抠底时裁掉」，对应
  `make_transparent.py --trim-inset`。AI 生成的立绘经常在右上角画一个原图缩略框，
  不裁掉的话桌面上会多出一个迷你角色

### 实测

拿一张 AI 生成的 Q 版立绘（956×974，与原生 739×974 不同比例）当新形象：

- `make_face_rig` 定位到两只眼睛，绿圈套准
- `make_expressions` 重画 11 张，眉毛/嘴/腮红/符号全部落在脸上
- 备份得到 14 个文件

### 注意

参考图仍指向旧设定图时，IP-Adapter 会把形象往旧样子拉（这正是「保持同一角色」需要的行为）。
如果是要**实质换形象**，得先「清空参考图」或换成新形象的参考图，再配合改「外貌特征」。
