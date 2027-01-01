# ORION 实时语音对话方案（豆包式全双工）· 技术选型与实施计划

> 2027-01-01 · 状态：**方案待拍板，尚未开始实现**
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
