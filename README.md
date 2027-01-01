# 猎户座 ORION · AI 原生招聘系统

> 人 → 主控AI → 执行AI → 功能底座 → 数据层

## 技术栈

FastAPI · SQLAlchemy(async) · SQLite · Milvus · bge-small-zh-v1.5(512维) · SQLite FTS5 + jieba · DeepSeek · 单文件暗色 SPA

## 快速启动（Windows）

项目已配好专用虚拟环境 `.venv`（Python 3.14，复用系统已装的 torch / sentence-transformers，本地已有 bge 模型缓存）。

```powershell
# 0) 依赖（已装；重建环境时用）
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 1) 启动 Milvus（本机 19530 已在跑则可跳过）
docker compose up -d

# 2) 初始化数据库（建表 + 种子账号）
.\.venv\Scripts\python.exe scripts\init_db.py

# 3) 启动服务
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

- 入口：http://127.0.0.1:8000/ （自动跳到 `/static/index.html`，**登录后默认进入 AI 主控台**：星图 + 小猎户对话入口）
- API 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/api/health
- 默认账号：`admin / admin123`（管理员）、`consultant / demo123`（顾问）

## AI 原生入口：主控猎户座（v1.1）

登录后整屏是一张星图，中间是可爱的小猎户；**左侧「服务客户」**（每个客户在招岗位/推进人数 + 今日待办），**右侧默认「客户进展」**（按客户汇总的在招/推进/阶段分布），右下角一扇门「进入工作台」进原来的业务页面；
底部对话框直接说人话即可（例如「我谈下一个客户，需求给你了，JD 如下……」「帮我搜几个候选人」「把孙悦加入这个岗位的短名单」「孙悦到哪一步了？」）。

- 主控 AI（猎户座）只负责听懂、拆任务、派活给各「底座 AI 执行器」、把结果说人话；
- 每天第一次打开会主动汇报一次今日全局（早报），当天再次打开不重复；
- **客户为中心**：汇报与查询以客户为主语（客户 → 岗位 → 候选人/进展），不是候选人流水；
- **右侧动态面板**：问「给 XX 客户推荐的候选人有多少约面了」→ 右栏切成约面名单（轮次/面试官/时间/结果/均分/顾虑 + 统计）；问「已经发 offer 的有几个」→ 切成 Offer 名单（薪资/状态/时间 + 统计）；问某客户进展 → 切成该客户进展；「↺ 回到客户进展」可还原。聊天 + 右栏联动依赖本轮工具返回的面板；
- **简历隔离（安全硬约束）**：A 客户购买的简历，B 客户的岗位搜不到、也不能推荐；为某客户岗位搜人时必须带 `job_id`（优先，自动按岗位所属客户隔离）或 `client_id`，两者都传必须一致；不带视角只搜公共（自有）渠道。检索层强制过滤 + 跨客户推荐 422 拒绝，专项测试 10/10 PASS；
- v1.1 已接能力：客户建档/查客户/客户进展、建岗+AI拆JD出画像、粘贴简历文本入库、人才库混合检索（隔离）、加入推荐短名单（自动匹配打分）、查进度/单子详情、约面名单与结果（只读）、Offer 名单与状态（只读）、今日全局状态；
- 能力边界如实：不能发微信/飞书/企微/邮件，不做外部渠道抓取；面试/Offer/沟通由顾问本人完成；阶段推进、面试排期与反馈的写入、Offer 发放/谈薪、质保、复盘、待办操作等页面在「进入工作台」里操作（对话入口尚未接入）；
- **语音对话**：已实现本地语音输入（常开聆听 + 自动断句 + 一键闭麦）+ 浏览器语音播报（半双工，你开口即停播报）—— 详见下文「语音对话」；
- 详见 [AI_MASTER_V1.md](AI_MASTER_V1.md)，截图在 `docs/screenshots/ai_star_*.png`。

### 语音对话（本地语音输入 + 浏览器播报 · v1）

在 AI 主控台（`#/ai`）输入框右侧点**麦克风按钮**开启语音：

- **常开聆听**：开启后不用按键，直接说话；本地 VAD 自动断句（停顿约 0.65s 判定说完），本地 ASR 识别成文字并**自动发进当前对话** → **DeepSeek 主控**照常调用 13 个底座工具、切换右侧面板、保持原有边界（写操作仍不接、不能发微信等）。状态条上有**麦克风音量条**（说话时跳动）；状态条右侧可**切换麦克风**。
- **点一下闭麦**：再点麦克风按钮或状态条上的「闭麦」；「结束」关闭语音会话；切换页面/退出自动停麦。
- **语音播报**：DeepSeek 回复用浏览器 `speechSynthesis` 中文音色逐句读出（超长回复约 620 字后提示"更多细节看屏幕"）；**播报期间自动暂停上送麦克风**（严格半双工，避免外放时把自己的播报声收回来乱发消息），点状态条上的**「打断播报」**可立即停止播报并继续聆听。
- **听不到你说话时先看这里**：① 看状态条的音量条——说话时应当跳动；不跳说明输入设备没收到声音。② 若默认麦克风无声音（例如本机默认的 `AI Noise-cancelling Input (ASUS Utility)` 虚拟设备是静音的），系统会在约 2.6 秒后**自动切换到可用麦克风**并提示（本机实测切到「麦克风阵列 (Realtek(R) Audio)」后可正常识别）；也可以在状态条右侧下拉里手动选麦克风。③ 检查 Windows 声音设置里该麦克风是否被静音/禁用；④ 浏览器地址栏确认麦克风权限已允许。
- **完全免费、无需云账号**：识别用本地开源模型（sherpa-onnx · SenseVoice int8 + Silero VAD + CT-Transformer 标点），语音数据不出本机（DeepSeek 文本调用与文字模式一致）；首次开启需加载模型约 2 秒，之后很快。
- 浏览器要求：Chrome / Edge，页面需 `http://127.0.0.1` 或 HTTPS（安全上下文才能开麦），首次会请求麦克风权限；建议戴耳机 + 回声消除（默认开启）。外放时 TTS 有可能被麦克风收回导致误触发，若遇到请戴耳机或先闭麦。
- 依赖与模型：
  ```powershell
  .\.venv\Scripts\python.exe -m pip install -e ".[dev]"               # 含新增依赖 sherpa-onnx
  .\.venv\Scripts\python.exe scripts\fetch_voice_models.py --status   # 检查模型是否齐全
  .\.venv\Scripts\python.exe scripts\fetch_voice_models.py            # 下载缺失模型（约 300MB → models/voice/，已 gitignore）
  ```
- 接口：`GET /api/ai/voice/status`、`POST /api/ai/voice/ticket`（一次性票据，120s）、`WS /api/ai/voice/ws?ticket=...`（二进制 16k PCM 上行；JSON 事件下行）。
- 已知限制：严格半双工（播报时暂停收音，不能边听边说；点「打断播报」后可继续说）；播报是浏览器系统音色（不是豆包音色，后期可换 CosyVoice）；识别延迟约为"说完 ~0.65s + 0.2s 识别"；嘈杂环境 VAD 可能误触发。

### 配置

- `.env`：DATABASE_URL、MILVUS_HOST/PORT、EMBED_MODEL、LLM_BASE_URL、LLM_MODEL 等
- LLM Key：优先 `LLM_API_KEY`（.env 或环境变量），否则回退到用户级环境变量 `DEEPSEEK_API_KEY`；没有 Key 时 AI 功能自动降级为规则版，业务主流程照常运行
- 嵌入模型：默认 `BAAI/bge-small-zh-v1.5`，离线从 HF 本地缓存加载；加载失败自动回退到 jieba+hash 伪向量

## 验收

## 数据底座 · 数据表（只读）

- 在系统里看：侧边栏 **数据底座 → 数据表**（`#/tables`）——列出 SQLite 全部 26 张可读表（25 张业务表 + 1 张 FTS5 全文索引虚拟表），按 7 组分类，显示每表行数 / 字段数 / 用途说明；点开任意表查看字段定义与最近 50 行（凭据列 `user.password_hash`、`login_session.token` 脱敏为 `••••••`）；只读，需管理员权限（`admin:audit`）。
- 页面顶部同时列出 ORION 的 4 个 Milvus 向量集合（resume_chunks / job_chunks / client_profile / feedback_patterns）及条数。
- 完整清单与字段说明见 [DATA_TABLES.md](DATA_TABLES.md)；接口 `GET /api/admin/tables`、`GET /api/admin/tables/{name}?limit=50`。

## 验收

全链路验收脚本会真实调用 DeepSeek / bge / Milvus：

```powershell
# 1) 停掉正在运行的 ORION 服务进程
# 2) 清空演示数据（SQLite + 上传目录 + ORION 的 4 个 Milvus collection，不动其它项目数据）
.\.venv\Scripts\python.exe tests\reset_demo.py
# 3) 重启服务（本地辅助脚本：杀掉旧 uvicorn 进程并后台启动、等待健康检查）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dev_restart.ps1 -Wait
# 4) 跑验收
.\.venv\Scripts\python.exe tests\e2e_acceptance.py
```

覆盖：登录/RBAC、客户、岗位+AI JD拆解、简历上传(AI解析/标签/向量)、混合搜索、简历隔离、
推荐全链路（screening→…→completed）、AI 面试提纲/谈薪/复盘/主控早报、待办、记忆五视图、管理端、前端静态页。

### 模拟招聘演练（当前演示库数据）

`data/orion.db` 当前保存的是一次完整模拟演练的结果（客户「成都云栈科技有限公司」· 高级 Java 后端工程师-支付结算方向，
6 份模拟简历，李明走完全链路到 `completed` 并入职，周婷/陈浩/赵磊分别关闭，王凯作为备选待推进）：

- 模拟招聘信息与 6 份简历原文：[docs/simulation/模拟招聘信息.md](docs/simulation/模拟招聘信息.md)
- 演练报告（决策、AI 实测数字、修复清单、截图）：[SIMULATION_REPORT.md](SIMULATION_REPORT.md)
- 复跑：
  ```powershell
  .\.venv\Scripts\python.exe tests\reset_demo.py
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dev_restart.ps1 -Wait
  .\.venv\Scripts\python.exe tests\simulate_case.py
  ```
  （`reset_demo.py` 会清空当前演示库；要回到 93 项验收数据请再跑 `tests/e2e_acceptance.py`）

## 目录结构

```
backend/
├── main.py              FastAPI 入口（启动建表+种子、13 个业务 router、/api/health、/ 跳前端）
├── config.py            配置中心（LLM Key 回退 DEEPSEEK_API_KEY）
├── api/                 13 个业务路由 + deps.py
├── services/            业务底座：客户/岗位/候选人/推荐/面试/Offer/质保/报告/待办/记忆/搜索/关键词
├── ai/                  llm(重试+JSON) · tasks(8类AI任务) · prompts · context · master(主控早报) · executor(执行AI)
├── vectors/             Milvus 封装 · bge 嵌入 · 简历/JD 切块 · 4 个 collection schema
├── db/models/           25 张表 ORM 模型（另有 1 张 FTS5 全文索引虚拟表 resume_fts）
├── schemas/             Pydantic v2 请求/响应模型
├── security/            scrypt 密码 · 会话 · RBAC · 审计
├── infra/               统一异常 · 令牌桶限流
└── static/index.html    单文件前端 SPA（index_v1_legacy.html 为旧版备份）

scripts/                 init_db · start · dev_restart.ps1（重启并等健康检查）
tests/                   e2e_acceptance.py（93 项验收） · simulate_case.py（模拟招聘演练） · reset_demo.py（重置演示数据）
docs/simulation/         模拟招聘信息（客户/JD/简历）
docs/screenshots/        验收 & 演练截图
HANDOFF.md               早期架构共识与交接（历史文档）
ACCEPTANCE_REPORT.md     本轮验收报告（结果、修复清单、已知限制）
SIMULATION_REPORT.md     模拟招聘全链路演练报告
DATA_TABLES.md           数据表清单与查看方式（25 张业务表 + FTS5 虚拟表 + 4 个 Milvus 集合）
```

## 核心设计

1. **简历隔离（商业底线）**：客户购买的简历带 `purchased_by_client_id`；向量层 `purchased_by_client_ids` 数组只含购买客户（公共简历为空数组=全客户可见），混合搜索在向量/关键词/标签/关系层四处强制过滤，跨客户推荐直接拒绝。
2. **状态机**：13 态主线 + failed/withdrawn，非法转换返回 422 INVALID_STATE；阶段推进写事件流水 + 审计 + 记忆原子。
3. **AI 不穿透底座**：DeepSeek 只做"非结构化→结构化"（JD 拆解、简历解析、面试提纲、谈薪建议、复盘叙述、主控早报、执行AI），业务写库仍由服务层完成；AI 失败自动回落规则结果。
4. **记忆飞轮**：`memory_atom` 四级标签（correction > long_term > insight > event），五个聚合视图：客户画像/岗位画像/候选人标签/渠道效果/薪资成交区间。
