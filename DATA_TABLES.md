# ORION 数据表清单（数据底座）

> 2027-01-01 快照 · 数据源：`data/orion.db`（SQLite） + Milvus 向量库（localhost:19530）

## 1. 在哪里看

| 方式 | 路径 | 说明 |
|---|---|---|
| **系统内（推荐）** | 登录 → 侧边栏 **数据底座 → 数据表**（`#/tables`） | 列出全部 26 张可读表（25 张业务表 + 1 张 FTS5 全文索引虚拟表），按 7 组分类；每张表显示行数、字段数、用途；点开任意表看**字段定义 + 最近 50 行数据**；`user.password_hash`、`login_session.token` 脱敏为 `••••••`；只读；需管理员权限（`admin:audit`）。页面顶部同时显示 4 个 Milvus 向量集合的条数 |
| 系统内（旧入口） | 侧边栏 → **系统设置 → 系统统计** | 只显示 9 个核心数量（用户/客户/岗位/候选人/推荐流程/面试/Offer/质保/审计日志）+ 向量库状态 |
| 系统内（记忆） | 侧边栏 → **记忆系统** | 五个视图按客户/岗位/候选人/推荐单/系统聚合展示 `memory_atom` |
| 直接看库 | `data/orion.db` | 用 DB Browser for SQLite 打开；或脚本：`import sqlite3; c=sqlite3.connect('data/orion.db'); c.execute("select name from sqlite_master where type='table'").fetchall()` |
| 接口 | `GET /api/admin/tables`、`GET /api/admin/tables/{name}?limit=50` | 管理员 token；只读；表名白名单校验；不存在的表/影子表/`sqlite_master` 一律 404；顾问无权限 403 |

> 提示：`data/` 已在 `.gitignore` 中，GitHub 仓库不含数据库文件与上传简历；克隆后运行 `python tests/reset_demo.py` 可重建演示库。

## 2. 总览

- SQLite 实际表：**31 张** = 25 张业务表 + 1 张 FTS5 虚拟表（`resume_fts`）+ 5 张 FTS5 内部影子表（`resume_fts_config/content/data/docsize/idx`，不在页面展示）。
- 页面清单：**26 张**（25 业务表 + 1 虚拟表），当前合计 **约 520 行**（2027-01-01 快照，实时数以页面为准）。
- 另有 **4 个 Milvus 向量集合**（语义检索，不是表）。

## 3. 数据表清单（按业务分组）

### 3.1 客户与岗位（4 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `client` | 客户 | 16 | 3 | 客户档案：名称、行业、规模、城市、地址、网站、描述、状态、归属顾问、`profile_summary` AI 画像摘要、`profile_tags` 画像标签（JSON）、软删标记 |
| `client_contact` | 客户联系人 | 11 | 1 | 联系人：姓名、职位、电话、邮箱、微信、是否主联系人、备注 |
| `job` | 岗位 | 17 | 3 | 所属客户、标题、部门、城市、HC、状态、薪资范围（min/max/薪数）、`jd_raw` JD 原文、`profile` AI 岗位画像（JSON）、归属顾问 |
| `job_requirement` | 岗位要求 | 8 | 41 | 从 JD 拆出的要求：分类、内容、权重、是否必须 |

### 3.2 候选人与简历（5 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `candidate` | 候选人 | 23 | 8 | 姓名、电话、邮箱、性别、出生日期、城市、当前公司/职位、年限、学历、院校、当前/期望薪资、状态、来源渠道、归属顾问、**`purchased_by_client_id`（简历归属客户；NULL=公共）**、摘要、软删标记 |
| `resume_file` | 简历文件 | 14 | 8 | 上传路径、文件名、文件哈希、大小、类型、`parsed_text` 解析文本、解析状态/时间、向量化状态、归属客户 |
| `candidate_tag` | 候选人标签 | 9 | 106 | 标签键值、置信度、来源（AI/人工）、是否人工确认 |
| `resume_view` | 简历查看记录 | 7 | 0 | 简历查看审计：查看人、候选人、关联岗位、用途 |
| `resume_fts` | 简历全文索引（FTS5 虚拟表） | 3 | 8 | 简历文本关键词检索（FTS5）；由 5 张 `resume_fts_*` 影子表支撑 |

### 3.3 推荐流程（2 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `application` | 推荐单 | 15 | 8 | 候选人在某岗位的推进：阶段、状态、优先级、`match_score` AI 匹配分、`match_reason` 匹配理由、`match_details` 匹配明细（JSON）、期望薪资、Offer 薪资、备注 |
| `application_event` | 推荐流程事件 | 11 | 50 | 流转事件：事件类型、`from_stage`→`to_stage`、操作者类型/ID、说明、元数据（JSON） |

### 3.4 面试 / Offer / 质保（3 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `interview` | 面试 | 13 | 3 | 轮次、面试官、时间、地点/会议链接、状态、`feedback` 结构化反馈（JSON，含评分/结果/顾虑）、反馈原文 |
| `offer` | Offer | 15 | 1 | 版本、基本薪资、薪数、奖金、股权、福利、入职日期、状态、发送/回复时间、备注 |
| `warranty` | 质保 | 15 | 1 | 质保天数、起止日期、状态、回访检查点（JSON）、风险等级/信号、尾款状态与金额 |

### 3.5 记忆与 AI（4 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `memory_atom` | 记忆原子 | 17 | 101 | 按 `entity_type`（client/job/candidate/application/system）+ `entity_id` 沉淀：类型、内容、结构化数据、标签层级、来源、关联推荐单/岗位/客户、是否确认、向量化状态 |
| `ai_conversation` | AI 对话 | 5 | 2 | 主控 AI 会话：用户、标题、时间 |
| `ai_message` | AI 对话消息 | 7 | 6 | 角色（user/assistant）、内容、本轮执行的底座动作（JSON） |
| `ai_daily_brief` | 每日早报 | 7 | 2 | 用户+日期唯一定位的一份早报：对应会话、早报内容、时间 |

### 3.6 账号与权限（6 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `user` | 用户 | 10 | 2 | 用户名、`password_hash`（页面脱敏）、显示名、电话、邮箱、启用/超级管理员标记 |
| `role` | 角色 | 6 | 2 | 角色名、说明、数据范围（all/self） |
| `permission` | 权限 | 6 | 20 | 权限点 code、名称、模块 |
| `user_role` | 用户角色关联 | 3 | 2 | 用户 ↔ 角色 |
| `role_permission` | 角色权限关联 | 2 | 38 | 角色 ↔ 权限 |
| `login_session` | 登录会话 | 9 | 22 | `token`（页面脱敏）、过期时间、IP、User-Agent、是否吊销 |

### 3.7 系统与审计（2 张）

| 表名 | 中文名 | 字段 | 行数 | 用途 / 关键字段 |
|---|---|---|---|---|
| `audit_log` | 审计日志 | 10 | 82 | 操作人、动作、资源类型/ID、详情（JSON）、IP、操作者类型、时间 |
| `rate_limit` | 限流计数 | 6 | 0 | 限流 key、计数、窗口开始/秒数、上限 |

## 4. Milvus 向量集合（4 个，语义检索用）

| 集合名 | 含义 | 条数（快照） | 主要字段 |
|---|---|---|---|
| `resume_chunks` | 简历正文 + 候选人标签 切块 | 30 | candidate_id、resume_file_id、chunk_index、text、`purchased_by_client_ids`（隔离用）、vector |
| `job_chunks` | JD + 岗位画像 切块 | 6 | job_id、client_id、text、vector |
| `client_profile` | 客户画像 切块 | 0 | client_id、text、vector |
| `feedback_patterns` | 面试反馈 + 离职原因 切块 | 0 | application_id、job_id、client_id、feedback_type、text、vector |

> 本机 Milvus 里若还有其它项目的集合（如 `kb_chunks`、`myrsi_kb_*`），不属于 ORION，系统统计已只统计以上 4 个。

## 5. 说明

- 表结构定义在 `backend/db/models/`（SQLAlchemy ORM）；建表与种子账号：`scripts/init_db.py`；演示数据重建：`tests/reset_demo.py`。
- 数据表页面只读：仅 `GET /api/admin/tables` 与 `GET /api/admin/tables/{name}` 两个接口，无写接口；单表最多返回最近 50 行（`limit` 可调 1–200，按 rowid 倒序）。
- 脱敏列：`user.password_hash`、`login_session.token`（后端脱敏后再返回，不是前端遮挡）。
- 快照时间 2027-01-01；`login_session`、`ai_*`、`audit_log` 等会随使用继续增长，实时数量以「数据底座 → 数据表」页面为准。
