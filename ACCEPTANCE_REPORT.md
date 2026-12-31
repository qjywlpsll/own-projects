# ORION 验收报告

**日期**：2026-12-31　**验收人**：甲维斯（新窗口接手）　**项目**：`D:\own-projects\orion`

## 0. 结论

**全链路验收通过：93 项 PASS / 0 项 FAIL**（`logs/acceptance.log`）。
服务当前运行在 http://127.0.0.1:8000/ ，账号 `admin / admin123`。
演示库已重置为验收脚本刚跑出来的干净数据：2 客户、2 岗位、3 候选人（2 份客户专属简历 + 1 份公共简历）、
2 条推荐单（1 条已走完 13 态到 `completed`、1 条在 `screening` 活跃）、1 面试、1 Offer、1 质保、32+ 条记忆原子。

> 交接文档 HANDOFF.md 写于当天下午 15:56（当时说"剩余 ~53 个文件"）；实际上 17:00–18:00 已有上一窗口把业务文件补齐。
> 本轮工作是**把"纸面完成"变成"真跑通"**：补环境、修运行时缺陷、把 AI 层从桩代码接上 DeepSeek、重写错位的前端、补验收脚本。

## 1. 验收环境

| 项 | 状态 |
|---|---|
| Python 虚拟环境 | `.venv`（Python 3.14.3，`--system-site-packages` + 用户 site `.pth` 复用系统已装 torch 2.16.0+cpu / sentence-transformers 6.3.0） |
| 依赖 | fastapi 0.170.8、sqlalchemy 2.1.10、pymilvus 3.0.7、openai 3.77.0、uvicorn 0.58.0、jieba、pdfplumber、PyMuPDF、pytest 等全部装入 `.venv` |
| Milvus | 19530 端口在跑；4 个 collection（resume_chunks / job_chunks / client_profile / feedback_patterns）自动建好 |
| 嵌入模型 | BAAI/bge-small-zh-v1.5 从本地 HF 缓存离线加载（512 维，相似句 0.77 vs 不相关 0.44），加载失败回退 jieba+hash |
| LLM | DeepSeek `deepseek-chat`，Key 读取 `LLM_API_KEY` 或用户级 `DEEPSEEK_API_KEY`，实测全部 AI 任务返回正常 |
| 前端 | 单文件 SPA，无外链；旧版备份为 `backend/static/index_v1_legacy.html` |

## 2. 验收结果（93 项）

| 分组 | 关键结论 |
|---|---|
| 1. 服务/登录/路由 | `/api/health` ok 且 `milvus=true, ai_enabled=true`；OpenAPI 70 paths / 71 operations；admin 20 权限、consultant 18 权限；`/api/auth/me` 带权限 |
| 2. 客户 | 创建 A/B、联系人；重名查重命中；完全同名重复创建 409 拒绝 |
| 3. 岗位 + AI 拆解 | DeepSeek 3.1s 拆出 4 条硬性要求、3 条软性要求、4 条风险点、必问清单；save-parse 写入 11 条要求 + profile；job_chunks 有向量 |
| 4. 简历上传 | **AI 解析**（张伟/本科/6 年）+ 14 个自动标签 + 向量 done + FTS 已索引；同 SHA256 去重命中；公共/客户专属均通过 |
| 5. 混合搜索 + 隔离 | 客户A视角 A=[1,2]（自有+公共），客户B视角 B=[3,2]（自有+公共）；**A 搜不到 B、B 搜不到 A、内部视角只返回公共**；命中来源同时含 vector+keyword；跨客户推荐 422 拒绝（"候选人 #1 的简历属于客户 #1，不能推荐给客户 #2 的岗位"） |
| 6. 推荐全链路 | screening→intent_confirmed→recommended→AI 面试提纲(3.6s, 12 题)→排面试(自动 interview_scheduled)→interviewing→反馈(均分 4.33，自动 interview_passed)→AI 谈薪建议(1.0s，区间 40-46k，接受概率 0.78)→Offer draft(自动 offer_pending)→sent(offer_sent)→accepted(offer_accepted)→onboarding→warranty(AI 自动建质保)→7 天回访→mark-risk(medium)→completed；非法跳跃 422 拒绝；事件流水 ≥10 条 |
| 7. 记忆 + 飞轮 | 客户/岗位/候选人/单子原子均有；总量 32+（含 long_term 级）；五视图全部出数：客户画像 2、岗位画像 2、标签 19 种、渠道 3、薪资区间 1（42k×1） |
| 8. 主控AI/待办/报告 | 主控早报 DeepSeek 生成（0.6s，active=1，有优先级建议）；工作台带早报/待办/记忆统计；六分类待办结构完整、可 dismiss；复盘报告 AI 生成（2.1s，Markdown 786 字符，含岗位数据）；报告列表可查 |
| 9. 管理端/前端 | system-status milvus_ok/ai_available 均 True、计数正确；审计日志 28 条；`/` 302 跳 `/static/index.html`；页面 336KB 可访问 |

## 3. AI 实测（全部 `generated_by=ai`）

| 任务 | 接口 | 耗时 | 结果摘要 |
|---|---|---|---|
| JD 拆解 | `POST /api/jobs/parse-jd` | 3.1s | 4 硬性 / 3 软性 / 4 风险 / 必问清单 |
| 简历解析+标签 | `POST /api/candidates/upload-resume` | ~数秒 | name/学历/年限/skills/tags 结构化 |
| 面试提纲 | `POST /api/interviews/outline` | 3.6s | 12 个问题 + 风险追问 |
| 谈薪建议 | `POST /api/offers/salary-advice` | 1.0s | 建议区间 [40k,46k]、optimal 43k、接受概率 0.78 |
| 复盘报告 | `POST /api/reports/generate` | 2.1s | 岗位/客户维度的 overview/highlights/concerns/action_items |
| 主控早报 | `POST /api/reports/master-brief`、`GET /api/reports/dashboard` | 0.6–1.0s | "你有 1 个活跃单子。单2（张伟 → 高级Java后端工程师…）建议优先处理" |
| 执行AI | `backend/ai/executor.py` | — | 已接 LLM（prompt 按动作映射 + JSON 结果），LLM 失败回落规则判断；当前未被 API 自动流程调用 |

> 所有 AI 调用失败都会自动回落规则结果，不阻断主流程（换掉 LLM 业务照跑）。

## 4. 本轮修复清单

### 4.1 让服务能跑起来（阻塞级）
- **`.venv` 依赖缺失**：装了 fastapi/sqlalchemy/pymilvus/openai/uvicorn/pytest 等；`--system-site-packages`+user site `.pth` 复用已装 torch/sentence-transformers。
- **嵌入模型联网超时**：`backend/vectors/embed.py` 改为本地 HF 快照离线加载（`snapshot_download(local_files_only=True)` + `local_files_only=True`），`.env`/默认模型名改为 `BAAI/bge-small-zh-v1.5`。
- **登录 500**：`backend/security/rbac.py` `get_user_permissions` 的 join 写错（"Can't construct a join from Role to Role"）→ 改为 `select(Permission.code).select_from(Permission).join(Role.permissions).join(UserRole, ...)`。
- **更新接口 MissingGreenlet**：`backend/db/models/base.py` `updated_at` 用 `onupdate=func.now()`（SQL 表达式会让属性过期，async 下再访问触发隐式 IO）→ 改为 Python 侧 `default=utcnow / onupdate=utcnow`。
- **事件详情 500**：`ApplicationEventOut.metadata` 与 SQLAlchemy `.metadata` 冲突 → 手动构造事件输出（`_event_to_out`），读取 `event_metadata`。
- **客户详情/简报 500**：async 下访问惰性关系 `cl.contacts` → 改为显式查询 `ClientContact`。
- **待办 500**：SQLite 读回的 naive datetime 与 aware 相减 TypeError → `ensure_utc()`。
- **待办 dismiss 404**：`todo_id="2_pending_screen"` 用 `rsplit("_",1)` 拆错 → 改为 `partition("_")`。

### 4.2 业务正确性
- **简历上传**：`parsed` 是 Pydantic 模型却当 dict 用（`parsed.get("sections")` / `s.text`）→ 修正；用解析结果补齐候选人字段；AI 解析合并。
- **自动标签不落库**：`_auto_tag_simple` 只返回不写表 → 落库（幂等，overwrite 只清 AI 未确认标签），输出真实 id。
- **向量索引缺失**：上传简历从未写 Milvus → 新增 `_index_resume_vectors`（resume_chunker→embed→resume_chunks，含 `purchased_by_client_ids` 隔离元数据）；JD 保存新增 `_index_job_vectors`（job_chunks）。
- **FTS 未索引 + 触发器冲突**：新增上传后显式 jieba 分词 `index_resume`；移除会覆盖分词内容的旧触发器；`search_fts` 查询也做 jieba 分词按 bm25 排序。
- **向量隔离 expr 对公共简历失效**：`array_contains(purchased_by_client_ids, cid)` 无法命中空数组 → `((array_length(...) == 0) or array_contains(..., cid)) and status == "active"`；混合搜索融合后再用关系表兜底过滤一遍。
- **标签搜索不分词**：`tag_search` 对查询 jieba 分词后 OR LIKE。
- **客户查重过严**：创建时用 difflib 模糊相似拦截（客户A/客户B 被互判重复）→ 创建只拦完全同名；模糊匹配仍走 `check-duplicate` 接口。
- **客户编辑联系人被忽略**：`ClientUpdate` 增加 `contacts`，`update_client` 替换联系人。
- **应用详情/看板空壳**：`get_application_detail` 补 interviews/offers/warranty/candidate/job；`_to_out` 补 candidate_name/job_title/client_name/days_in_stage/interview_count/offer_count/has_warranty/priority_label；`get_board` 不再 `ApplicationOut.model_validate(a)`。
- **阶段推进自动建质保**：`advance_stage` 里 `app.job` 惰性访问 → `await db.get(Job, app.job_id)`。
- **权限码不一致**：`admin:users`→`admin:user`、`admin:system`→`admin:audit`；`/api/auth/me` 现在返回真实 permissions/data_scope。
- **`/api/health` 增强**：返回 milvus/llm_model/embed_model/ai_enabled；`/` 跳转前端；`main.py` 不再吞掉路由注册异常。
- **`/api/admin/system-status` 的 `ai_available` 硬编码 False** → 按 Key 是否存在计算。
- **`models/base.py` 时间戳**、`application_service` datetime 比较统一 `ensure_utc`。

### 4.3 AI 层从桩接成真（DeepSeek）
- 新增 `backend/ai/tasks.py`：JD 拆解、简历解析/标签、主控早报、匹配打分、谈薪建议、客户简报、复盘叙述、面试提纲、风险评估（全部 JSON + 容错 + 失败返回 None）。
- `job_service.parse_jd`：`use_ai=True` 走 DeepSeek（失败回落规则，warning 记录）；规则版也增强（按章节/条目抽取要求、薪资/人数/城市/部门）；`parse-jd` 支持 `persist=True`。
- `candidate_service`：上传/auto-tag 走 `_ai_enhance_resume`，把 AI 的 skills/industries/tags 合并进标签。
- `ai/master.py`：`build_master_brief` 用 DeepSeek 生成主控早报（活跃单子+近期事件→JSON），失败回落模板；`reports/dashboard` 带早报；新增 `GET/POST /api/reports/master-brief`。
- `ai/executor.py`：去掉 "AI engine pending" 桩，按 action 映射 prompt 调 LLM 产出 JSON，失败回落 status=fallback。
- `ai/context.py`：修复 `query_for_ai_task` 调用签名不匹配。
- `report_service`：整改为完整实现——岗位/客户聚合（client_name、top_sources、avg_time_to_hire、conversion_rate、funnel）、AI 叙述（overview/highlights/concerns/action_items/lessons/ai_recommendations）、Markdown/HTML 渲染、report 记忆原子、列表从记忆原子读取。
- `report_service.get_dashboard`：补 funnel_overall、need_attention、warranty_risks、overdue_actions、todos、memory_stats、channel_stats、this_month_hired、master_brief。
- `report_service.get_flywheel`：五视图接真实数据。
- `client_service`：`generate_profile` / `get_briefing` 接 AI + 真实聚合（合作统计、在招岗位、漏斗、薪资区间、记忆）。
- `interview_service.generate_outline` 接 AI + 规则兜底；`offer_service.get_salary_advice` 接 AI + 规则兜底。
- `memory_service`：`query_by_entity` 去掉非法 `func.cast` 排序（改 Python 优先级排序）、`query_by_context` 无条件下返回全部、`aggregate_*` 修复；`/api/memory/atoms/context` 支持 `keyword`。
- `prompts.py`：JD prompt 增补 title/department/city/headcount/salary 字段；`llm.chat_json` 支持 ```json 围栏/嵌入 JSON 容错。

### 4.4 前端
- 旧版 `index.html` 与后端严重错位（调 `/api/admin/stats`、`/api/admin/users` 不存在；搜索发 `{q, top_k}` 触发 422；字段名全错）→ **整页重写**为 4297 行 / 357KB 单文件 SPA：
  10 个页面（登录/工作台/客户/岗位/候选人/智能搜索/流程看板/一周待办/复盘报告/记忆系统/系统设置），
  含主控早报卡、5 统计卡、活跃单子、待办、数据飞轮 5 面板；岗位 JD 粘贴→AI 拆解→确认保存；
  简历拖拽上传→解析结果；搜索→加入推荐；看板 14 阶段 HTML5 拖拽推进 + 单子详情抽屉（推进/面试/反馈/提纲/Offer/谈薪/质保回访/时间线）；报告生成与 Markdown 渲染；记忆原子+五视图+AI 上下文；设置页健康与用户。
  旧版保留为 `backend/static/index_v1_legacy.html`。
- 新增 `docs/screenshots/`：`login.png`、`dashboard.png`、`board.png`、`search.png`（真机 1264×805 截图）。
- 浏览器实测（ego-browser）：登录成功；工作台显示 DeepSeek 早报、活跃单子 1、待办、飞轮五面板；10 个页面逐页渲染无 JS 报错（`window.__errs` 空）；智能搜索"Java 后端 高并发 微服务"+星辰科技视角返回 2 人（张伟 79%、李娜 64%，关键词/标签/语义三路命中）；看板 14 列、卡片在 简历筛选 与 已完成。

### 4.5 工程化
- `pyproject.toml` 加 `[build-system]` 与 `setuptools.packages.find include=["backend*"]`，`pip install -e .` 可用。
- 新增 `tests/e2e_acceptance.py`（93 项全链路验收，真实调用 DeepSeek/bge/Milvus）、`tests/reset_demo.py`（重置 SQLite+上传目录+ORION 的 4 个 collection）。
- 新增 `scripts/dev_restart.ps1`（本地重启并等待健康检查；启动后进程与 shell 脱离）。
- README 重写：快速启动/配置/验收/结构/核心设计。

## 5. 交付物路径

```
D:\own-projects\orion\
├── README.md                      启动/配置/验收说明
├── ACCEPTANCE_REPORT.md           本报告
├── HANDOFF.md                     早期交接（历史文档）
├── backend\static\index.html      重写后的前端 SPA（4297 行）
├── backend\static\index_v1_legacy.html   旧前端备份
├── backend\ai\tasks.py            8 类 AI 任务实现（新）
├── docs\screenshots\              login/dashboard/board/search 截图
├── tests\e2e_acceptance.py        93 项验收脚本
├── tests\reset_demo.py            重置演示数据
├── logs\acceptance.log            最近一次验收完整输出
└── scripts\dev_restart.ps1        重启并等待健康检查
```

## 6. 复验方式

```powershell
# 1) 停掉服务进程，然后：
.\.venv\Scripts\python.exe tests\reset_demo.py
# 2) 启动
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dev_restart.ps1 -Wait
# 3) 验收
.\.venv\Scripts\python.exe tests\e2e_acceptance.py
# 4) 浏览器打开
start http://127.0.0.1:8000/
```

（验收脚本需要可用的 `DEEPSEEK_API_KEY` 环境变量与 19530 的 Milvus；没有 Key 时 AI 断言会失败，但业务仍走规则降级。）

## 7. 已知限制 / 如实说明

1. **没有后台自动推进循环**：主控早报是按需生成（工作台/接口触发），不是定时器主动扫描；`apscheduler` 已装但未接调度器；`executor` 的 AI 任务执行已实现，但当前状态推进仍由人/看板/接口触发。产品设计的"底座状态变更→主控感知→自动调度执行AI"闭环尚未自动化。
2. **报告不落独立报告表**：历史列表是 memory atom 的摘要卡片，打开只显示摘要内容，不是完整历史报告。
3. **向量重索引**：上传简历/保存 JD 时同步写向量；有 FTS `rebuild_index`，但没有管理端全量向量重建入口。
4. **客户画像**：需要在客户列表点「生成画像」后写回 `profile_summary/profile_tags`；简报主要读已生成的画像 + 实时聚合。
5. **前端写操作覆盖**：登录、搜索、看板渲染、工作台由浏览器实测；新建/编辑/上传/推进/面试/Offer/质保回访/报告生成等写操作由 API 验收脚本 93 项覆盖，未在浏览器里逐一点击（子代理称页面渲染与表单核对通过）。小窗口（<1200px）表格容器内横向滚动。
6. **开发部署形态**：SQLite 单文件 + 单进程；生产需切 MySQL、HTTPS、外部秘钥管理、并发限流（当前令牌桶是进程内内存）。
7. **`.venv` 依赖本机已装的 torch/sentence-transformers**（Python 3.14 user site）；换机器需按 README 设置或安装 `.[embed]`，否则嵌入回落 jieba+hash（检索语义质量下降，但流程可跑）。
