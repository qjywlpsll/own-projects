# ORION 招聘系统 · 开发交接文档

> 写于 2026-12-31，甲维斯 → 新窗口的甲维斯
> **接手前必读。本文档是唯一完整的上下文载体，主会话已溢出。**

---

## 0. 一句话现状

架构设计已全部收敛并经用户认可，**项目骨架 40 个文件已落盘可运行**，剩余 ~53 个业务文件待写。上一轮尝试开 3 个子智能体并行开发，**全部因主会话上下文溢出被中断（零产出）**。新窗口的任务：开子智能体或自己写，把剩余文件补齐，跑通，通知用户验收。

---

## 1. 项目位置与文件清单

### 项目根目录
```
D:\own-projects\orion\
```

### 已落盘的 40 个文件（骨架，**不要重写，可以直接读**）

```
.env                        # 配置（DATABASE_URL/MILVUS/LLM/SECRET_KEY）
alembic.ini
docker-compose.yml          # Milvus standalone (etcd + minio + milvus v2.4.6)
pyproject.toml              # 依赖声明
README.md

backend/config.py           # Settings (pydantic-settings)
backend/main.py             # FastAPI app + lifespan(建表+种子) + 路由注册(已预留13个router import)
backend/api/deps.py         # get_current_user / require_perm(code)
backend/db/session.py       # engine + AsyncSessionLocal + get_db
backend/db/init_db.py       # 建表 + 种子(admin/admin123, consultant/demo123, 20个权限, 2个角色)

backend/db/models/base.py       # Base + TimestampMixin + SoftDeleteMixin + utcnow
backend/db/models/__init__.py   # 全部模型注册表
backend/db/models/user.py       # User, Role, Permission, UserRole, LoginSession
backend/db/models/client.py     # Client, ClientContact
backend/db/models/job.py        # Job, JobRequirement
backend/db/models/candidate.py  # Candidate, ResumeFile, CandidateTag, ResumeView
backend/db/models/application.py# Application(13态stage), ApplicationEvent
backend/db/models/interview.py  # Interview, Offer
backend/db/models/warranty.py   # Warranty
backend/db/models/governance.py # AuditLog, RateLimit, MemoryAtom

backend/security/password.py    # scrypt hash/verify
backend/security/session.py     # create_session/get_user_by_token/revoke_session
backend/security/rbac.py        # get_user_permissions/get_user_data_scope/check_permission
backend/security/audit.py       # write_audit(...)

backend/infra/exceptions.py     # OrionError/NotFoundError/DuplicateError/StateError + handler
backend/infra/ratelimit.py      # TokenBucket + search_limiter/api_limiter

scripts/init_db.py, scripts/start.py
migrations/env.py (占位), tests/__init__.py
各目录 __init__.py (schemas/api/services/ai/ai/prompts/vectors)
```

### 关键模型字段（写业务代码必须对齐）

**Application.stage 13 态**（状态机主线）：
```
screening → intent_confirmed → recommended → interview_scheduled →
interviewing → interview_passed → offer_pending → offer_sent →
offer_accepted → onboarding → warranty → completed
任意态 → failed / withdrawn
```
另有 `status` 字段：active / blocked / frozen / closed；`priority`：0正常/1紧急/2客户催

**ResumeFile.purchased_by_client_id** —— 简历隔离的核心字段，NULL = 自有渠道全客户可见

**Candidate.purchased_by_client_id** —— 同上，候选人级别

**MemoryAtom** 字段：entity_type / entity_id / atom_type / content / structured_data / tag_level / source / source_actor_id / related_application_id / related_job_id / related_client_id / expires_at / is_confirmed / embedding_status

**Job.profile** (JSON)：`{hard_requirements: [], soft_requirements: [], risk_points: [], summary: ""}`

**Client.profile_summary** (Text) + **Client.profile_tags** (JSON)

---

## 2. 环境状态（2026-12-31 实测）

| 项 | 状态 |
|---|---|
| Python | 3.12.12，`python` 直接可用（shim） |
| **Milvus** | ✅ **19530 端口已通**（docker 在跑） |
| Docker | ✅ 已启动（另有 dify 全家桶在跑，占 8088/5003 等端口，不冲突） |
| fastapi | 0.138.2 ✅ |
| sqlalchemy | 2.0.51 ✅ |
| pydantic | 2.13.4 ✅ / pydantic_settings 2.14.2 ✅ |
| openai | 2.44.0 ✅ |
| pdfplumber 0.11.10 / pymupdf 1.28.2 / python-docx 1.2.0 | ✅ |
| apscheduler 3.11.3 / uvicorn 0.49.0 / python-multipart | ✅ |
| **pymilvus** | ❌ 缺（上一轮 `pip install pymilvus jieba` 被中断，**不确定装没装上，接手先验**） |
| **jieba** | ❌ 缺（同上） |
| **sentence_transformers** | ❌ 缺（重，含 torch ~2GB，torch 是否已装**未探明**） |
| pytest | ❌ 缺 |
| **DEEPSEEK_API_KEY** | ✅ 已设置（环境变量，len=35，实测 deepseek-chat 返回 200） |
| 公司网关 ai.renliwo.com | 可达但 JWT 401 失效，**开发用 DeepSeek** |
| github.com | ❌ hosts 被劫持到 127.0.0.1，拉不了 GitHub |
| 可用镜像 | 阿里云 pypi / TUNA / npmmirror / jsdelivr / unpkg |

**接手第一件事**：
```
pip install pymilvus jieba pytest -i https://mirrors.aliyun.com/pypi/simple/
python -c "import torch; print(torch.__version__)"   # 探 torch
```
- torch 有 → 装 sentence-transformers，用真 bge-small-zh-v1.5（512维，本地缓存可能已有）
- torch 无 → **别装**（2GB 下载 + 6GB 显存机器），embed.py 走 fallback：jieba+TF-IDF+SVD 或直接 hash 伪向量，先保证流程跑通，向量质量后补

### 参考项目
- `D:\Almighty-agentic\` —— 已完成的知识库系统 V1（FastAPI + Milvus + SQLite FTS5 + RBAC + scrypt + 审计 + 限流 + 任务队列，12 项验收全过）。**向量库封装直接抄它的。**
- `C:\Users\qs\.wowooai\agents\default\temp\agentic\` —— 已拷出的关键代码（config/main/schemas/models/vectors/meta/keywords/embed/retrieval/rerank/parse/tasks/auth/sessions/audit/ratelimit/routes/admin/app.js/架构文档）
- `D:\githubproject\` —— 用户历史 git 包，只读借鉴

### 需求源头文档
- `C:\Users\qs\Desktop\job\招聘系统\猎户座 · AI 原生招聘系统 — 产品说明V2.html`
- 纯文本提取：`C:\Users\qs\.wowooai\agents\default\temp\spec_v2.txt`（11244字符）
- 数据库真源：`temp\db_internal.txt`（对内27表）、`temp\db_external.txt`（对外72表）
- 架构图产物：`C:\Users\qs\Desktop\job\招聘系统\ORION_系统架构图_V1.html`

---

## 3. 架构设计共识（**核心资产，全部已与用户确认**）

### 3.1 四层角色模型

| 层 | 角色 | 数量 | 职责 | 对话对象 |
|---|---|---|---|---|
| 第0层 | **人（招聘顾问）** | 1 | 只做决策、对外沟通，只在必须决策时被叫 | 只对主控AI |
| 第1层 | **主控AI** | 每顾问1个 | 全局视野·优先级排序·叫人时机·调度执行AI·跨单洞察 | 对顾问汇报、对执行AI下指令 |
| 第2层 | **执行AI** | 每单1个，**任务结束销毁，无状态** | 跑当前单当前步骤、调功能底座、产出结构化结果 | 只对主控AI汇报 |
| 第3层 | **9个功能底座** | 9(+1记忆) | 输入→固定规则处理→输出，**不感知调用者身份** | 谁都能调（人/AI/定时任务/Webhook 一律 HTTP API） |
| 第4层 | **数据层** | — | 关系库 + 向量库 + 记忆原子库 + 文件存储 | — |
| 横切 | **基础设施** | — | 认证/RBAC/审计/限流/异常闭环/数据所有权 | — |

### 3.2 十个功能底座

| # | 底座 | 输入 → 输出 |
|---|---|---|
| ① | 客户管理 | 客户名称/行业/联系人 → client_id + 画像摘要（查重→创建→关联顾问→画像初稿） |
| ② | 岗位拆解 | JD原文 → job_id + requirement（提取→清洗→入库→返回结构化） |
| ③ | 人才库 | 简历文件/链接 → candidate_id + tags（解析→去重→打标签→入库） |
| ④ | 匹配搜索 | job_id + 搜索条件 → 候选短名单 + 匹配明细（多路召回→画像规则初筛→排序，**纯读**） |
| ⑤ | 推荐流程 | candidate_id + job_id → application + events（创建→推动状态→记录变更） |
| ⑥ | 面试管理 | application_id + 面试信息 → feedback + 下一轮（排期→提醒→收反馈→结构化归档） |
| ⑦ | Offer管理 | application_id + 薪资/入职 → offer记录 + 薪资区间更新（登记→版本→跟踪→写回薪资） |
| ⑧ | 质保管理 | application_id + 质保天数 → warranty状态 + 提醒（分段→跟踪节点→回访→标记完成） |
| ⑨ | 复盘报告 | job_id/client_id → 交付报告 + 内部复盘数据（聚合全流程，**纯读**） |
| ⑩ | **记忆存取** | entity + context → memory_id / 相关记忆列表（原子写入 + Top-N 检索） |
| — | 待办引擎 | 横跨①-⑨，所有底座状态变更触发，自动生成一周待办 + 动态重排优先级 |

**铁律**：AI 不穿透到底座内部逻辑，AI 不直接写数据库。AI 只做两件事——把非结构化输入转成结构化输出（交底座执行），把结构化结果总结成人话。**换掉 LLM 业务照跑。**

### 3.3 简历隔离（**商业底线，用户特别强调**）

> 客户花钱买的简历属于该客户资产，不能流通给其他客户，否则侵犯客户利益。

**实现方式：metadata 过滤，不拆 Collection**（拆库=100客户100Collection=运维灾难）

```
向量层：resume_chunks 每条带 purchased_by_client_ids: [CL-A, CL-C]
        查询强制注入 expr = "array_contains(purchased_by_client_ids, {client_id})"
关系层：resume_file.purchased_by_client_id / candidate.purchased_by_client_id
        SQL 强制 WHERE purchased_by_client_id = :cid OR purchased_by_client_id IS NULL
        （NULL = 候选人主动投递/免费渠道，全客户可见）
```
这条规则在底座内部，**AI 不能绕过，顾问也不能绕过，是系统级约束不是可选项。**

### 3.4 一份简历存三处（用户已确认理解）

| 落点 | 存什么 | 干什么用 |
|---|---|---|
| 文件存储 | 原始 PDF/Word/图片 | 原文查看、下载、重新解析（切分策略变了能重跑） |
| 关系表 | candidate + candidate_tag + resume_file | 结构化精确过滤（学历/薪资/标签勾选） |
| 向量库 | 正文切块 × 512维 + metadata | 语义模糊召回（"做高并发支付的Java后端"） |

搜人：向量召回候选集 → 关系表条件过滤 → 排序出结果。`candidate_tag` 的标签是 **AI 读简历自动提取 + 人确认**，不是人手动打的。

### 3.5 向量库 4 个 Collection（业务隔离，不跨 collection 搜）

| Collection | 内容 | 维度 | 关键 metadata |
|---|---|---|---|
| `resume_chunks` | 简历正文 + 候选人标签 | 512 | candidate_id, resume_file_id, **purchased_by_client_ids**, chunk_index, owner_id |
| `job_chunks` | JD + 岗位画像 | 512 | job_id, client_id, owner_id |
| `client_profile` | 客户画像 | 512 | client_id, owner_id |
| `feedback_patterns` | 面试反馈 + 离职原因 | 512 | application_id, job_id, client_id, feedback_type |

索引 IVF_FLAT(nlist=128)，metric_type=IP。匹配时内部交叉比对。**不按客户分 collection**（语义空间一致）。

### 3.6 记忆系统 = 数据飞轮引擎

每次 AI 动作 / 人工决策 / 底座状态变更 → 写一条 **记忆原子**。
**五个数据底座 = 记忆原子的五个聚合视图**（不是独立存储）：

| 视图 | 聚合维度 | 用途 |
|---|---|---|
| 客户画像 | entity_type=client | 见客户前自动生成简报 |
| 岗位画像 | entity_type=job | 拆JD时引用同类岗位画像 |
| 候选人标签 | entity_type=candidate | 推荐时基于真实标签而非简历表面 |
| 渠道效果 | source_channel | 投放往效果好的渠道倾斜 |
| 薪资成交区间 | job_category + salary | 谈薪给建议区间，有数据撑腰 |

**四级标签**（检索时优先级 correction > long_term > insight > event）：
- `long_term` 画像级事实
- `event` 事件级，有保质期（expires_at = now + 90天），过期降权不删除
- `insight` AI 推断级，is_confirmed=False，等人确认
- `correction` 人修正 AI，is_confirmed=True，最高优先级

**不需要单独的 ai_feedback 表**，correction 标签就是。

### 3.7 流程推进机制

```
底座状态变更(application.stage) → 主控AI感知(定期扫描/底座回调)
    ├─ 需要人决策 → 通知顾问 → 等确认 → 推进
    └─ 不需决策   → 主控自动调度执行AI → 跑下一步 → 新状态变更 → 循环
异常分支：阻塞/冻结/高风险 → 升级链 → 人决策(挽回/放弃/升级/关闭)
```
**流程前进的触发器是底座状态变更，不是人手动点"下一步"。**

### 3.8 九步流程 · AI 参与图谱 · 人只出面 4 次

| # | 步骤 | 谁出面 | 底座 | AI 做的事 | 人决策点 |
|---|---|---|---|---|---|
| 1 | 见客户·判断接不接 | **▶人** | ①+⑩ | 查历史合作数据→生成一页简报（客户画像/同类岗位成交区间/风险提示） | 接不接 |
| 2 | 岗位拆解·人才画像 | ✓AI | ②+⑩ | JD→结构化(硬/软/风险)→对照历史同类画像→速懂卡+必问清单→写记忆 | 确认画像 |
| 3 | 简历搜寻·智能匹配 | ✓AI | ④+③+⑩ | 多路召回→逐份打分排序→打标签→写推荐理由(匹配点+风险点) | 确认短名单 |
| 4 | 初筛沟通·意向确认 | ✓AI | ③+⑤+⑩ | 按候选人偏好渠道发标准化沟通→收集意向/薪资/可面时间→过滤→精准短名单 | 确认 |
| 5 | 简历推荐·邀约面试 | **▶人** | ⑤+⑥+⑩ | 整理推荐包(含分数理由)→协调面试时间→发提醒→推面试提纲→收反馈→结构化归档→写回画像 | 审核推荐包 |
| 6 | 谈薪Offer·拍板 | **▶人** | ⑦+⑩ | 查历史成交区间+市场薪资→预测接受概率→给谈判区间→草拟Offer模板→跟踪状态 | 薪资数额 |
| 7 | 背调入职·节点跟踪 | ✓AI | ⑤+⑧+⑩ | 自动排期→推入职指引→跟踪节点(材料/背调/体检)→标记高风险人 | 异常介入 |
| 8 | 质保跟踪·离职预警 | ✓AI | ⑧+④+⑩ | 按质保期分段→节点自动回访→分析离职风险信号→标记"可能离职"→挖交叉销售线索→催尾款 | 预警介入 |
| 9 | 复盘沉淀·定打法 | **▶人** | ⑨+⑩ | 聚合全流程→交付报告+内部复盘→对比同类岗位→数据飞轮写回 | 定下一单打法 |

### 3.9 决策权分级

- **执行AI 决定**：搜人关键词、打分权重
- **主控AI 决定**：先推哪单、何时叫人、自动重试
- **人拍板**：所有业务决策（接不接、推谁、谈多少、放弃/挽回）
- **红线：AI 不替人做决策**

### 3.10 上下文工程（Token 预算 20-30K 舒适区，不追 128K）

三种组装方式混合：
1. **结构化任务**（JD拆解、简历解析）→ 硬编码模板，固定 system prompt + 用户输入
2. **半结构化任务**（匹配打分、谈薪建议）→ 从记忆系统检索 Top-N 相关原子推送
3. **开放分析任务**（离职预警、复盘）→ AI 自选需要的数据

预算分配：记忆推送层 ~8-15K + 当前上下文层 ~5-12K + 固定层 ~2K

### 3.11 数据表规模

23 张表（讨论时说"约19张"，实际落地 23）：
用户权限5 / 客户域2 / 岗位域2 / 候选人域4 / 流程域5 / 治理域3 + 质保1 + 面试Offer2

---

## 4. 剩余工作清单（~53 个文件）

### 批次 A：Schemas（13 文件，`backend/schemas/`）
common.py(PageParams/PageResult/MessageResponse) · auth.py · client.py · job.py · candidate.py · application.py · interview.py · offer.py · warranty.py · search.py · report.py · todo.py · memory.py
> Pydantic v2 风格：`model_config = ConfigDict(from_attributes=True)`

### 批次 B：Services（11 文件，`backend/services/`）
| 文件 | 底座 | 核心方法 |
|---|---|---|
| client_service.py | ① | create_client(查重→创建→关联顾问→画像初稿) / update / get / list / generate_profile / check_duplicate |
| job_service.py | ② | create_job / update / get / list / **parse_jd**(JD→AI拆解→profile→写job_requirement) |
| candidate_service.py | ③ | CRUD / **upload_resume**(文件→SHA256去重→存→解析→入库) / **auto_tag**(AI提取标签) / 隔离过滤 |
| application_service.py | ⑤ | create_application / **advance_stage**(13态状态机+合法性校验) / record_event |
| interview_service.py | ⑥ | schedule / update / submit_feedback(结构化归档) |
| offer_service.py | ⑦ | create / update(版本+1) / track_status / 薪资写回 |
| warranty_service.py | ⑧ | create / update_checkpoint(7/30/60/90天) / mark_risk / 尾款状态 |
| report_service.py | ⑨ | generate_delivery_report / generate_internal_review / 飞轮写回memory_atom |
| todo_service.py | 待办引擎 | generate_weekly_todos(扫active application按stage) / reprioritize(客户催↑卡太久↑即将到期↑) |
| memory_service.py | ⑩ | write_atom(自动判tag_level) / query_by_entity / query_by_context / **query_for_ai_task**(按场景组装+token预算) / 五个视图聚合方法 |
| search_service.py | ④ | vector_search / keyword_search / tag_search / **hybrid_search**(0.5向量+0.3关键词+0.2标签) / generate_match_reason |
| keyword_service.py | — | FTS5虚拟表(resume_fts) / index_resume(jieba分词) / search_fts / rebuild_index |

**六大待办分类**：待简历筛选 / 待面试推进 / 待Offer确认 / 待入职确认 / 待质保推进 / 待回款推进

### 批次 C：API 路由（13 文件，`backend/api/`）
auth(login/logout/me) · clients · jobs · candidates(含简历上传) · applications(状态机推进) · interviews · offers · warranty · search · reports · todos · memory · admin(用户管理/审计查询/系统状态)
> `backend/main.py` 的 `register_routes()` 已写好全部 import 和 prefix，**文件名和 router 变量名必须对齐**：
> `from backend.api import auth, clients, jobs, candidates, applications, interviews, offers, warranty, search, reports, todos, memory, admin`，每个模块导出 `router`

### 批次 D：向量库（4 文件，`backend/vectors/`）
milvus_client.py(连接/重连/健康检查/4Collection管理/insert/search/delete/query，search必须支持expr) · embed.py(懒加载，sentence_transformers优先，失败fallback) · chunker.py(semantic_chunker/fixed_chunker/简历专用分段:基本信息-工作经历-项目经历-教育背景-技能证书/JD专用:岗位职责-任职要求-加分项) · collections.py(schema定义 + ensure_collections())

### 批次 E：AI 层（4 + 8 文件，`backend/ai/`）
- llm.py — chat / chat_json，支持 DeepSeek + 公司网关，3次指数退避重试，60s超时，token用量日志，**key从环境变量读不硬编码**
- context.py — build_context(task_type, entity_ids, token_budget=25000)，三种组装方式
- master.py — run_master_cycle / generate_daily_brief / should_notify_human / prioritize
- executor.py — execute_task({application_id, current_stage, next_action, context}) → {status, result, next_stage, need_human_decision}，11种 action handler
- router.py — route_ai_request，管执行AI生命周期
- prompts/ 8个：jd_parse · resume_parse · match_scoring · salary_advice · client_briefing · risk_assessment · review_report · master_daily

**主控AI早报风格**（用户特别认可这个例子）：
> "你有 N 个活跃单子。单B客户昨天催过，建议先看。单A的候选人张三面试通过了，等你确认推不推。单C卡在Offer阶段3天了。"

### 批次 F：前端（1 文件，`backend/static/index.html`）
单文件 HTML+CSS+JS，暗色主题（背景#0f172a / 卡片#1e293b / 文字#e2e8f0 / 强调#22d3ee），中文，最小宽1200px，无框架依赖，图标用 Unicode 或内联 SVG。

页面：登录 / **工作台**(主控AI早报卡片 + 活跃单子卡片网格 + 待办列表 + 数据飞轮5仪表盘) / 客户(列表+新建弹窗+详情展开) / 岗位(列表+JD粘贴→AI拆解→确认) / 候选人(列表+简历拖拽上传→解析→确认入库) / 搜索(语义搜索框+筛选+结果卡片含匹配分数理由风险点) / **流程看板**(按stage分列+卡片拖拽推进+点击展开事件时间线) / 待办(六分类分组) / 报告 / 设置

技术要求：fetch 调 /api/*，token 存 localStorage，401 自动跳登录，所有调用处理错误。

---

## 5. 子智能体任务书（可直接复制使用）

> **上一轮失败原因**：3 个子智能体同时开 + 每个 prompt 数千字 + 主会话上下文已满 → 全部 "did not complete"。
> **本轮建议**：主会话保持干净；一次开 1-2 个；prompt 可以精简（让子智能体自己读骨架文件而不是在 prompt 里复述模型定义）。

### 通用前缀（每个子智能体都要给）

```
项目位置：D:\own-projects\orion\
先读这些已有文件了解约定（不要修改它们）：
  backend/config.py, backend/db/session.py, backend/db/models/*.py（全部）,
  backend/security/*.py, backend/api/deps.py, backend/infra/exceptions.py, backend/main.py
架构文档：C:\Users\qs\.wowooai\agents\default\HANDOFF_ORION.md（读第3节架构共识）
参考项目（向量库封装可抄）：C:\Users\qs\.wowooai\agents\default\temp\agentic\

硬性约束：
1. 全部 async def；import 用 from backend.xxx import yyy；UTF-8
2. 依赖注入 Depends(get_db) / Depends(get_current_user) / require_perm("模块:read|write")
3. 每次写操作调 write_audit 记审计
4. 异常用 NotFoundError/DuplicateError/StateError，不裸 raise HTTPException
5. 简历搜索必须强制注入 purchased_by_client_id 过滤（客户A简历不能出现在客户B结果里）——商业底线
6. Application 状态机转换必须校验合法性，非法转换抛 StateError
7. list 接口支持分页(page/page_size)+排序
8. Schema 用 Pydantic v2：model_config = ConfigDict(from_attributes=True)
9. 文件完整可运行，不留 TODO/pass 占位
10. 写完用 py_compile 验证每个文件语法
```

### 子智能体 A —— Schemas + API 路由 + Services（CRUD 类）
产出：`backend/schemas/*.py`(13) + `backend/api/*.py`(13) + `backend/services/` 中的 client/job/candidate/application/interview/offer/warranty/report/todo（9个）
> 详细字段和方法见本文档第4节批次A/B/C

### 子智能体 B —— 向量库 + 记忆系统 + 匹配搜索
产出：`backend/vectors/*.py`(4) + `backend/services/memory_service.py` + `backend/services/search_service.py` + `backend/services/keyword_service.py` + `backend/api/memory.py` + `backend/api/search.py`
> 详见第4节批次B/D，以及第3.3/3.5/3.6节的隔离与飞轮规则

### 子智能体 C —— AI 层 + 前端
产出：`backend/ai/llm.py` `context.py` `master.py` `executor.py` `router.py` + `backend/ai/prompts/*.py`(8) + `backend/static/index.html`
> 详见第4节批次E/F，以及第3.7/3.9/3.10节

**注意 A/B/C 有交叉**：`api/memory.py`、`api/search.py` 归 B；`services/todo_service.py` 归 A 但依赖 B 的 memory。约定接口签名后再并行，或按 A→B→C 串行。

---

## 6. 沙箱操作坑（**血泪，务必遵守**）

1. **`python -c "..."` 里带反斜杠路径或中文 → 静默失败（无输出，exit 0）**。必须写成 `.py` 脚本文件（放 `C:\Users\qs\.wowooai\agents\default\temp\`）再 `python 绝对路径` 执行。
2. `cd` 在沙箱里行为异常，**一律用绝对路径**。
3. Windows cmd 环境：`env`/`grep`/`find`/`tail`/`head` **都不可用**（`tail` 会让整条命令失败）。用 python 替代。
4. 文件工具（ls/read_file/write_file/glob/grep）**只认虚拟根 `/`**（= agent 工作区 `C:\Users\qs\.wowooai\agents\default`），**不接受 Windows 绝对路径**。读写 `D:\` 必须走 `execute` + python。
5. `bg_start` 起的任务可能从 `bg_output` 列表里消失（docker compose 那次就消失了，但 Milvus 实际起来了）。判断成功要看**端口/文件**，不要只看 bg 状态。
6. 跨盘 `copy` 到工作区会失败 → 用 python `shutil`。
7. 长命令传 `timeout=300`。
8. **子智能体 prompt 过长 + 主会话上下文满 = 全部中断零产出**。分批发，别一次三个大的。

---

## 7. 验收标准（用户的要求，不能降）

用户原话：**"对结果要求高，有一定审美"、"要做好不要半成品"、"交付前必须自己测试验证通过再给"**。

必须做到：
1. `python scripts/init_db.py` 建表+种子成功
2. `uvicorn backend.main:app` 起服务，`/api/health` 返回 ok
3. 13 个 router 全部注册成功（main.py 的 try/except 不能吃掉错误就完事，要真注册上）
4. 登录 → 建客户 → 建岗位(贴JD→AI拆解) → 上传简历(解析+打标签) → 搜索匹配 → 创建推荐 → 推状态机 → 排面试 → 收反馈 → 发Offer → 入职 → 质保 → 复盘，**全链路跑通一遍**
5. 简历隔离实测：客户A的简历在客户B的搜索里**搜不到**
6. 前端能登录、能看到工作台早报、能走完主要流程
7. 主控AI早报真的能生成（用 DeepSeek）
8. 记忆原子真的在写，五个视图真的能聚合出数据

**做完通知用户验收**，给产物路径 + 关键结果数字 + 验证方式。

---

## 8. 待用户确认的决策项（如果新窗口遇到，先问）

1. 前端形式：目前是**纯 HTML 单文件**（快、零依赖、能演示）。用户没明确否掉，但也没确认。如果他想要 React+Vite 正规军，要重做前端。
2. 嵌入模型：torch 没装的话，是先 fallback（TF-IDF/伪向量）跑通流程，还是装 2GB 的 sentence-transformers 一步到位？
3. 部署数据库：开发 SQLite，部署 MySQL（SQLAlchemy ORM 抽象 + Alembic）。pymysql 还没装。

---

## 9. 用户的协作偏好（照做，别踩雷）

- 少废话多干活，结论先行，用数字说话
- 执行型任务**必须真执行**，禁止只描述方案
- 敢说不，方案有问题直说
- **迭代产物一律带版本号新文件名**（`xxx_v2.html`），旧版原地不动；要替换先 `shutil.copy` 出备份。**上次犯过这个错，用户自己捞回来的。**
- 改用户文件前先留副本
- 检索不到就明说"没有"，**不得编造**
- 独立子任务大胆并行开子智能体，成本不是约束（公司环境走人力窝网关，不记个人账）
- 完成后明确给出：产物路径 + 关键结果数字 + 验证方式
- 多步骤任务用小结+表格，避免流水账

---

**接手动作建议**：
1. 读本文档（已读）
2. `pip install pymilvus jieba pytest`，探 torch
3. 读 `D:\own-projects\orion\backend\db\models\*.py` 确认字段
4. 按 A→B→C 顺序开子智能体（或自己写生成脚本批量落盘，上一轮骨架就是这么做的，很稳）
5. 跑通全链路 → 通知用户验收
