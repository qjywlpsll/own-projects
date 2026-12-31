# ORION AI 原生入口 v1 · 主控猎户座 + 底座 AI 执行

**日期**：2026-12-31　**范围**：本地开发环境，先真跑通「谈下客户 → 建档 → 拆 JD 出画像 → 搜人 → 短名单 → 查进度」，再逐步扩底座。

## 1. 入口长什么样

- 打开 http://127.0.0.1:8000/ （登录后默认进入 `#/ai`）：整屏是**深空星图**——会闪的星星、星云、猎户座星座连线。
- 中央是**小猎户**（圆脸小猎人：星星帽、三颗星腰带、小弓；会漂浮、眨眼，思考时抖动发光）。
- 左右两侧（v1.1 起以客户为中心，详见 §9）：**左侧「服务客户」**（客户数、每个客户在招岗位数 + 推进人数、今日待办前 2 条）；**右侧默认「客户进展」**（按客户汇总的服务客户/推进中/今日待办数字 + 每个客户的在招岗位与推进人数/阶段分布）。聊到约面 / Offer / 某客户进展时，右侧**自动切换成对应名单**（约面含结果、Offer 含状态），可点「↺ 回到客户进展」。
- 右下角有一扇发光的**门** →「进入工作台」；原工作台/看板/客户/岗位/候选人/搜索/待办/报告/记忆/设置全部保留；从这些页面侧边栏第一项「AI 主控台」可回到星图。
- 底部是对话框：直接说人话（Enter 发送，Shift+Enter 换行）。「新对话」「历史对话」在右上角。
- **每日首次打开主动汇报**：每个用户每天第一次进入星图页，猎户座先开口：问候 + 今日全局（主控 AI 早报）+ 邀你说第一件事；当天再次进入不再重复播报（`/api/ai/greeting` 按 user+日期 落库 `ai_daily_brief`，只会触发一次）。之后打开会续上最近一次对话。

## 2. 背后架构：主控只派活，底座 AI 干活

```
你 ──说人话──▶ 猎户座（主控 AI：master_agent.py）
                 · 只带：本次对话近 12 条文本 + 底座能力清单（不装业务细节，防漂移）
                 · 理解你要什么 → 拆任务 → 调工具（= 给底座 AI 派活）→ 读结果 → 说人话/追问
                 ▼  tool call + 参数
  客户底座AI · 岗位底座AI · 人才底座AI · 匹配底座AI · 推荐底座AI · 面试底座AI · Offer底座AI · 工作台/待办底座AI
   （capabilities.py：每个能力独立 handler + 只处理自己领域的上下文 + 返回结构化结果/错误）
```

- 主控由 DeepSeek function calling 驱动（`llm.chat_with_tools`），最多 5 轮工具调用；工具结果通过 `role=tool` 回传，主控再组织最终回复。
- 会话落库：`ai_conversation` / `ai_message`（含本轮执行的底座动作 `actions`，前端渲染成「✓ 客户底座AI · 新建客户档案 →」小胶囊，可点击跳对应页面）。
- 写库隔离：每个底座能力在 SAVEPOINT 里执行，某个底座失败不影响已成功的结果；错误以结构化 `{ok:false,error,hint}` 返回给主控，由主控用人话解释原因和建议。
- 上下文控制：发给主控的每轮只包含 system 提示（含能力清单）+ 最近 12 条对话文本 + 本次问题；底座也只看自己需要的数据。不再把整库塞进上下文。

## 3. v1 已接的底座能力（工具）

| 底座 AI | 能力（工具名） | 说明 |
|---|---|---|
| 客户底座AI | `client_create` | 新建客户档案 + 自动生成 AI 客户画像；同名客户自动复用 |
| 客户底座AI | `client_list` | 查已有客户（按关键词） |
| 岗位底座AI | `job_create_from_jd` | 建岗位 + AI 拆 JD 成画像（硬/软要求、风险、必问、结构化要求），保存画像并写向量 |
| 岗位底座AI | `job_list` | 查岗位（按客户过滤） |
| 人才底座AI | `candidate_add_from_text` | 把顾问粘贴的简历文本解析、打标签、写入人才库（AI + 向量） |
| 匹配底座AI | `candidate_search` | 内部人才库混合检索（语义+关键词+标签）；**简历隔离硬约束**：可带 `job_id`（按岗位所属客户自动隔离，推荐）或 `client_id`，只返回该客户购买 + 公共渠道的简历，绝不返回其他客户购买的简历 |
| 推荐底座AI | `application_create` | 把候选人加入岗位推荐短名单（=建推荐单，阶段=简历筛选），自动 AI 匹配打分写理由。**优先用姓名+岗位名+客户名传参**，底座解析 ID 并核对一致性，防止模型张冠李戴 |
| 推荐底座AI | `progress_query` | 按候选人/岗位/客户/单号查推荐进度（当前阶段、停留天数、下一步、最近事件） |
| 推荐底座AI | `application_detail` | 某张推荐单详情（匹配理由、面试/Offer/质保数量、最近事件） |
| 工作台底座AI | `workbench_status` | 今日全局：活跃单子/在招岗位/活跃客户/待办 Top/需要关注 |
| 客户底座AI | `client_progress` | 客户进展：按客户（或全部客户）汇总在招岗位/推荐人数/推进中/阶段分布 + 名单摘要；返回右侧面板 `client_progress` |
| 面试底座AI | `interview_list` | 约面名单与结果：按客户/关键词查面试（轮次、面试官、时间、状态结果、均分、顾虑）+ 统计；返回右侧面板 `interviews` |
| Offer底座AI | `offer_list` | Offer 名单与状态：按客户/状态/关键词查 Offer（薪资、状态、时间）+ 统计；返回右侧面板 `offers` |

## 4. 主控行为规则（写进 system prompt）

- 缺关键信息先问、别猜（没客户名 → 问；有客户名没 JD → 先建档再要 JD；要搜人没岗位/画像 → 问清或先拆 JD）；一次最多问 2-3 个关键问题。
- 典型流程：`client_create` → `job_create_from_jd` → 汇报画像要点 + 问要不要搜人 → `candidate_search` → 汇报前几名+风险+问要不要进短名单 → 用户点名 → `application_create` 汇报阶段+匹配分。
- 只有用户明确点名/确认要加谁时才调用 `application_create`，不擅自把搜到的人都建单。
- **客户为中心**：我们服务的是客户（企业），不是候选人。汇报与查询以客户为主语：客户 → 岗位 → 候选人/进展；客户名/岗位名写全。
- **事实问题必须调工具**：多少/有哪些/待办/进度/状态 → 调 `workbench_status` / `progress_query` / `application_detail` / `client_list` / `job_list` / `client_progress` / `interview_list` / `offer_list` 并以其返回为准，不靠记忆编数字。**即使重复问同一个问题也必须重新调工具**——右侧面板切换依赖工具返回的 `panel`。
- **边界如实**：没有对外沟通能力（不能发微信/飞书/企微/短信/邮件、不能打电话/做承诺）；面试、Offer 谈薪、见客户/候选人沟通由顾问本人完成；系统没有的（BOSS/猎聘抓简历等）直说做不到并给替代方案。
- 系统里有但对话 v1 未接的（阶段推进、面试排期/反馈的写入、Offer 发放/谈薪、质保回访、复盘报告、待办菜单）→ 告诉顾问去对应页面操作，不假装能做，也不说系统没有。**约面名单与结果、Offer 名单与状态、客户进展**的只读查询已接入（见 §9）。
- 出错时用大白话说明原因 + 给建议，不迁就；不承诺「我可以帮你推进阶段」（v1 没有推进工具）。

## 5. 实测记录（2026-12-31 晚）

**首次打开**（admin）：星图 + 小猎户 + 两侧待办(5)/推进中(4) + 每日首次主动早报（DeepSeek 生成，首次返回 `first_open_today=true`，第二次 `false`）。
**浏览器（真实点击/输入）**：
1. 输入「我刚谈下一个客户，叫成都青岚智能科技有限公司…招高级 Python 后端工程师（AI 方向）…JD…」→ 主控调 `client_create`（客户 #3，AI 画像）+ `job_create_from_jd`（岗位 #3，AI 拆出 8 条硬性要求/软性/风险/必问，画像保存+向量）→ 回复「客户和岗位都建好了…要不要我去人才库搜人？」
2. 「先帮我搜一下人才库」→ `candidate_search` → 孙悦 84.9 分排第一，其余 Java 背景被点名为语义误召回 → 问要不要加短名单。
3. 「把孙悦加入这个岗位的推荐短名单」→（修复 ID 错配后）`application_create` 按姓名解析 → 单 #8 孙悦 → 简历筛选，AI 匹配 78 分；右侧「推进中」实时变为 4 条。
4. 「今天有什么要处理的？」→ `workbench_status` → 4 活跃单/3 在招/3 客户/待办与建议（事实来自工具）。
5. 「孙悦现在到哪一步了？」→ `progress_query` → 推荐单 #8 · 简历筛选 · 停留 0 天 · 下一步（准确）。
6. 门 → 工作台（侧边栏有「AI 主控台」，可回）；新对话 → 欢迎态 + 建议 chips；历史对话 → 可打开恢复；「不给我发微信/不会跳阶段」等边界问答符合预期（文本测试）。

**文本接口实测**（早期）：仅打招呼不调工具；「帮我给李明发个微信约明天下午面试」→ 明确拒绝并说明边界；「系统能不能自动去 BOSS 直聘抓简历」→ 明确不能并给替代方案；「把李明的单子直接跳到已完成」→ 拒绝并解释状态机与正确路径。

## 6. 本轮发现并修掉的问题

| # | 问题 | 修复 |
|---|---|---|
| 1 | 主控调 `candidate_search` 报 `IllegalStateChangeError: close() can't be called here`（底座能力在 SAVEPOINT 里，`hybrid_search` 用 `asyncio.gather` 并发使用同一 AsyncSession） | `hybrid_search` 改为三路串行 await |
| 2 | `progress_query` 报 `ImportError: next_stages`（从 schema 导入，实际在 service） | 改从 `application_service` 导入 |
| 3 | **主控把孙悦的 candidate_id 猜成 1 → 建错单（李明→Python 岗）** | `application_create` 改为**按姓名解析**（candidate_name + job_title + client_name），同时传 ID 时核对一致性，不一致直接拒绝；清理错单；system prompt 禁止编造 ID；实测重跑正确建单 |
| 4 | 主控对「今天有什么要处理的」曾凭上下文编出「在招岗位 3」等未调工具的数字 | prompt 增加硬规则：事实问题必须调对应查询工具并以返回为准；实测调用了 `workbench_status` |
| 5 | 主控回复「确认后我这边可以帮你推进到意向确认」（v1 没有推进工具） | prompt 明确：不承诺可推进阶段，请顾问到看板操作 |
| 6 | 同一对话里重复问「约面」时，模型凭历史直接回答、不再调工具 → 右侧面板不切换 | prompt 增加硬规则：重复提问也必须重新调用查询工具，面板切换依赖工具返回的 `panel`；浏览器实测切到「约面 · 成都云栈科技有限公司」/「Offer · 成都云栈科技有限公司」 |
| 7 | 简历隔离此前只靠可选 `client_id`，主控可能不传 → 退化成只搜公共库或口径不清 | `candidate_search` 新增 `job_id`（由岗位反推所属客户，最推荐）；`client_id` 与 `job_id` 都传必须一致；prompt 硬约束「为某客户岗位搜人必须带 job_id 或 client_id」；专项测试 10/10 PASS（见 §9.4） |

## 7. 未接 / 下一步（按优先级）

1. **把其余底座接进对话**：推荐阶段推进（确认意向/推荐/面试/Offer/入职/质保/关单）、面试排期与反馈（写入）、Offer 发放与谈薪、质保回访、复盘报告、待办操作、记忆检索/写入——每个都按「底座能力 + 权限/确认级别」加进 capabilities.py + 能力清单。推进类能力应加确认级别（人裁定）。（约面/Offer/客户进展的只读查询已在 v1.1 接入，见 §9）
2. **外部沟通 AI（后续阶段）**：等微信/飞书/企微接入后，单独做「沟通底座AI」，人只负责裁定；当前不实现。
3. 主控主动巡检（定时扫描：快到期/客户催/卡住的单，主动在星图或待办里找你）。
4. 多轮任务状态（如「继续刚才青岚岗位的搜人」目前靠会话历史 + 模型理解，未落结构化任务单）。
5. 前端细节：长对话自动滚动/折叠、表格化渲染（当前 `**粗体**` 渲染，Markdown 表格按文本显示）。**语音输入**：已与用户确认放到明天（下一轮）实现，本轮不做。

## 8. 相关文件

- 后端：`backend/ai/capabilities.py`（底座能力清单+执行器）、`backend/ai/master_agent.py`（主控对话/每日早报/会话）、`backend/ai/llm.py`（chat_with_tools）、`backend/api/ai.py`（/api/ai/*）、`backend/db/models/ai_chat.py`（ai_conversation/ai_message/ai_daily_brief）
- 前端：`backend/static/index.html`（「AI 主控台」页面 `#/ai`、星图 canvas、小猎户 SVG、左右侧栏、门、历史/新对话；默认入口改为 `#/ai`；侧边栏新增「AI 主控台」）
- 截图：`docs/screenshots/ai_star_v1.png`（v1.1 首次打开+主动早报，左服务客户/右客户进展）、`ai_star_welcome.png`（新对话欢迎态）、`ai_star_chat_created.png`（聊出客户+岗位+画像）、`ai_star_chat_workflow.png`（搜人/短名单/进度）、`ai_star_panel_interviews.png`（问约面 → 右侧切到约面名单+结果）、`ai_star_panel_offers.png`（问 Offer → 右侧切到 Offer 名单+状态）
- 接口：`POST /api/ai/chat {message, conversation_id?}`、`GET /api/ai/greeting`、`GET /api/ai/conversations`、`GET /api/ai/conversations/{id}`

## 9. v1.1（2026-12-31 第二轮反馈：客户视角 · 动态面板 · 简历隔离）

### 9.1 四条反馈与处理

| # | 反馈 | 处理 |
|---|---|---|
| 1 | 审美勉强过关；内容应以客户为准（服务客户，不是服务候选人） | 左侧改为「服务客户」、右侧默认「客户进展」（按客户汇总）；主控 system prompt 增加「客户为中心」：汇报与查询以客户为主语（客户 → 岗位 → 候选人/进展），客户名/岗位名写全；新增 `client_progress` 工具 |
| 2 | 对话要有语音输入，**明天实现** | 本轮不做，已排到下一轮（见 §7 第 5 条） |
| 3 | 对话里问「给 xx 客户推荐的候选人有多少约面了」→ 右侧切成约面（含结果）；问「已经发 offer 的有几个」→ 展示 Offer | 新增只读工具 `interview_list` / `offer_list`；工具返回 `panel`，`/api/ai/chat` 响应带 `panel`（最后一次 ok 的 panel 生效）；前端收到后把右侧栏切换成对应面板：统计卡 + 名单项（状态/结果/分数/薪资/时间/顾虑）+「↺ 回到客户进展」；新对话/打开历史对话重置回默认「客户进展」 |
| 4 | 每个客户买的简历要隔离，A 客户买的简历 B 客户的岗位不能搜到（否则是数据泄露事故） | 隔离在检索层强制（`hybrid_search` filter：`purchased_by_client_id` 为空=公共 或 =当前客户，才可见）；`candidate_search` 新增 `job_id`（由岗位反推客户，最推荐），`job_id` 与 `client_id` 都传必须一致；prompt 硬约束搜人必须带 `job_id`/`client_id`；跨客户推荐在 `application_service` 层被拒绝（422）。专项测试 10/10 PASS（§9.4） |

### 9.2 右侧动态面板

- 默认：`✦ 客户进展`（按客户汇总：在招岗位 / 推进人数 / 阶段分布；顶部三格：服务客户 3 · 推进中 4 · 今日待办 5）。
- 问约面（例：`给成都云栈科技推荐的候选人有多少约面了？`）→ 右侧 `✦ 约面 · 成都云栈科技有限公司`，统计：约面候选人 3 · 面试场次 3 · 通过 2 · 未通过 1 · 待面/进行中 0；名单：陈浩（未通过，均分 3.33）、周婷（通过，4.0）、李明（通过，4.33），每项含岗位、面试官、时间、顾虑。
- 问 Offer（例：`已经发offer的有几个？`）→ 右侧 `✦ Offer · 成都云栈科技有限公司`，统计：Offer 总数 1 · 已接受 1 · 已发送待回复 0 · 已拒绝/撤回 0 · 草稿 0；名单：李明 → 高级 Java 后端工程师（支付结算方向）· 39K × 14 薪 · 已接受。
- 问某客户进展（例：`成都云栈科技现在进展怎么样？`）→ 右侧 `✦ 客户进展 · 成都云栈科技有限公司`；问 `所有客户现在什么情况？` → 全部客户汇总。
- 机制：能力执行结果带 `panel`（`interviews` / `offers` / `client_progress` / `clients`）；主控 `run_master_chat` 收集最后一块 `panel` 随响应返回；前端 `FORMS['ai-chat']` 收到后 `a.panel = res.panel` 并重绘右栏。没有新面板的普通回复不会清掉当前面板。
- 限制：面板只跟随**本轮工具返回**；工具是只读（不推进阶段、不发 Offer）；不带客户名时 `interview_list` / `offer_list` 查全部客户并在副标题标注「全部客户」；`client_progress` 不传客户为全部客户汇总。

### 9.3 客户视角的查询工具

| 工具 | 参数 | 返回 |
|---|---|---|
| `client_progress` | `client_name?` / `client_id?` | 每客户：在招岗位数、总推荐数、推进中、各阶段人数、约面场次、名单项（候选人→岗位，阶段/匹配分等）；附文本 summary |
| `interview_list` | `client_name?` / `client_id?` / `keyword?` | 面试名单（候选人、岗位、客户、轮次、面试官、时间、状态结果、均分、顾虑）+ 统计（约面候选人/面试场次/通过/未通过/待面进行中）；状态映射：scheduled 待面试、started 面试中、completed 已完成、cancelled 已取消、no_show 未到场、passed 通过、failed 未通过 |
| `offer_list` | `client_name?` / `client_id?` / `status?` / `keyword?` | Offer 名单（候选人、岗位、客户、薪资、状态、时间）+ 统计（总数/已接受/已发送待回复/已拒绝撤回/草稿）；状态映射：draft 草稿、sent 已发送、accepted 已接受、rejected 已拒绝、withdrawn 已撤回、expired 已过期、negotiating 谈判中、modified 已修改 |

### 9.4 简历隔离：机制与测试证据

- 机制：`purchased_by_client_id` 是候选人归属（`NULL` = 公共/自有渠道；非空 = 某客户购买）。检索层强制过滤：**当前客户视角 = 公共 + 本客户购买**；无客户视角 = 仅公共；任何视角都不返回其他客户购买的简历。
- 入口：`candidate_search` 新增 `job_id`（按岗位反推所属客户，最推荐）或 `client_id`；两者都传且不一致 → 直接报错；两者都不传 → 只搜公共渠道（并在 note 中说明）。主控 prompt 硬约束：为某客户岗位搜人必须带 `job_id`（优先）或 `client_id`。
- 跨客户推荐：`application_service` 层校验「候选人的简历属于客户 X，不能推荐给客户 Y 的岗位」→ 422 `INVALID_STATE`。
- 专项测试（临时脚本，临时上传 2 份专属简历 → 测完删除并清 Milvus 向量）：**10 / 10 PASS**
  1. 客户1视角搜专属 A → 命中 A
  2. 客户3视角搜 A 文案 → 不含 A
  3. 客户3视角搜专属 B → 命中 B
  4. 客户1视角搜 B 文案 → 不含 B
  5. 无客户视角（只公共）→ 不含 B
  6. 无客户视角 → 不含 A
  7. 跨客户推 B（青岚专属）→ 岗位1（云栈）被拒 422 `候选人 #8 的简历属于客户 #3，不能推荐给客户 #1 的岗位`
  8. 底座 AI `candidate_search(job_id=1)` 不含 B
  9. 底座 AI `candidate_search(job_id=3)` 命中 B
  10. 底座 AI `candidate_search(client_id=3)` 命中 B
- 测试数据已清理：候选人 7/8 软删除（`is_deleted=1`）、向量已从 Milvus 删除。

### 9.5 本轮实测记录（2026-12-31 晚）

- 文本接口：`给成都云栈科技推荐的候选人有多少约面了？` → `interview_list`，面板 `interviews`（3/3/通过2/未通过1/待面0）；`已经发offer的有几个？` → `offer_list`，面板 `offers`（1 · 已接受1）；`成都云栈科技现在进展怎么样？` → `client_progress`；`所有客户现在什么情况？` → 3 客户、推进中 4；`帮成都青岚智能科技的高级 Python 后端工程师（AI 方向）岗位搜一下…` → `job_list` + `candidate_search`（孙悦 82.2 第一）。
- 浏览器（ego 工具真实输入）：新对话 → 问约面 → 右侧切到「约面 · 成都云栈科技有限公司」（`ai_star_panel_interviews.png`）；接着问「已经发offer的有几个？」→ 右侧切到「Offer · 成都云栈科技有限公司」（`ai_star_panel_offers.png`）；左侧「服务客户」（3 客户 + 今日待办 5）与默认右侧「客户进展」正常；`ai_star_v1.png` 已用新布局重拍。
- 数据状态：AI 对话/早报表已清空（`ai_message` / `ai_conversation` / `ai_daily_brief` = 0），admin 当天首次打开会重新触发主动早报；业务数据保留（3 客户、3 岗位、8 推荐单：1 completed / 2 withdrawn / 3 failed / 4 intent_confirmed / 5 withdrawn / 6、7 screening / 8 孙悦→青岚岗位 screening；3 场面试、1 个已接受 Offer）。
- 环境：`/api/health` ok（milvus true、ai_enabled true、deepseek-chat）；服务运行中；`AI_MASTER_V1.md` / `README.md` 已同步更新。
