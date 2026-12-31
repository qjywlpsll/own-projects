r"""ORION 模拟招聘演练：以「招聘顾问（人）」身份，用一份模拟招聘信息走完九步全链路。

前置：已重置演示数据并启动服务（http://127.0.0.1:8000）
运行：.venv/Scripts/python.exe tests/simulate_case.py
输出：控制台 + logs\simulate_case.log + logs\simulate_case_trace.json
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
LOG_FILE = ROOT / "logs" / "simulate_case.log"
TRACE_FILE = ROOT / "logs" / "simulate_case_trace.json"
LOG_FILE.parent.mkdir(exist_ok=True)

BASE = "http://127.0.0.1:8000"
c = httpx.Client(base_url=BASE, timeout=300.0)
H: dict[str, str] = {}
TRACE: dict = {}
_log_lines: list[str] = []


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    _log_lines.append(line)


def human(msg: str) -> None:
    log("👤【顾问】" + msg)


def ai(msg: str) -> None:
    log("🤖【AI】" + msg)


def flush_log() -> None:
    LOG_FILE.write_text("\n".join(_log_lines), encoding="utf-8")
    TRACE_FILE.write_text(json.dumps(TRACE, ensure_ascii=False, indent=2), encoding="utf-8")


def req(method: str, path: str, *, expect: tuple[int, ...] = (200, 201), **kw):
    r = c.request(method, path, headers=H, **kw)
    if r.status_code not in expect:
        log(f"❌ {method} {path} -> {r.status_code}: {r.text[:800]}")
        flush_log()
        raise SystemExit(1)
    return r.json() if r.content else None


def advance(app_id: int, to_stage: str, reason: str) -> dict:
    res = req("POST", f"/api/applications/{app_id}/advance", json={"to_stage": to_stage, "reason": reason})
    log(f"   ↳ 阶段推进：{res['from_stage_name']} → {res['to_stage_name']}（{reason[:40]}…）")
    return res


def add_event(app_id: int, content: str, event_type: str = "human_decision") -> None:
    req("POST", f"/api/applications/{app_id}/events",
        json={"event_type": event_type, "content": content, "actor_type": "human"})


def write_atom(**kw) -> None:
    body = dict(kw)
    body.setdefault("source", "human")
    body.setdefault("tag_level", "long_term")
    body.setdefault("atom_type", "decision")
    body.setdefault("is_confirmed", True)
    req("POST", "/api/memory/atoms", json=body)


# ─────────────────────────────────────────────────────────────────
# 模拟数据
# ─────────────────────────────────────────────────────────────────
CLIENT = {
    "name": "成都云栈科技有限公司",
    "industry": "互联网 / 金融科技",
    "scale": "200-500人",
    "city": "成都",
    "address": "成都市高新区天府三街",
    "website": "https://yunzhan.example.com",
    "description": "面向中小银行与消费金融机构提供支付结算 SaaS 与风控系统；自研统一支付网关与清结算平台。",
    "contacts": [{"name": "王敏", "title": "招聘经理", "phone": "028-00001234", "email": "wangmin@yunzhan.example.com", "is_primary": True}],
}

JD_TEXT = """【招聘委托】成都云栈科技有限公司 · 支付科技部
岗位名称：高级 Java 后端工程师（支付结算方向）
部门：支付科技部
工作地点：成都·高新区
招聘人数：2 人
薪资范围：30K–45K × 14薪（优秀可上浮至 46K）
到岗要求：1 个月内

岗位职责：
1. 负责支付清结算核心系统的架构设计、开发与迭代；
2. 主导支付渠道接入、资金路由、对账与差错处理模块；
3. 负责高并发、幂等、分布式事务等关键技术方案落地；
4. 保障系统稳定性，参与线上故障排查与性能优化。

任职要求：
1. 本科及以上学历，5 年以上 Java 后端开发经验；
2. 精通 Spring Boot、Spring Cloud、MySQL、Redis、Kafka；
3. 熟悉分布式事务与微服务架构，有支付/清结算或银行核心系统经验者优先；
4. 沟通协作良好，能承受支付系统上线窗口期的工作节奏。

加分项：
1. 有三方支付渠道接入或银行核心系统经验；
2. 有高并发（1000 TPS 以上）系统经验；
3. 有 2-3 人小团队带教经验。

备注：支付系统重构项目，业务节奏较快，有上线窗口压力。HR 表示支付/清结算经验实际为硬性要求。
"""

RESUMES = {
    "李明": {
        "file": "李明_高级Java_支付清结算.txt",
        "channel": "内部推荐",
        "text": """姓名：李明
电话：13800001001
邮箱：liming@example.com
工作年限：7年
学历：本科
毕业院校：电子科技大学
城市：成都
期望薪资：40k
个人简介：7 年 Java 后端开发经验，近 4 年专注支付清结算领域，高级 Java 工程师。熟悉 Spring Boot、Spring Cloud、MySQL、Redis、Kafka、分布式事务、微服务架构；主导过支付渠道接入、资金路由与对账系统重构，有高并发系统实战经验。

工作经历
2021.03-至今 成都某支付科技有限公司 高级 Java 工程师
负责支付清结算核心系统：主导渠道接入与资金路由重构，日均交易量 120 万笔，峰值 1800 TPS；设计幂等与分布式事务方案，对账差错率降到万分之一以下。

2018.07-2021.02 成都某电商公司 Java 工程师
参与订单与促销系统开发，使用 Spring Boot、MySQL、Redis、Kafka，支撑大促流量。

项目经历
统一支付网关重构：接入 12 家支付渠道，抽象渠道路由；使用 Spring Cloud + Kafka 实现异步对账，清结算时效从 T+2 缩短到 T+1。
支付对账平台：设计差错自动识别与补单流程，日处理 300 万条流水。

技能证书
Java、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、微服务、分布式事务、支付清结算、对账、渠道接入、高并发
""",
    },
    "周婷": {
        "file": "周婷_高级Java_金融支付.txt",
        "channel": "猎聘",
        "text": """姓名：周婷
电话：13800001002
邮箱：zhouting@example.com
工作年限：6年
学历：硕士
毕业院校：四川大学
城市：成都
期望薪资：42k
个人简介：6 年 Java 后端经验，金融科技公司高级工程师，熟悉支付、对账、清结算、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、高并发系统。

工作经历
2020.07-至今 成都某金融科技公司 高级 Java 工程师
负责聚合支付与对账平台，对接第三方支付渠道 8 家，日交易 60 万笔；主导对账性能优化。

2018.09-2020.06 某互联网公司 Java 工程师
参与会员与订单系统开发，使用 Spring Boot、MySQL、Redis。

项目经历
聚合支付渠道管理平台：统一接入 8 家渠道，支持渠道路由与限额管理。
自动对账平台：Kafka 异步流水对账，差错自动生成工单。

技能证书
Java、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、微服务、支付、对账、清结算、高并发
""",
    },
    "陈浩": {
        "file": "陈浩_Java架构师_银行核心.txt",
        "channel": "猎头推荐",
        "text": """姓名：陈浩
电话：13800001003
邮箱：chenhao@example.com
工作年限：8年
学历：本科
毕业院校：重庆大学
城市：成都
期望薪资：46k
个人简介：8 年 Java 后端经验，银行 IT 子公司 Java 架构师，熟悉银行核心系统、支付渠道接入、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、分布式事务、架构设计。

工作经历
2017.06-至今 某银行 IT 子公司 Java 架构师
负责银行核心系统与支付渠道接入，主导传统架构向分布式架构迁移；熟悉银行内部审批与合规流程。

2015.07-2017.05 某软件公司 Java 工程师
参与银行信贷系统开发。

项目经历
银行核心系统分布式化改造：将集中式核心模块拆分，引入 Spring Cloud 与 Kafka。
支付渠道接入平台：对接 6 家银行与三方渠道。

技能证书
Java、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、分布式事务、微服务、银行核心系统、支付渠道接入、架构设计
""",
    },
    "赵磊": {
        "file": "赵磊_Java工程师_4年.txt",
        "channel": "智联招聘",
        "text": """姓名：赵磊
电话：13800001004
邮箱：zhaolei@example.com
工作年限：4年
学历：本科
毕业院校：成都理工大学
城市：成都
期望薪资：28k
个人简介：4 年 Java 后端开发经验，熟悉 Spring Boot、MySQL、Redis、微服务，参与电商订单系统开发。

工作经历
2022.07-至今 成都某电商公司 Java 工程师
负责订单中心与库存系统开发，使用 Spring Boot、MySQL、Redis。

项目经历
订单中心重构：拆分订单查询与库存扣减服务。
技能证书
Java、Spring Boot、MySQL、Redis、微服务
""",
    },
    "孙悦": {
        "file": "孙悦_Python后端_数据.txt",
        "channel": "官网投递",
        "text": """姓名：孙悦
电话：13800001005
邮箱：sunyue@example.com
工作年限：6年
学历：本科
毕业院校：西南财经大学
城市：成都
期望薪资：35k
个人简介：6 年 Python 后端与数据分析经验，熟悉 Python、FastAPI、Django、PostgreSQL、Redis、数据分析、机器学习。

工作经历
2019.07-至今 成都某数据科技公司 高级 Python 工程师
负责数据服务与风控模型 API，使用 FastAPI、PostgreSQL、Redis。

项目经历
风控模型服务平台：为金融客户提供实时评分 API。
技能证书
Python、FastAPI、Django、PostgreSQL、Redis、数据分析、机器学习
""",
    },
    "王凯": {
        "file": "王凯_Java_支付渠道.txt",
        "channel": "内部推荐",
        "text": """姓名：王凯
电话：13800001006
邮箱：wangkai@example.com
工作年限：5年
学历：本科
毕业院校：电子科技大学
城市：成都
期望薪资：38k
个人简介：5 年 Java 后端开发经验，做过支付渠道接入与订单系统，熟悉 Java、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、微服务、高并发。

工作经历
2021.07-至今 成都某电商公司 Java 工程师
负责支付渠道接入与订单支付链路，日均处理订单 30 万笔。

项目经历
支付渠道接入平台：统一封装三方支付渠道，支持重试与对账。
技能证书
Java、Spring Boot、Spring Cloud、MySQL、Redis、Kafka、微服务、支付渠道接入、高并发
""",
    },
}


def main() -> None:  # noqa: PLR0915
    # ── 0. 登录 ──
    log("════════ ORION 模拟招聘演练开始（2026-12-31）════════")
    tok = c.post(f"{BASE}/api/auth/login", json={"username": "admin", "password": "admin123"}).json()["access_token"]
    H["Authorization"] = f"Bearer {tok}"
    health = req("GET", "/api/health")
    log(f"系统健康：{health}")
    TRACE["health"] = health

    # ─────────────────────────────────────────────────────────────
    # Step 01 见客户 · 判断接不接
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 01 · 见客户（判断接不接） ═══")
    human("客户「成都云栈科技」王敏来电：支付系统重构，急招 2 名高级 Java（支付结算方向），预算 30-45K×14。先建档、看画像与合作历史，再决定接单。")
    cl = req("POST", "/api/clients", json=CLIENT)
    client_id = cl["id"]
    TRACE["client_id"] = client_id
    log(f"  新建客户 #{client_id}：{cl['name']}")
    prof = req("POST", f"/api/clients/{client_id}/profile", json={"use_ai": True, "persist": True})
    ai(f"客户画像（{prof.get('generated_by')}）：{prof.get('summary', '')[:110]}…")
    brief = req("GET", f"/api/clients/{client_id}/briefing")
    ai(f"见客户简报：合作 {brief.get('cooperation')}；建议 {str(brief.get('suggestions') or [])[:100]}")
    write_atom(entity_type="client", entity_id=client_id, content=(
        "接单决策（人）：接受成都云栈科技『高级 Java 后端工程师（支付结算方向）』委托。"
        "判断依据：新客户但需求真实（支付系统重构 2 HC）、预算 30-45K 在成都市场可接受，"
        "本人候选人库有支付清结算背景的储备。风险：支付/清结算经验实际是硬性要求，符合的候选人稀缺；"
        "约定按标准费率接单，首付/回款按合同。"), related_client_id=client_id)
    human("决策：接单。进入 Step 02 岗位拆解。")

    # ─────────────────────────────────────────────────────────────
    # Step 02 岗位拆解 · 人才画像
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 02 · 岗位拆解（AI 跑完，人确认） ═══")
    job = req("POST", "/api/jobs", json={
        "client_id": client_id, "title": "高级 Java 后端工程师（支付结算方向）", "department": "支付科技部",
        "city": "成都", "headcount": 2, "status": "open", "salary_min": 30000, "salary_max": 45000,
        "salary_months": 14, "jd_raw": JD_TEXT,
    })
    job_id = job["id"]
    TRACE["job_id"] = job_id
    log(f"  建立岗位 #{job_id}")
    t0 = time.time()
    parsed = req("POST", "/api/jobs/parse-jd", json={"jd_text": JD_TEXT, "title": "高级 Java 后端工程师（支付结算方向）", "job_id": job_id, "use_ai": True})
    ai(f"AI 拆解 JD（{parsed.get('generated_by')}，{time.time()-t0:.1f}s）：硬条件 {len(parsed.get('hard_requirements', []))} / 软条件 {len(parsed.get('soft_requirements', []))} / 风险 {len(parsed.get('risk_points', []))}")
    for h in parsed.get("hard_requirements", []):
        log(f"   · 硬：{h}")
    # 人工审核：把"支付/清结算/银行核心系统经验"从优先项提升为硬性要求，并补充画像
    hard = list(parsed.get("hard_requirements") or [])
    soft = list(parsed.get("soft_requirements") or [])
    moved = [s for s in soft if ("支付" in s and ("优先" in s or "经验" in s)) or "清结算" in s or "银行核心" in s]
    for m in moved:
        if m in soft:
            soft.remove(m)
        if m not in hard:
            hard.append(m)
    if not any("支付" in h or "清结算" in h for h in hard):
        hard.append("有支付/清结算或银行核心系统经验")
    parsed["hard_requirements"] = hard
    parsed["soft_requirements"] = soft
    risk = list(parsed.get("risk_points") or [])
    summary = (parsed.get("summary") or "") + "（HR 确认：支付/清结算或银行核心系统经验为硬性要求；优秀可上浮至 46K）"
    parsed["summary"] = summary
    # 重建 requirements 列表
    from_drafts = []
    for h in hard:
        from_drafts.append({"category": "hard", "content": h[:2000], "weight": 1.5, "is_must": True})
    for s in soft:
        from_drafts.append({"category": "soft", "content": s[:2000], "weight": 1.0, "is_must": False})
    for r in risk:
        from_drafts.append({"category": "risk", "content": r[:2000], "weight": 1.0, "is_must": False})
    parsed["requirements"] = from_drafts
    saved = req("POST", "/api/jobs/save-parse", json={"job_id": job_id, "parsed": parsed,
                                                      "overwrite_requirements": True, "update_profile": True, "index_vectors": True})
    log(f"  人工修订并保存画像：要求 {len(saved.get('requirements') or [])} 条；岗位画像：{saved['profile']['summary'][:90]}…")
    write_atom(entity_type="job", entity_id=job_id, content=(
        "岗位画像确认（人）：确认 AI 拆解结果，并人工修订——支付/清结算或银行核心系统经验由“优先”提升为硬性要求；"
        "本科及以上、5 年以上 Java、Spring Cloud/Kafka/Redis/MySQL 为硬门槛；优秀可上浮至 46K。"), related_job_id=job_id, related_client_id=client_id)
    human("画像确认：这个理解对，交付 AI 搜寻。")

    # ─────────────────────────────────────────────────────────────
    # Step 03 简历搜寻 · 智能匹配
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 03 · 简历搜寻（上传简历 + AI 解析 + 混合检索） ═══")
    cands: dict[str, int] = {}
    cand_expected: dict[str, float] = {}
    for name, spec in RESUMES.items():
        t0 = time.time()
        up = req("POST", "/api/candidates/upload-resume",
                 files={"file": (spec["file"], spec["text"].encode("utf-8"), "text/plain")},
                 data={"source_channel": spec["channel"], "auto_tag_": "true", "index_vectors": "true", "use_ai": "true"})
        cid = up["candidate_id"]
        cands[name] = cid
        detail = req("GET", f"/api/candidates/{cid}")
        cand_expected[name] = float(detail.get("expected_salary") or 0)
        p = up.get("parsed") or {}
        log(f"  上传 {name}：candidate #{cid}，解析({p.get('generated_by')} {time.time()-t0:.1f}s) 学历={p.get('education')} 年限={p.get('years_experience')} 期望={p.get('expected_salary')}，标签 {len(up.get('tags') or [])}，向量={up.get('vector_status')}")
    TRACE["candidates"] = cands

    query = "成都 高级 Java 后端工程师 支付清结算 高并发 Spring Cloud 5年以上"
    sres = req("POST", "/api/search/candidates", json={"query": query, "limit": 20, "purchased_by_client_id": client_id})
    ranked = [(x["candidate"]["name"] if x.get("candidate") else x["candidate_id"], round(x["score"] * 100, 1), ",".join(x["sources"])) for x in sres["results"]]
    ai(f"混合检索「{query}」 → {len(ranked)} 人：{ranked}")
    TRACE["search_rank"] = ranked

    human("看前三页：李明/周婷/陈浩/王凯与画像相符；赵磊 4 年经验（差 1 年）、孙悦偏 Python，不推。先全部建推进记录并让 AI 逐份打分写理由。")
    apps: dict[str, int] = {}
    match_scores: dict[str, float] = {}
    for name in ("李明", "周婷", "陈浩", "王凯", "赵磊"):
        cid = cands[name]
        a = req("POST", "/api/applications", json={
            "candidate_id": cid, "job_id": job_id, "stage": "screening",
            "expected_salary": cand_expected.get(name), "priority": 1 if name == "李明" else 0,
            "source": "ai", "notes": "",
        })
        aid = a["id"]
        apps[name] = aid
        t0 = time.time()
        m = req("POST", f"/api/applications/{aid}/ai-match")
        match_scores[name] = m.get("match_score")
        ai(f"AI 匹配 {name} → {m.get('match_score')} 分（{time.time()-t0:.1f}s）：{(m.get('match_reason') or '')[:120]}")
    TRACE["applications"] = apps

    # 更新备注（初筛沟通要点）— 模拟电话沟通
    human("初筛沟通（电话/微信，模拟）：李明确认在职看机会、支付清结算 4 年、期望 40K、2 周可到岗；周婷期望 42K；陈浩期望 46K 偏高。")
    req("PUT", f"/api/applications/{apps['李明']}", json={
        "notes": "初筛沟通：在职看机会；支付清结算 4 年，主导渠道接入与对账重构；期望 39-40K×14，可 2 周内到岗；可面试时间：周三/周四下午。",
        "expected_salary": 40000, "reason": "电话初筛记录"})
    req("PUT", f"/api/applications/{apps['周婷']}", json={
        "notes": "初筛沟通：在职，硕士，聚合支付+对账 4 年；期望 42K×14；可 3 周内到岗；正在看 2 个机会。",
        "expected_salary": 42000, "reason": "电话初筛记录"})
    req("PUT", f"/api/applications/{apps['陈浩']}", json={
        "notes": "初筛沟通：银行 IT 背景，架构师，期望 46K×14（超预算 1K）；高并发互联网实践需要面试确认。",
        "expected_salary": 46000, "reason": "电话初筛记录"})

    # ─────────────────────────────────────────────────────────────
    # Step 04 初筛 → 推荐（李明 主推）
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 04 · 初筛沟通 → 意向确认 → 推荐邀约 ═══")
    lming = apps["李明"]
    advance(lming, "intent_confirmed", "电话初筛（模拟）：候选人确认在看机会，期望 39-40K×14，2 周内可到岗；支付清结算 4 年经验与岗位匹配，进入推荐。")
    advance(lming, "recommended", f"推荐包审核通过：匹配 {round(float(match_scores.get('李明') or 0))} 分，支付清结算/渠道接入/对账经验完整，客户王敏确认邀约一面。")
    add_event(lming, "推荐包已发送客户（王敏）；客户回复：安排支付架构负责人张涛一面。")

    # 周婷 → 推荐；陈浩 → 推荐（面试后失败）
    for name, reason in (("周婷", "初筛通过：支付+对账 4 年，期望 42K 在预算内，推荐给客户。"),
                          ("陈浩", "初筛通过：银行核心系统+支付渠道接入 8 年，架构能力突出；期望 46K 略超预算，先推荐面试评估。"),
                          ("王凯", None)):
        if name == "王凯":
            req("PUT", f"/api/applications/{apps[name]}", json={
                "notes": "备选（未推进）：5 年 Java，有支付渠道接入经验，期望 38K；待主推候选人 Offer 结果确认后再决定是否推荐。", "reason": "备选记录"})
            continue
        advance(apps[name], "intent_confirmed", f"电话初筛（模拟）：{name} 确认意向与薪资预期，进入推荐。")
        advance(apps[name], "recommended", reason)

    human("赵磊：4 年经验不满足 5 年硬门槛，初筛不通过，撤回并保留人才库；孙悦 Python 方向不符，不建单。")
    advance(apps["赵磊"], "withdrawn", "初筛结论：4 年 Java 经验，不满足岗位 5 年硬性要求；暂不推荐，保留人才库，6 个月后可再触达。")

    # ─────────────────────────────────────────────────────────────
    # Step 05 推荐邀约 · 面试（李明：AI 提纲 → 一面 → 通过）
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 05 · 简历推荐 · 邀约面试 ═══")
    t0 = time.time()
    outline = req("POST", "/api/interviews/outline", json={"application_id": lming, "use_ai": True, "focus": ["支付清结算", "高并发", "对账"]})
    ai(f"李明面试提纲（{outline.get('generated_by')}，{time.time()-t0:.1f}s）：{len(outline.get('questions') or [])} 题；首题：{(outline.get('questions') or [''])[0][:70]}")
    req("POST", f"/api/applications/{lming}/events", json={
        "event_type": "human_decision", "actor_type": "human",
        "content": "已向客户发送推荐包（简历+匹配理由+薪资预期）；面试官：张涛（支付架构负责人）。"})

    inv1 = req("POST", "/api/interviews", json={
        "application_id": lming, "interviewer_name": "张涛", "interviewer_title": "支付架构负责人",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        "location": "视频面试（腾讯会议）", "interview_type": "video",
        "outline": "\n".join((outline.get("questions") or [])[:6]), "advance_application": True})
    log(f"  安排一面 #{inv1['id']}（张涛 · 视频面试）→ 阶段应到 面试已排期")
    advance(lming, "interviewing", "一面进行中（模拟）。")
    fb1 = req("POST", f"/api/interviews/{inv1['id']}/feedback", json={
        "feedback": {"overall": "pass",
                     "scores": {"technical": 5, "communication": 4, "experience_match": 5, "culture_fit": 4, "potential": 4, "stability": 4},
                     "strengths": ["支付清结算全链路经验扎实", "主导过 12 家渠道接入与对账重构", "对幂等/分布式事务理解深入"],
                     "concerns": ["带团队经验较少", "大促峰值场景需再确认"],
                     "recommendation": "通过，进入谈薪 Offer"},
        "advance_application": True, "write_memory": True})
    ai(f"一面反馈：结论={fb1['status']}，均分={fb1['avg_score']}，阶段推进={fb1['stage_changed']} → {fb1.get('application_stage')}")
    assert fb1["stage_changed"] and fb1["application_stage"] == "interview_passed", "李明一面应推进到 interview_passed"

    # 周婷：一面通过但被竞对挖走
    inv2 = req("POST", "/api/interviews", json={
        "application_id": apps["周婷"], "interviewer_name": "张涛", "interviewer_title": "支付架构负责人",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
        "location": "视频面试（腾讯会议）", "interview_type": "video", "advance_application": True})
    advance(apps["周婷"], "interviewing", "一面进行中（模拟）。")
    fb2 = req("POST", f"/api/interviews/{inv2['id']}/feedback", json={
        "feedback": {"overall": "pass",
                     "scores": {"technical": 4, "communication": 5, "experience_match": 4, "culture_fit": 4, "potential": 4, "stability": 3},
                     "strengths": ["沟通表达优秀", "聚合支付与对账经验匹配"],
                     "concerns": ["稳定性一般，正在看多个机会", "对远程/弹性办公有要求"],
                     "recommendation": "通过，但需尽快锁定"},
        "advance_application": True, "write_memory": True})
    log(f"  周婷一面：{fb2['status']} 均分 {fb2['avg_score']} → {fb2.get('application_stage')}")
    advance(apps["周婷"], "withdrawn", "谈薪阶段候选人告知已接受竞对 Offer（月薪高 2K、每周 2 天远程）；预算无法匹配，放弃并归档原因：竞对挖走。")

    # 陈浩：一面不通过
    inv3 = req("POST", "/api/interviews", json={
        "application_id": apps["陈浩"], "interviewer_name": "张涛", "interviewer_title": "支付架构负责人",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=3, hours=2)).isoformat(),
        "location": "现场面试（成都·高新区）", "interview_type": "onsite", "advance_application": True})
    advance(apps["陈浩"], "interviewing", "一面进行中（模拟）。")
    fb3 = req("POST", f"/api/interviews/{inv3['id']}/feedback", json={
        "feedback": {"overall": "fail",
                     "scores": {"technical": 4, "communication": 3, "experience_match": 3, "culture_fit": 3, "potential": 3, "stability": 4},
                     "strengths": ["银行核心系统经验丰富", "架构能力强"],
                     "concerns": ["偏传统银行架构，缺少互联网高并发实践", "期望 46K 超预算", "技术栈偏旧"],
                     "recommendation": "不推进"},
        "advance_application": True, "write_memory": True})
    log(f"  陈浩一面：{fb3['status']} 均分 {fb3['avg_score']} → 阶段变化={fb3['stage_changed']} {fb3.get('application_stage')}")
    assert fb3["stage_changed"] and fb3["application_stage"] == "failed", "陈浩失败反馈应推进到 failed"

    # ─────────────────────────────────────────────────────────────
    # Step 06 谈薪 Offer
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 06 · 谈薪 Offer（人拍板） ═══")
    t0 = time.time()
    adv = req("POST", "/api/offers/salary-advice", json={"application_id": lming, "use_ai": True})
    ai(f"谈薪建议（{adv.get('generated_by')}，{time.time()-t0:.1f}s）：建议区间={adv.get('recommended_range')} 接受概率={adv.get('acceptance_probability')} 建议={str(adv.get('negotiation_tips') or [])[:100]}")
    human("拍板：Offer 月薪 39K×14，签约奖金 1.5W，五险一金+餐补+年度体检，预计 2027-01-12 入职。")
    offer = req("POST", "/api/offers", json={
        "application_id": lming, "salary_base": 39000, "salary_months": 14, "bonus": 15000,
        "benefits": "五险一金、餐补、年度体检", "equity": None,
        "start_date": "2027-01-12T09:00:00+08:00",
        "notes": "谈薪确认：候选人接受 39K×14 + 签约奖金 1.5W，2 周内到岗",
        "status": "draft", "advance_application": True, "sent_at": None})
    log(f"  创建 Offer #{offer['id']}（月薪 39000×14 + 奖金 15000）→ 阶段 offer_pending")
    s1 = req("POST", f"/api/offers/{offer['id']}/status", json={"status": "sent", "reason": "Offer 已发送：39K×14 + 签约奖金 1.5W", "advance_application": True, "write_memory": True})
    log(f"  Offer 发送 → {s1['application_stage']}")
    s2 = req("POST", f"/api/offers/{offer['id']}/status", json={"status": "accepted", "reason": "候选人已书面接受 Offer", "advance_application": True, "write_memory": True})
    log(f"  Offer 接受 → {s2['application_stage']}")
    assert s2["application_stage"] == "offer_accepted"

    # ─────────────────────────────────────────────────────────────
    # Step 07 背调入职
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 07 · 背调入职（AI 跟踪节点，人确认） ═══")
    advance(lming, "onboarding", "Offer 已接受。背调通过、体检合格、入职材料已提交；确认 2027-01-12 到岗。")
    add_event(lming, "入职节点（模拟）：背景调查通过（学历/前雇主核验无异常）；体检合格；入职材料齐全；到岗日 2027-01-12。")
    add_event(lming, "首款：客户确认入职，首款按合同开票（模拟）。")

    # ─────────────────────────────────────────────────────────────
    # Step 08 质保跟踪
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 08 · 质保跟踪（回访节点 + 离职预警） ═══")
    human("用质保接口从入职日 2026-09-20 建立 90 天质保计划（模拟时钟），完成后推进到质保并完成 4 次回访。")
    w = req("POST", "/api/warranty", json={
        "application_id": lming, "client_id": client_id, "warranty_days": 90,
        "start_date": "2026-09-20", "final_payment_amount": 39000 * 14 * 0.2,
        "notes": "入职日 2026-09-20（模拟）；质保 90 天；尾款按到岗后 30 天支付", "advance_application": True, "write_memory": True})
    wid = w["id"]
    log(f"  质保 #{wid} 建立：{w.get('start_date')} ~ {w.get('end_date')}，回访节点 {[c['day'] for c in (w.get('checkpoints') or [])]}")
    for day, result in ((7, "入职适应良好，团队反馈上手快"), (30, "已独立负责渠道接入需求，状态稳定"),
                        (60, "对账项目按时上线，客户满意"), (90, "质保期满，在职稳定，无离职风险")):
        cp = req("POST", "/api/warranty/checkpoint", json={
            "warranty_id": wid, "day": day, "status": "done", "result": result,
            "update_risk": True, "write_memory": True})
        log(f"  回访第 {day} 天：{result} → 风险 {cp['risk_level']}")
    res = advance(lming, "completed", "质保期满 90 天：候选人在职稳定，客户满意，尾款已到账；同意闭环。")
    add_event(lming, "尾款到账，客户确认质保期无异常，本单闭环。")

    # ─────────────────────────────────────────────────────────────
    # Step 09 复盘沉淀 · 定打法
    # ─────────────────────────────────────────────────────────────
    log("\n═══ Step 09 · 复盘沉淀（AI 出报告，人定打法） ═══")
    t0 = time.time()
    rep1 = req("POST", "/api/reports/generate", json={"report_type": "delivery", "format": "markdown", "job_id": job_id,
                                                        "use_ai": True, "persist": True, "write_memory": True})
    ai(f"对客交付报告（{rep1.get('generated_by')}，{time.time()-t0:.1f}s，{len(rep1.get('markdown') or '')} 字符）：{rep1['content']['summary']['overview'][:100]}…")
    t0 = time.time()
    rep2 = req("POST", "/api/reports/generate", json={"report_type": "internal_review", "format": "markdown", "job_id": job_id,
                                                        "use_ai": True, "persist": True, "write_memory": True})
    ai(f"内部复盘报告（{rep2.get('generated_by')}，{time.time()-t0:.1f}s）：{rep2['content']['summary']['overview'][:100]}…")
    write_atom(entity_type="client", entity_id=client_id, content=(
        "复盘结论（人，2026-12-31）：本单 1 名到岗（李明，39K×14，入职后质保 90 天在职稳定）；"
        "周婷流向竞对（远程办公+2K），陈浩因互联网高并发经验不足未通过。"
        "下次打法：① 搜寻优先内部推荐/猎头渠道；② 面试重点考察高并发+对账实操；"
        "③ 预算上限提前与客户确认，46K 以上需特批。"), related_client_id=client_id, related_job_id=job_id)
    human("复盘结论已写回客户画像；按经验调整下一单打法。")

    # 刷新客户画像（带合作历史）与简报
    prof2 = req("POST", f"/api/clients/{client_id}/profile", json={"use_ai": True, "persist": True})
    log(f"  客户画像更新：{prof2.get('summary', '')[:100]}…")

    # ─────────────────────────────────────────────────────────────
    # 终验：看板 / 早报 / 待办 / 飞轮 / 记忆
    # ─────────────────────────────────────────────────────────────
    log("\n═══ 终验：工作台 / 待办 / 飞轮 / 记忆 ═══")
    dash = req("GET", "/api/reports/dashboard")
    log(f"  工作台：活跃单子={dash.get('active_applications')} 在招={dash.get('active_jobs')} 本月入职={dash.get('this_month_hired')} 待办={len(dash.get('todos') or [])} 记忆={dash.get('memory_stats')}")
    log(f"  主控早报：{(dash.get('master_brief') or '').replace(chr(10), ' | ')[:220]}")
    weekly = req("GET", "/api/todos/weekly")
    log(f"  一周待办：total={weekly.get('total')} groups={[(g['category'], g['count']) for g in weekly.get('groups') or []]}")
    fw = req("GET", "/api/reports/flywheel")
    log(f"  飞轮：client_profiles={len(fw.get('client_profiles') or [])} job_profiles={len(fw.get('job_profiles') or [])} tags={len(fw.get('candidate_tags') or [])} channels={fw.get('channel_effectiveness')} salary={fw.get('salary_bands')}")
    for etype, eid in (("client", client_id), ("job", job_id), ("candidate", cands["李明"]), ("application", lming)):
        m = req("GET", f"/api/memory/atoms/entity/{etype}/{eid}")
        log(f"  记忆 {etype}#{eid}: {m.get('total')} 条")

    board = req("GET", "/api/applications/board")
    log("  看板状态：" + ", ".join(f"{s['stage_name']}={s['count']}" for s in board.get("stages") or [] if s["count"]))
    final = req("GET", f"/api/applications/{lming}/detail")
    log(f"  李明主单最终状态：{final['stage_name']} / 事件 {len(final.get('events') or [])} 条 / 面试 {len(final.get('interviews') or [])} 场 / Offer {len(final.get('offers') or [])} 个 / 质保={'有' if final.get('warranty') else '无'}")
    TRACE.update({"client_id": client_id, "job_id": job_id, "candidates": cands, "applications": apps,
                  "main_application": lming, "offer_id": offer["id"], "warranty_id": wid,
                  "interviews": {"李明": inv1["id"], "周婷": inv2["id"], "陈浩": inv3["id"]},
                  "reports": [rep1["title"], rep2["title"]]})
    log(f"  traces → {TRACE_FILE.name}；log → {LOG_FILE.name}")
    log("════════ 模拟全链路演练完成 ════════")
    flush_log()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        log(f"❌ 演练中止：{e}")
        flush_log()
        raise SystemExit(2)
