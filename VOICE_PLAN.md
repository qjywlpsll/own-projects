# ORION 实时语音对话方案（豆包式全双工）· 技术选型与实施计划

> 2027-01-01 · 状态：**已实现 v1（见 §10）**：用户选择「② 语音输入 + 浏览器语音播报（半双工）」；本地 sherpa-onnx VAD+ASR+标点 + DeepSeek 主控 + 浏览器 speechSynthesis。§0–§8 的全双工云方案保留作为升级选项。
> 需求：像豆包 App 的「打电话」——打开后一直挂着、随时开口、可以打断，**不是按住说话**；一个按钮「闭麦/开麦」、一个「结束通话」；语音对话照常调用 ORION 工具、切换右侧面板。

## 0. 结论先说

1. **能做，复杂度中高**：不是"加个麦克风按钮"那么简单。要做到"一直挂着 + 随时打断 + 工具联动"，核心是 **全双工（边听边说）+ 流式音频 + 回声消除 + 工具桥**。
2. **最快、最像豆包的路**：接 **豆包实时语音模型 3.0（Seeduplex）** 或同门 **Doubao-Seed-Realtime-1.0** 的端到端实时语音 API（WebSocket，支持 Function Calling、打断、动态判停）；ORION 后端做 WS 中继 + 工具桥，前端做通话浮层。**MVP 4–6 个工作日**可演示；需开通火山引擎豆包语音服务并产生费用（约 0.2 元/分钟起，或按 token）。
3. **必须保留 DeepSeek 主控 / 数据不出内网**：用开源管线 **Pipecat 或 LiveKit Agents + FunASR/SenseVoice + DeepSeek + CosyVoice 3**。中文识别/合成效果很好，但**轮次判断与打断自然度不如 Seeduplex**，开发量约是云方案的 3–5 倍（MVP 1–2 周，稳定 3–4 周）。
4. **开源有没有现成的？** 有成熟的开源框架（Pipecat、LiveKit、TEN Framework）和开源模型（FunASR、CosyVoice、Silero VAD、Step-Audio 2 mini、Qwen3-Omni、AmphionLive 等），也有开源参考项目（Open-LLM-VTuber、小智 esp32）。但**没有一个"装上就等于豆包 App"的开箱即用开源项目**；需要拼装和调优。
5. **本机 RTX 3060 6GB 跑不了好的端到端语音大模型**：可以跑流式 ASR（SenseVoice/FunASR）和 0.5B 量级 TTS（CosyVoice 2/3），但端到端全双工开源模型（如 AmphionLive 1.7B–9B，官方部署数据是在 A100 80GB 上测的）不适合这台机器。**建议云实时语音做"耳朵和嘴"，DeepSeek / ORION 工具继续做"脑子与手"（见 §3 说明）**。

---

## 1. 你要的交互，拆成技术点

| 你的要求 | 技术上对应 | 谁来做 |
|---|---|---|
| 打开后一直挂着，随时能说 | 长连接 WebRTC/WebSocket + 持续上行麦克风音频流（16k PCM，20ms/包） | 前端 AudioWorklet + 后端中继 |
| 像豆包一样自然接话 | 动态判停（end-of-turn）、VAD、抗干扰 | 云实时模型（Seeduplex）或开源 VAD+TurnDetector |
| 可以随时打断 | 全双工 barge-in：模型侧停止输出 + 前端清空播放缓冲 | Seeduplex 原生支持；开源方案需自己调 |
| 点一下闭麦/开麦 | 停止/恢复上行；上游要求发静音事件（`input_audio_mute.commit` / `input_audio_unmute.commit`）保活 | 后端 + 前端 |
| 不戴耳机也不误听自己 | 回声消除 AEC（Chrome `getUserMedia({echoCancellation:true})` 自带）+ 降噪 | 浏览器；建议耳机 |
| 语音里查客户/约面/Offer，右边切面板 | 云模型的 Function Calling → 后端执行 ORION 现有 13 个工具 → 推 `panel` 给前端 | 后端工具桥（复用 `capabilities.py`） |
| 聊完能回看 | ASR 文本 + 助手文本写入 `ai_conversation` / `ai_message` | 后端 |

## 2. 推荐的总体架构（云实时语音 + ORION 工具桥）

```
浏览器（AI 主控台）
  ├─「语音通话」按钮 → 通话浮层：小猎户呼吸动效、实时字幕、计时、[闭麦/开麦]、[结束]
  ├─ getUserMedia(echoCancellation, noiseSuppression, autoGainControl)
  │      → AudioWorklet 降采样 16kHz / PCM16 / 20ms 帧 → WSS 上行
  ├─ 下行音频（Ogg Opus 或 PCM）→ Web Audio 播放队列
  │      用户抢话 / 模型被打断 → 立即清空播放队列
  │
  └── WSS /api/ai/voice/ws?ticket=<一次性票据> ─────────────────────────┐
                                                                        ▼
ORION 后端（FastAPI · WebSocket 中继，Key 永不下发浏览器）
  ├─ 鉴权：登录态换一次性 voice ticket（60s 过期，绑定 user_id）
  ├─ 上游：豆包实时语音模型（Seeduplex / SeedRealtime）WebSocket
  │        session.create：instructions=猎户座客户视角规则；tools=ORION 13 个工具；
  │        音色/热词（客户名、岗位名、薪资术语）/输出格式
  ├─ 音频：input_audio_buffer.append（20ms/640B，按实时节奏发）
  │        response.output_audio.delta → 浏览器；response.cancel → 浏览器清队列
  ├─ 工具桥：response.function_call_arguments.done → capabilities.execute_capability(DB)
  │        → conversation.item.create(role=tool, call_id 原样回传)
  │        → 工具结果里的 panel / actions 通过同一 WS 推给前端 → aiRenderRight() 切面板
  ├─ 闭麦：input_audio_mute.commit / unmute.commit
  └─ 落库：用户转写 + 助手文本 → ai_conversation / ai_message（标 source=voice）
```

**为什么后端做中继而不是浏览器直连？**
1. API Key / Access Token 不能放前端；浏览器 WebSocket 不能自定义鉴权 header，需要后端代理。
2. 工具（查库、写库）必须在后端执行，和文字主控共用 `capabilities.py`，保证"语音和文字是同一套能力与边界"。
3. 所有厂商协议（火山、阿里）事件格式相近（Realtime 事件语义），后端封装成一层 `voice_provider` 适配后，前端只认 ORION 自己的事件（audio / caption / panel / state / error）。以后换 Qwen 或开源管线，只换 provider。

**关于"脑子"**：Seeduplex 是端到端语音模型（自带推理大脑），Function Calling 只是它调用我们给的本地函数。也就是说**语音通话的"说话与理解"由豆包模型完成，工具执行与数据仍是 ORION 自己的**。如果"必须 DeepSeek 主控"，请走 §4 的开源管线。

## 3. 方案对比（2027-01 现况）

| 方案 | 体验 / 效果 | 开发量 | 成本 | 前提 | DeepSeek 主控 |
|---|---|---|---|---|---|
| **A. 豆包实时语音 3.0（Seeduplex）/ Doubao-Seed-Realtime-1.0** | **最接近豆包 App**：原生全双工、边听边说、抗干扰、动态判停、可打断；官方称判停延迟较半双工降约 250ms、抢话比例降 40%、打断响应快约 300ms、误回复/误打断减半（官方口径） | 最低–中（4–6 人日可演示） | 豆包实时语音大模型按 token：文本输入 10 元/百万 token、音频输入 80 元/百万 token、音频输出 300 元/百万 token；**Doubao-Seed-Realtime-1.0 按分钟 0.2 元/分钟（语音）/0.4 元/分钟（视频）**，资源包 0.18–0.196 元/分钟 | 火山引擎实名账号 + 豆包语音控制台开通端到端实时语音（Seeduplex 公开报道为邀测），取 APP ID / Access Token；本机已有火山引擎/ARK 账号配置 | 否（模型自带大脑，工具仍是我们的） |
| **B. 阿里云百炼 Qwen3.8-Omni-Flash-Realtime** | 单 WebSocket"听说一体"，流式输入输出、毫秒级打断、工具调用；阿里云开发者文章称端到端首音频 1.37s、每轮成本低至 0.0025 元（文章口径，需实测） | 低–中（与 A 相近） | 华北2：文本/图/视频输入 1.5、音频输入 6、文本输出 4.5、音频输出 12（元/百万 token）；**100 万 token 免费额度（90 天）** | 阿里云百炼（DashScope）账号 + API Key | 否 |
| **C. 开源管线（Pipecat / LiveKit Agents + FunASR/SenseVoice + CosyVoice 3 + Silero VAD/TurnDetector → DeepSeek）** | 中文 ASR/TTS 质量好（CosyVoice 3 流式首包可低至 ~150ms）；安静环境 + 耳机下"能用、自然度不错"；**打断/抗噪/判停不如 Seeduplex**；工具调用多轮时延迟 2–5s | 高（MVP 1–2 周，稳定 3–4 周） | 自有 GPU 或云 ASR/TTS；DeepSeek 现成；无按分钟平台费 | 开源：Pipecat（BSD-2）/ LiveKit Agents / TEN Framework；DeepSeek 两者都有官方或社区插件 | **是** |
| **D. 全本地开源端到端语音模型（Step-Audio 2 mini / Qwen3-Omni / AmphionLive）** | 研究前沿（AmphionLive 80ms 帧全双工、可打断、1.7B/4B/9B）；效果需自测；本机 6GB 显存不够 | 高 | 硬件要求高（官方部署数据在 A100 80GB 上测） | 更强 GPU | 否（自带大脑） |

**价格依据（2027-01-01 查，具体以官网为准）**
- 火山引擎豆包语音 · 端到端实时语音协议（Seeduplex，WebSocket、Function Calling、闭麦事件）：https://docs.volcengine.com/docs/doubao-voice/access-must-read?lang=zh
- 火山引擎豆包语音 · 模型价格：https://docs.volcengine.com/docs/doubao-voice/billing-instructions?lang=zh
- 字节跳动 Seed · Seeduplex 发布博客（全双工/判停/打断数据）：https://seed.bytedance.com/zh/blog/introducing-seed-full-duplex-speech-llm-attentive-listening-robust-interference-suppression-enabling-more-natural-interaction
- 阿里云百炼 · Qwen-Omni-Realtime WebSocket 接入（含 Function Calling 流程）：https://www.alibabacloud.com/help/en/model-studio/omni-realtime-websocket-access
- 阿里云百炼 · 模型价格：https://help.aliyun.com/zh/model-studio/billing-for-model-studio
- 阿里云开发者文章 · 实时语音在百炼能力栈里的位置：https://developer.aliyun.com/article/1772614
- LiveKit Agents · Turn Detector v1.1：https://livekit.com/blog/turn-detector-v1-1 ；DeepSeek 插件：https://docs.livekit.io/agents/models/llm/deepseek.md
- Pipecat 介绍（BSD-2）：https://docs.pipecat.ai/pipecat/get-started/introduction.md ；DeepSeek 服务：https://docs.pipecat.ai/api-reference/server/services/llm/deepseek
- AmphionLive（开源全双工语音 Agent）：https://github.com/AmphionTeam/AmphionLive
- CosyVoice 3 流式说明：https://cosyvoice.org/cosyvoice-3

## 4. 如果走开源管线（C），具体怎么拼

| 环节 | 推荐组件 | 说明 |
|---|---|---|
| 媒体传输/编排 | **LiveKit Agents**（WebRTC，自托管 LiveKit server）或 **Pipecat**（SmallWebRTC/WS，纯 Python，BSD-2） | 两者都有 VAD、打断、轮次管理；LiveKit 媒体层更稳、带 Turn Detector v1.1 与 DeepSeek 插件；Pipecat 更轻、更容易嵌进 FastAPI |
| VAD / 判停 | Silero VAD（+ LiveKit TurnDetector / 语义判停） | 决定"用户说完了没、是否抢话" |
| ASR | FunASR / SenseVoice（流式）或云端流式识别 | 中文识别强；本机 3060 可跑 |
| 主控 LLM | DeepSeek（现有 key，流式 + 工具调用） | 已实测短提示词首 token 0.2–0.44s；工具循环是额外耗时 |
| TTS | CosyVoice 3 / CosyVoice 2（本地 3060，0.5B 量级）或云端 TTS | 中文自然、可克隆音色；流式首包低延迟 |
| 回声消除 | 浏览器 `echoCancellation:true` + 建议耳机 | 否则 TTS 会被麦克风听回去导致自打断 |

注意：开源管线是"把 ASR→LLM→TTS 串成流水线"，**每一环都很快 ≠ 整体像豆包**；难的是断句、抢话、抗噪与延迟调优，这部分 Seeduplex 是模型级能力。

**已有开源参考项目（不是直接可用）**
- Open-LLM-VTuber：本地语音对话 + 语音打断 + Live2D，桌面伴侣形态（https://github.com/Open-LLM-VTuber/Open-LLM-VTuber）
- 小智 AI（xiaozhi-esp32）：ESP32 硬件语音助手 + 服务端，MIT（https://github.com/78/xiaozhi-esp32）
- homestream/voice：自托管 LiveKit + SenseVoice STT + CosyVoice2 TTS 的参考栈（https://github.com/Ninefoldatwill/homestream/tree/main/voice）

## 5. 推荐实施计划（先 A，后决定是否 B）

> 架构上把"语音引擎"做成可替换 provider；**前端通话体验、后端中继、工具桥、落库先做一套**，换引擎只改 provider。

| 阶段 | 内容 | 产出 | 预计 |
|---|---|---|---|
| 0. 开通与连通验证 | 火山引擎豆包语音控制台开通端到端实时语音，取 APP ID / Access Token（**只放 `.env`**）；脚本验证 WS：16k PCM 上行、收音频、Function Calling、mute/unmute、打断 | 连通性记录（脚本不提交） | 0.5 天 + 审批等待 |
| 1. 后端语音中继 | `/api/ai/voice/ticket`（一次性票据）+ `/api/ai/voice/ws`；上游 WS；事件归一化（audio/caption/panel/state/error）；断线/异常处理 | `backend/ai/voice/*.py` | 1–1.5 天 |
| 2. 工具桥 + 面板 | 复用 `CAPABILITIES`（13 个工具）转实时 tools；function call → `execute_capability` → role=tool 回传；工具结果 `panel`/`actions` 推前端；对话写入 `ai_message`（source=voice） | 工具桥 + 面板联动 | 1–1.5 天 |
| 3. 前端通话浮层 | 「语音通话」按钮 → 浮层：小猎户呼吸、实时字幕、通话时长、**[闭麦/开麦]**、**[结束]**；AudioWorklet 16k PCM16 20ms 帧；播放队列；打断清空；回声消除参数；权限/错误提示 | `index.html` | 1.5–2 天 |
| 4. 验收与调优 | 见 §6；真实麦克风实测（用户参与）、10–30 分钟稳定性、噪声环境、面板联动、历史恢复 | 验收记录 + 截图 | 1–2 天 |
| **合计** | | | **4–6 个工作日可演示；再 2–4 天打磨稳** |

如果 PoC 后决定用 C（开源管线）：把 provider 换成 Pipecat/LiveKit 方案，前端/工具桥/落库/UI 沿用；预计追加 **1–2 周**。

## 6. 验收标准（建议）

1. 打开通话后**不按键**可连续多轮对话；静默 30 秒不挂断（可设空闲上限）。
2. 点「闭麦」立即停止上行并提示"已闭麦"；再点恢复；闭麦期间模型不会误响应。
3. 模型说话时用户开口，**播放立即停止**（目标 ≤500ms，以实测为准）并转入聆听。
4. 首音延迟（用户说完 → 听到第一声）**p50 ≤ 1.5s**（以实测为准，记录 p50/p90）。
5. 语音问「给成都云栈科技推荐的候选人有多少约面了」→ 回答正确 + 右侧面板切到**约面**；问「已经发 offer 的有几个」→ 切到 **Offer**；工具调用仍只读、边界同文字模式。
6. 通话转写写入对话历史（刷新/重进可看）；文字与语音可切换。
7. 密钥只在后端；前端拿一次性票据；未配置语音 Key 时按钮给出友好提示，不影响文字功能。
8. 网络断开/上游错误有提示并可重连；不会无限计费（单次上限/空闲结束）。

## 7. 风险与边界（要说清楚）

- **账号与费用**：Seeduplex API 需火山引擎豆包语音控制台开通（公开报道为邀测）；Doubao-Seed-Realtime-1.0 按 0.2 元/分钟计费（语音通话），按 token 的 Seeduplex 计价见官网。按 0.2 元/分钟算约 12 元/小时，建议先设预算/时长上限。闭麦是否停计费以控制台计费规则为准。
- **隐私**：语音与对话内容会发到云厂商；工具结果（客户/候选人数据）会作为上下文返回。若数据绝不能出内网 → 只能走开源本地方案（效果/成本 trade-off）。
- **网络**：浏览器麦克风只在安全上下文可用（`localhost` 或 HTTPS）；局域网/他机访问需要 HTTPS/WSS。
- **回声**：外放时自己的 TTS 可能被麦克风收回去；Chrome 回声消除 + 建议耳机；噪声环境请实测。
- **效果预期**：Seeduplex 官方也承认与真人对话仍有差距；开源管线在安静办公室 + 耳机下可用，嘈杂环境明显逊色。
- **边界不变**：语音仍是"主控 AI 的口条"——现有只读工具可查、可切面板，写操作仍未接入；不能发微信/邮件。

## 8. 需要你拍板

1. **走哪条路线？** 我的推荐：**A 豆包实时语音（Seeduplex / SeedRealtime）**——效果最接近豆包、最快落地；若暂时无法开通，用 **B 阿里 Qwen-Omni-Realtime**（100 万 token 免费额度）先跑通同一套中继/前端/工具桥。必须 DeepSeek 主控才选 C。
2. **账号**：你机器上已有火山引擎 / ARK 的登录配置（`.arkcli` 里有火山引擎账号）。豆包语音控制台需要单独开通并取 APP ID / Access Token（不是 DeepSeek key，也不是 ARK key），这个需要你登录火山引擎控制台点开通/申请；拿到后**直接写进项目 `.env`**（不要把 key 发在聊天里、也不要提交）。
3. **能接受语音通话的"大脑"是豆包（而非 DeepSeek）吗？** 工具、数据、权限仍是 ORION 自己的；只是语音对话的理解/表达由豆包实时模型完成。如果不能接受 → 走开源管线 C（慢、自然度略逊，但 DeepSeek 主控）。

---

## 9. 追加：成本优先路线——「语音转文字（ASR）→ DeepSeek 主控」+ 可选语音播报

> 2027-01-01 追加（回答用户："豆包语音收费好像有点贵啊，搞个语音转文字的那种好弄吗"；用户选择"必须 DeepSeek 主控"、"云账号都没有/不确定"）。
> **结论：好弄得多，且语音部分可以 0 元/月（本地开源 ASR，不调用任何云语音 API，不需要任何云账号）。**

### 9.1 这条路线能做到什么

- 点「语音输入」开始：麦克风**常开（一直挂着）**，不用按住说话；VAD 自动判断你开始说话/说完了；说完自动把识别出的文字发进**现有对话** → **DeepSeek 主控**（现有 `/api/ai/chat`，13 个底座工具、右侧动态面板、客户视角、简历隔离与边界全部原样保留）。
- 再点一下 = **闭麦**（停止采集/上送并清空缓冲）；界面有"聆听中 / 识别中 / 已闭麦"状态与实时字幕。
- 可选加**语音播报（TTS）**：先做浏览器内置 `speechSynthesis`（免费中文系统音色），升级可选本地 CosyVoice（更自然）；加了播报就是"语音对话（半双工）"。
- 与豆包实时语音的差距（要说清楚）：**不是原生全双工**（不能真正"边听边说"）；打断靠"检测到用户开口 → 立即停止播报"实现，自然度/抗噪/判停细腻度不如 Seeduplex；识别与回复是"一段一段"的，不是豆包那种无缝聊天。但"一直挂着 + 不用按键 + 闭麦 + 语音进文字出"完全能做到，且 **DeepSeek 主控不变、成本≈0、数据不出本机**。

### 9.2 推荐技术方案

```
浏览器：getUserMedia(echoCancellation, noiseSuppression) + AudioWorklet 采集
  → 语音活动检测 VAD（浏览器端 Silero VAD @ricky0123/vad-web 本地 ONNX 跑，免费；或后端 VAD）
  → 检测到"说完"（静音 ~0.6s）→ 把这段 16k 音频送后端
        ▼ HTTP / WebSocket
后端：本地开源 ASR（sherpa-onnx，CPU 即可；模型放本地，如 SenseVoice / Paraformer 中文模型）
  → 识别文本 → 现有 /api/ai/chat（DeepSeek 主控 + 工具 + panel）
  → 文字回显到对话；可选 TTS 播报
```

- **方案 A（最省事，推荐）**：浏览器 Silero VAD（@ricky0123/vad-web）自动断句 + 后端 **sherpa-onnx**（SenseVoice / Paraformer 中文模型）逐段识别。无需 GPU、无需云账号、无需 token；一句识别约 0.2–1s。
- **方案 B（更贴近"实时"）**：sherpa-onnx **流式**中文模型（Zipformer-zh / Paraformer-streaming）经 WebSocket 边听边出字；体验更接近"边听边出字幕"，复杂度略高。
- **不推荐把 Chrome Web Speech API 当唯一方案**：Chrome 的 `webkitSpeechRecognition` 依赖 Google 服务，国内不可用/不稳定；Edge 可能可用但不保证；可做可选兜底。

**本机核实（2027-01-01）**
- `.venv` Python 3.14.3；`torch 2.16.0+cpu`（CUDA 不可用——不影响 CPU 流式 ASR）；目前未装任何 ASR 库。
- `sherpa-onnx 2.0.4` 有 **cp314 win_amd64 wheel**（已确认可下载，2.8MB），纯 CPU 可跑。
- `modelscope.cn` / `github.com` / `pypi.org` 均可访问（2026-12-08 的 hosts 拦截问题今天已不复现——今天访问 GitHub 都返回 200），模型/依赖可下载到本地。
- **不需要任何云账号、不花钱**。语音数据只在本机；DeepSeek 文本调用与现在文字聊天完全一致。

### 9.3 语音播报（可选，第二阶段）

- 最省：浏览器 `speechSynthesis`（Windows 自带中文语音；0 成本、0 后端；可逐句播报）。
- 更好：本地 CosyVoice 2/3（0.5B 量级；更自然、可克隆音色；需要装模型与 torch，Python 3.14 兼容需试；本机 RTX 3060 6GB 后续可考虑装 CUDA 版 torch 加速）。
- 打断：播报时 VAD 检测到用户开口 → `speechSynthesis.cancel()` / 清空音频队列 → 回到聆听。属于**半双工式打断**，不是 Seeduplex 原生全双工。

### 9.4 成本对比

| 方案 | 语音相关费用 | 账号 / 前提 | 效果 |
|---|---|---|---|
| **本地 ASR（sherpa-onnx / SenseVoice / FunASR）** | **0 元**（CPU 电费） | 不需要任何账号 | 中文识别准确率高，逐句 0.2–1s；回复由 DeepSeek 文字主控生成 |
| 本地 ASR + 浏览器 TTS 播报 | 0 元 | 不需要 | 可以语音问答；系统音色一般 |
| 本地 ASR + CosyVoice 播报 | 0 元（本地 GPU/CPU） | 需装模型 | 播报更自然；占显存；兼容性需试 |
| 豆包实时语音 Seeduplex / Seed-Realtime | 按 token（音频输出 300 元/百万 token 等）或约 0.2 元/分钟起 | 火山引擎 + 豆包语音控制台开通、可能邀测 | 最像豆包，原生全双工、可随时打断 |
| 阿里 Qwen3.8-Omni-Flash-Realtime | 1.5–12 元/百万 token，100 万 token 免费额度 | 阿里云百炼账号 | 第一梯队，需实测 |

### 9.5 实施顺序（若选这条路）

| 阶段 | 内容 | 预计 |
|---|---|---|
| 1. 语音输入常开 + 闭麦 | 前端采集 + 浏览器 VAD 自动断句；后端 sherpa-onnx 本地 ASR；识别文字自动发送进现有对话；聆听/识别中/闭麦状态与实时字幕；回声消除参数 | 1–2 天 |
| 2. 打磨 | 断句灵敏度与最短时长、标点、无麦克风/无权限提示、静音过滤、连续多轮、错误提示 | +0.5–1 天 |
| 3. 可选：语音播报 | 浏览器 speechSynthesis 逐句播报 + 用户开口打断（cancel） | +0.5–1 天 |
| 4. 可选升级 | 本地 CosyVoice 音色；或日后接豆包/Qwen 实时语音全双工（§2–§4，前端/工具桥可复用） | 另议 |

**MVP（仅语音输入）：约 1–2 个工作日；语音输入 + 浏览器播报：约 2–3 个工作日。**

### 9.6 验收标准（语音输入版）

1. 点击「语音输入」后**不按键、直接说话**：说完自动识别并发送 → DeepSeek 回复文字；工具调用与右侧面板（约面/Offer/客户进展）照常工作。
2. 点「闭麦」立即停止采集与上送，状态清晰；再点恢复。
3. 安静环境普通话说一句 5–15 字，识别正确率目标 ≥90%（10 句抽测）；静音时误触发 ≤1 次/5 分钟。
4. 无任何云语音账号、无额外费用；语音不出本机；DeepSeek 文本调用与现在一致。
5. 刷新/换页不残留未关闭的麦克风；无权限时给清晰提示，不影响文字输入。

### 9.7 待你确认

- **先做「语音输入（文字回复）」还是直接带「语音播报」？** 建议先做语音输入（1–2 天看手感），满意再加播报（+0.5–1 天）。
- 若选这条路，我会先装 `sherpa-onnx` 并下一个中文模型做本地验证，再改前端/后端；**不需要你去开通任何云账号**。

---

## 10. 已实现 v1（2027-01-01）：本地语音输入 + 浏览器播报（半双工）

> 用户拍板：② 语音输入 + 语音播报（浏览器 TTS，半双工）；必须 DeepSeek 主控；不开通云账号、不产生云语音费用。

### 10.1 交付内容
- 前端（`backend/static/index.html`）：
  - AI 主控台输入框右侧新增**麦克风按钮**；开启后显示状态条：`聆听中 · 直接说话，说完自动发送（点一下闭麦）`，带「闭麦/开麦」「结束」按钮；再点麦克风 = 闭麦/开麦。
  - 本地音频采集：`getUserMedia`（echoCancellation / noiseSuppression / autoGainControl）+ AudioWorklet（`backend/static/voice-worklet.js`）重采样 16kHz PCM16 / 20ms 帧 → WS 二进制发送；发送缓冲 >64KB 时丢弃新帧防积压。
  - 状态机：starting → loading → listening → recognizing → thinking → speaking → listening；闭麦 muted；出错 error；切换页面 / 退出 / 权限失败自动停麦与取消播报。
  - 语音识别结果（asr_final）**自动以用户消息发进当前对话**：走现有 `/api/ai/chat`（DeepSeek 主控、13 个工具、右侧面板切换照旧）；文字/语音发送前都会先取消正在进行的播报。
  - 语音播报：`speechSynthesis` 选中文 zh-CN 音色（本机 Chrome 有 Microsoft Huihui / Kangkang / Yaoyao）；清理 Markdown（表格/加粗/链接/代码块）后按句切分逐句朗读；超长回复 >620 字截断并提示"更多细节我放在屏幕上了"；播报时收到服务端 `speech_started` → **立即 `cancel()` 并回到聆听**（半双工打断）。
- 后端：
  - `backend/ai/voice.py`：模型懒加载（线程安全）；Silero VAD（threshold 0.5、min_speech 0.25s、min_silence 0.55s、max_speech 25s、window 512）；SenseVoice int8 识别（use_itn）+ CT-Transformer 标点；一次性票据（120s，内存）。
  - `backend/api/ai.py`：`GET /api/ai/voice/status`、`POST /api/ai/voice/ticket`、`WS /api/ai/voice/ws?ticket=...`（上行二进制 16k/mono/s16le PCM；文本控制 mute / unmute / end / ping；下行 ready / state / speech_started / speech_ended / asr_final / error）。
  - 模型：`models/voice/`（已 gitignore）：`silero_vad.onnx`（628.8KB）、`sensevoice/model.int8.onnx`（226.1MB）、`sensevoice/tokens.txt`、`punct/model.int8.onnx`（72MB）。重新下载：`scripts/fetch_voice_models.py`（默认 hf-mirror；`--status` / `--force`；Silero VAD 有 GitHub 备用源）。
  - 依赖：`pyproject.toml` 新增 `sherpa-onnx>=2.0`（2.0.4，cp314 wheel 2.8MB，纯 CPU）。
  - 本机性能实测：SenseVoice int8 识别 5.6s 音频 0.13–0.15s（CPU，i7-11800H）；VAD 0.03s / 5.6s 音频；模型首次加载约 1.5–2s。
- 文档：README 新增「语音对话」；截图 `docs/screenshots/ai_voice_listening.png`（语音开启界面）。

### 10.2 实测记录
- **WS 全链路**（Python 客户端发送 `models/voice/zh_test.wav` 的 16k PCM，20ms/640B 分片）：
  1. ticket → WS：`state loading` → `ready`（约 1.9s，首次加载模型）
  2. 发真实语音 → `speech_started` → `speech_ended` → `asr_final`：**`开放时间，早上九点至下午五点。`**（识别 + 标点正确）
  3. `mute` → `state muted`；`unmute` → `state listening`
  4. 无效票据 → `error` + 关闭 4401；票据复用被拒。
- **浏览器实测**（ego / Chrome，localhost，授权麦克风）：
  1. 点麦克风 → 状态条出现 → 模型加载后显示「聆听中 · 直接说话，说完自动发送（点一下闭麦）」，麦克风按钮高亮。
  2. 点「闭麦」→ 状态「已闭麦」，按钮变「开麦」，麦克风按钮变红色静音图标；再点「开麦」恢复聆听。
  3. 语音会话中发一条文字消息：回复出现后状态变「正在播报 · 直接开口可打断」，`speechSynthesis.speaking=true`，约 10.5s 播报完自动回到「聆听中」；系统中文音色 Microsoft Huihui / Kangkang / Yaoyao 可用。
  4. 点「结束」→ 状态条消失、播报立即停止、麦克风停止；离开 AI 页面（#/tables）自动停麦/停播报；回到 #/ai 语音为关闭状态。
  5. 测试对话已从 `ai_conversation` / `ai_message` 删除（用户原有 2 个早报会话保留）。
- **未能自动验证、需真人真机确认**：
  - 真人对着麦克风说中文 → 浏览器采集 → 自动发送 → 回复播报 的完整链路（本机无真人发声；用系统扬声器外放测试音频未被麦克风拾到，未触发自动发送/打断）。
  - 「播报中你开口 → 立即停播报」依赖真实人声 + 回声消除效果；逻辑已接通（服务端 `speech_started` → 前端 `speechSynthesis.cancel()`；WS 测试已确认说话时会产生 `speech_started`）。
  - 外放回声/误触发：建议耳机；若外放导致自打断，先闭麦或戴耳机。

### 10.3 怎么用
1. 打开 http://127.0.0.1:8000/ → 登录 → 进 **AI 主控台**。
2. 点输入框右侧**麦克风**按钮 → 首次允许麦克风权限 → 等状态变「聆听中…」。
3. 直接说话（例如「给成都云栈科技推荐的候选人有多少约面了」）；说完约 0.5–1s 自动发进对话 → 猎户座回答 → 自动朗读；右侧面板随工具结果切换。
4. 想静音/说话时点「闭麦」；继续点「开麦」；点「结束」关闭语音。

### 10.4 已知限制（v1）
- **严格半双工**：播报期间暂停上送麦克风（防止外放时把自己的播报声收回来自触发），点「打断播报」立即停止播报并恢复聆听；不能像豆包那样原生全双工"边听边说"。
- 播报是系统自带中文音色（能用、不是豆包音色）；要更自然可后续换 CosyVoice 或云 TTS。
- ASR 模型约 300MB，不进 Git；首次使用时加载约 2 秒；新环境需运行 `scripts/fetch_voice_models.py`。
- VAD 在嘈杂环境可能误触发；纯静音/极小声可能识别不到；建议正常音量、相对安静环境。
- 浏览器：Chrome / Edge（需 `http://127.0.0.1` 或 HTTPS）；Safari / Firefox 的音色与 AudioWorklet 兼容未验证。
- 语音对话与文字对话共用同一聊天记录（`ai_conversation` / `ai_message`），无独立"通话录音"。

### 10.5 2027-01-01 修复：用户反馈「听不到我说话」

**排查（加了前端调试钩子 `window.__orionVoiceDebug()` + 服务端 voice 日志后定位）**
- 日志显示票据 200、WS 已接受、worklet 已加载 → 连接与代码链路正常。
- 在本机 Chrome 实测：`framesReceived=452 / framesSent=452`（音频帧在产生、也在上送），但 `rms=0 / rmsMax=0`，当前设备 `trackLabel = "AI Noise-cancelling Input (ASUS Utility)"` → **默认麦克风是 ASUS 虚拟输入设备，输出全静音**。
- 切到「麦克风阵列 (Realtek(R) Audio)」后立刻 `rmsMax=0.53`，服务端日志出现 `voice: asr_final user=1 text='嗯，目前有没有什么是我要处理的？'`（识别正确并自动进入对话、DeepSeek 正常回答）→ **根因 = 系统默认输入设备静音，不是识别/管道问题**。
- 另外发现：之前"播报中开口打断"依赖浏览器回声消除，但本机外放时会把 TTS 播报声收回麦克风 → 只识别到碎片（如「我。」「多。」「付出。」）并自动发成用户消息，形成自问自答噪声。

**修复**
1. **麦克风设备下拉**放在状态条右侧（列出系统全部 audioinput，可手动切换，切换只重启采集不动会话）；**音量条**实时显示麦克风音量；启动后 2.6s 内若没收到音频帧或有帧但 `rmsMax≈0` → 提示「麦克风好像没有声音」；若当前是静音设备且存在其它硬件麦克风（排除 virtual / noise-cancelling / stereo mix / 默认 / 通讯 等），**自动切换一次**到可用麦克风并 toast 提示。
2. **严格半双工（修回声自触发）**：`speechSynthesis` 播报期间前端**暂停上送 PCM**（并给服务端发 `{"type":"reset"}` 清空 VAD 缓冲）；状态条显示「正在播报（播报时不收音）· 点「打断播报」可停止」，新增**「打断播报」按钮**（立即 `cancel()` 并恢复聆听与上送）。服务端 WS 新增 `reset` 控制事件。原先的"开口即打断"移除（它依赖 AEC，外放不可靠）。
3. VAD `min_silence_duration` 0.55 → 0.65，减少停顿被切碎。
4. 服务端 voice 日志改走 uvicorn.error：`ws open / first audio frame / speech_started / asr_final(text) / ws closed(frames,bytes,asr)`，后续排查可直接看日志。

**复测**
- 默认静音设备：2.6s 后自动切换 toast「当前麦克风没有检测到声音，已自动切换到「麦克风阵列 (Realtek(R) Audio)」」，`frames 452`、`rmsMax 0.02`→（有声音时）`0.40`，状态 listening；服务端日志 `voice: asr_final text='嗯。'`（真人说话被识别并进入对话）。
- 播报中：`framesReceived` 增加 125 帧期间 `framesSent` 保持不变（679→679）→ 播报时确无上送、无回声；「打断播报」按钮可见，点击后 0.8s 内状态回到 listening、`framesSent` 恢复增长（679→719→794）。
- 测试产生的会话（含调试期间误收的语音消息与聊天测试）已清理：保留 2026-12-31 会话（5 条）与 01-01 早报（1 条）。

**仍需用户确认**：刷新页面后点麦克风直接说一句；若声音仍不跳，看状态条右侧下拉选「麦克风阵列 (Realtek(R) Audio)」或「默认 - 麦克风阵列」。
