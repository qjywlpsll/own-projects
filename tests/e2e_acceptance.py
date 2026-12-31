"""ORION 全链路验收脚本（针对运行中的 http://127.0.0.1:8000）

用法：
  1) 停服务 → python tests/reset_demo.py → 重启服务
  2) python tests/e2e_acceptance.py

覆盖：登录/权限、客户、岗位+AI拆解、简历上传(AI解析+标签+向量)、混合搜索、
简历隔离、推荐全链路(13态)、AI 面试提纲/谈薪/复盘/早报、待办、记忆五视图、管理端、前端静态页。
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

import httpx

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

BASE = "http://127.0.0.1:8000"
c = httpx.Client(base_url=BASE, timeout=300.0)
H: dict[str, str] = {}
PASSED: list[str] = []
FAILED: list[str] = []


def ok(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        PASSED.append(name)
        print(f"  PASS  {name}" + (f"  ({detail})" if detail else ""))
    else:
        FAILED.append(f"{name}: {detail}")
        print(f"  FAIL  {name}  {detail}")


def req(method: str, path: str, *, expect: tuple[int, ...] = (200, 201), **kw) -> httpx.Response:
    r = c.request(method, path, headers=H, **kw)
    if r.status_code not in expect:
        raise AssertionError(f"{method} {path} -> {r.status_code}: {r.text[:800]}")
    return r


def jreq(method: str, path: str, *, expect: tuple[int, ...] = (200, 201), **kw):
    r = req(method, path, expect=expect, **kw)
    return r.json() if r.content else None


def section(title: str) -> None:
    print("\n" + "=" * 16, title, "=" * 16)


def milvus_count(collection: str, expr: str = "") -> int:
    try:
        from pymilvus import MilvusClient
        mc = MilvusClient(uri="http://localhost:19530")
        res = mc.query(collection, filter=expr, output_fields=["count(*)"])
        return int(res[0]["count(*)"]) if res else 0
    except Exception as e:  # noqa: BLE001
        print("  [warn] milvus_count failed:", e)
        return -1


def main() -> None:
    sfx = str(int(time.time()))[-6:]

    section("1. 服务健康 / 登录 / 路由")
    h = c.get(f"{BASE}/api/health", timeout=60).json()
    ok("health 返回 ok", h.get("status") == "ok", json.dumps(h, ensure_ascii=False))
    ok("health milvus 连通", h.get("milvus") is True)
    ok("health AI 已启用", h.get("ai_enabled") is True)

    doc = c.get(f"{BASE}/openapi.json").json()
    paths = doc.get("paths", {})
    ok("OpenAPI 路径数 >= 70", len(paths) >= 70, f"paths={len(paths)}")
    op_count = sum(1 for p in paths.values() for m in p if m.lower() in ("get", "post", "put", "patch", "delete"))
    ok("API 操作数 >= 71", op_count >= 71, f"operations={op_count}")

    login = c.post(f"{BASE}/api/auth/login", json={"username": "admin", "password": "admin123"}).json()
    tok = login["access_token"]
    H["Authorization"] = f"Bearer {tok}"
    ok("admin 登录成功", login["user"]["username"] == "admin" and len(login["user"]["permissions"]) == 20,
       f"perms={len(login['user']['permissions'])}")
    me = jreq("GET", "/api/auth/me")
    ok("GET /api/auth/me 正常", me["username"] == "admin")
    cons = c.post(f"{BASE}/api/auth/login", json={"username": "consultant", "password": "demo123"}).json()
    ok("consultant 登录成功", cons["user"]["username"] == "consultant" and len(cons["user"]["permissions"]) == 18,
       f"perms={len(cons['user']['permissions'])}")

    users = jreq("GET", "/api/auth/users")
    ok("用户列表可访问", users.get("total", 0) >= 2, f"total={users.get('total')}")

    section("2. 客户管理")
    clA = jreq("POST", "/api/clients", json={
        "name": f"星辰科技-{sfx}", "industry": "互联网", "scale": "500-2000人", "city": "上海",
        "website": "https://example.com", "description": "交易平台与金融科技",
        "contacts": [{"name": "王总", "title": "招聘负责人", "phone": "13900000001", "email": "wang@example.com", "is_primary": True}],
    })
    clB = jreq("POST", "/api/clients", json={"name": f"云帆金融-{sfx}", "industry": "金融", "city": "北京"})
    client_a, client_b = clA["id"], clB["id"]
    ok("创建客户 A/B", client_a > 0 and client_b > 0, f"A={client_a} B={client_b}")
    dup = jreq("POST", "/api/clients/check-duplicate", json={"name": f"星辰科技-{sfx}"})
    ok("客户重名查重命中", dup["is_duplicate"] is True and dup["matches"][0]["similarity"] == 1.0)
    r_dup = c.post(f"{BASE}/api/clients", headers=H, json={"name": f"星辰科技-{sfx}"})
    ok("完全同名客户拒绝创建", r_dup.status_code == 409, f"status={r_dup.status_code}")

    section("3. 岗位 + AI JD 拆解")
    jd_text = """岗位名称：高级Java后端工程师
部门：交易中台部
地点：上海
招聘人数：2
薪资：35k-55k * 14薪
岗位职责：
1. 负责核心交易系统的架构设计与开发；
2. 主导微服务拆分与性能优化，支撑高并发场景。
任职要求：
1. 本科及以上学历，5年以上Java开发经验；
2. 精通Spring Boot、MySQL、Redis、Kafka；
3. 熟悉分布式系统、微服务、Docker、Kubernetes；
4. 有高并发系统经验者优先，具备良好的沟通与团队协作能力。
加分项：有金融行业背景优先。
备注：可能涉及加班与驻场。
"""
    job = jreq("POST", "/api/jobs", json={"client_id": client_a, "title": "高级Java后端工程师", "city": "上海", "jd_raw": jd_text,
                                          "salary_min": 35000, "salary_max": 55000, "salary_months": 14})
    job_id = job["id"]
    t0 = time.time()
    parsed = jreq("POST", "/api/jobs/parse-jd", json={"jd_text": jd_text, "job_id": job_id, "use_ai": True})
    dt = time.time() - t0
    ok("JD 拆解由 AI 生成", parsed.get("generated_by") == "ai", f"{dt:.1f}s")
    ok("JD 拆解硬性要求 >= 3", len(parsed.get("hard_requirements") or []) >= 3, f"{len(parsed.get('hard_requirements') or [])} 条")
    ok("JD 拆解产出必问清单", len(parsed.get("must_ask") or []) >= 1, f"{len(parsed.get('must_ask') or [])} 条")
    ok("JD 拆解产出风险点", len(parsed.get("risk_points") or []) >= 1, f"{len(parsed.get('risk_points') or [])} 条")
    saved = jreq("POST", "/api/jobs/save-parse", json={"job_id": job_id, "parsed": parsed,
                                                       "overwrite_requirements": True, "update_profile": True, "index_vectors": True})
    ok("JD 拆解保存为岗位要求", len(saved.get("requirements") or []) >= 3, f"reqs={len(saved.get('requirements') or [])}")
    ok("岗位 profile 已写入", bool((saved.get("profile") or {}).get("summary")))
    jcnt = milvus_count("job_chunks", f"job_id == {job_id}")
    ok("岗位向量入库(job_chunks)", jcnt >= 1, f"chunks={jcnt}")

    job_b = jreq("POST", "/api/jobs", json={"client_id": client_b, "title": "后端工程师", "city": "北京",
                                            "jd_raw": "岗位职责：负责后端开发。任职要求：本科，3年以上Java经验，熟悉Spring Boot。"})
    job_b_id = job_b["id"]

    section("4. 简历上传（解析 + 标签 + 向量）")
    resume_a = """姓名：张伟
电话：13800138000
邮箱：zhangwei@example.com
工作年限：6年
学历：本科
毕业院校：复旦大学
城市：上海
期望薪资：35k
个人简介：高级 Java 后端工程师，6 年互联网经验，熟悉 Spring Boot、微服务、分布式系统、高并发、MySQL、Redis、Kafka、Docker、Kubernetes。

工作经历
2019-2025 某互联网公司 高级Java工程师
负责核心交易系统，主导微服务拆分；使用 Spring Boot + MySQL + Redis + Kafka，支撑高并发场景。

项目经历
交易中台重构：将单体拆分为 12 个微服务，日均处理 300 万订单。

技能证书
Java、Spring Boot、MySQL、Redis、Kafka、Docker、Kubernetes、Linux
"""
    t0 = time.time()
    upA = jreq("POST", "/api/candidates/upload-resume",
               files={"file": ("张伟_Java后端.txt", resume_a.encode("utf-8"), "text/plain")},
               data={"purchased_by_client_id": str(client_a), "source_channel": "内部推荐",
                     "auto_tag_": "true", "index_vectors": "true", "use_ai": "true"})
    ok("上传客户A专属简历成功", upA.get("candidate_id", 0) > 0, f"{time.time()-t0:.1f}s cand={upA.get('candidate_id')}")
    ok("简历解析由 AI 完成", (upA.get("parsed") or {}).get("generated_by") == "ai")
    ok("解析姓名/学历/年限", upA["parsed"].get("name") == "张伟" and upA["parsed"].get("education") == "本科" and upA["parsed"].get("years_experience") == 6,
       f"name={upA['parsed'].get('name')} edu={upA['parsed'].get('education')} yrs={upA['parsed'].get('years_experience')}")
    tag_vals = [t["tag_value"] for t in upA.get("tags") or []]
    ok("自动标签含 Java/Spring Boot", "Java" in tag_vals and "Spring Boot" in tag_vals, f"{len(tag_vals)} tags")
    ok("简历向量入库完成", upA.get("vector_status") == "done", f"vector_status={upA.get('vector_status')} warnings={upA.get('warnings')}")
    cand_a = upA["candidate_id"]
    vcnt = milvus_count("resume_chunks", f"candidate_id == {cand_a}")
    ok("Milvus resume_chunks 有该候选人的块", vcnt >= 1, f"chunks={vcnt}")

    resume_pub = """姓名：李娜
电话：13900139000
邮箱：lina@example.com
工作年限：5年
学历：硕士
毕业院校：北京大学
城市：北京
期望薪资：40k
个人简介：资深 Python 后端工程师，熟悉 Django、FastAPI、微服务、PostgreSQL、Redis、Docker。

技能证书
Python、Django、FastAPI、PostgreSQL、Redis、Docker
"""
    upP = jreq("POST", "/api/candidates/upload-resume",
               files={"file": ("李娜_Python后端.txt", resume_pub.encode("utf-8"), "text/plain")},
               data={"source_channel": "官网投递", "auto_tag_": "true", "index_vectors": "true", "use_ai": "true"})
    cand_pub = upP["candidate_id"]
    ok("上传公共渠道简历成功", upP.get("vector_status") == "done" and upP.get("purchased_by_client_id") is None)

    resume_b = """姓名：赵敏
电话：13600136000
邮箱：zhaomin@example.com
工作年限：8年
学历：本科
毕业院校：浙江大学
城市：北京
期望薪资：50k
个人简介：资深 Java 架构师，熟悉 Spring Boot、微服务、高并发、Kafka、MySQL、Redis、Docker、Kubernetes。

技能证书
Java、Spring Boot、MySQL、Redis、Kafka、Docker、Kubernetes
"""
    upB = jreq("POST", "/api/candidates/upload-resume",
               files={"file": ("赵敏_Java架构.txt", resume_b.encode("utf-8"), "text/plain")},
               data={"purchased_by_client_id": str(client_b), "source_channel": "猎头推荐",
                     "auto_tag_": "true", "index_vectors": "true", "use_ai": "true"})
    cand_b = upB["candidate_id"]
    ok("上传客户B专属简历成功", upB.get("vector_status") == "done")

    # 去重
    dup_resume = jreq("POST", "/api/candidates/upload-resume",
                      files={"file": ("张伟_Java后端_副本.txt", resume_a.encode("utf-8"), "text/plain")},
                      data={"purchased_by_client_id": str(client_a), "use_ai": "false"})
    ok("同 SHA256 简历去重", dup_resume.get("is_new_file") is False and dup_resume.get("candidate_id") == cand_a)

    # 详情
    det = jreq("GET", f"/api/candidates/{cand_a}/detail")
    ok("候选人详情含简历文件与预览", len(det.get("resume_files") or []) >= 1 and bool((det["resume_files"][0].get("text_preview") or "")))

    section("5. 混合搜索 + 简历隔离（商业底线）")
    def search_ids(body: dict) -> list[int]:
        r = c.post(f"{BASE}/api/search/candidates", headers=H, json=body)
        if r.status_code != 200:
            raise AssertionError(f"search {body} -> {r.status_code} {r.text[:400]}")
        return [x["candidate_id"] for x in r.json()["results"]]

    q = {"query": "Java 后端 高并发 微服务", "limit": 20}
    ids_a = search_ids({**q, "purchased_by_client_id": client_a})
    ids_b = search_ids({**q, "purchased_by_client_id": client_b})
    ids_none = search_ids(q)
    ok("客户A搜索命中自有简历与公共简历", cand_a in ids_a and cand_pub in ids_a, f"A={ids_a}")
    ok("客户A搜不到客户B的简历", cand_b not in ids_a)
    ok("客户B搜索命中自有简历与公共简历", cand_b in ids_b and cand_pub in ids_b, f"B={ids_b}")
    ok("客户B搜不到客户A的简历", cand_a not in ids_b)
    ok("内部视角(不指定客户)只返回公共简历", set(ids_none) == {cand_pub}, f"none={ids_none}")
    ok("搜索结果同时有向量与关键词来源",
       any("vector" in x["sources"] and "keyword" in x["sources"] for x in
           c.post(f"{BASE}/api/search/candidates", headers=H, json={**q, "purchased_by_client_id": client_a}).json()["results"]))
    # 列表隔离
    la = jreq("GET", "/api/candidates", params={"isolation_client_id": client_a, "page_size": 100})
    lb = jreq("GET", "/api/candidates", params={"isolation_client_id": client_b, "page_size": 100})
    ok("候选人列表隔离 - 客户A视角", cand_a in [x["id"] for x in la["items"]] and cand_b not in [x["id"] for x in la["items"]])
    ok("候选人列表隔离 - 客户B视角", cand_b in [x["id"] for x in lb["items"]] and cand_a not in [x["id"] for x in lb["items"]])
    # 推荐隔离：客户A专属候选人不能推荐给客户B岗位
    r_cross = c.post(f"{BASE}/api/applications", headers=H, json={"candidate_id": cand_a, "job_id": job_b_id, "stage": "screening"})
    ok("跨客户推荐被拒绝(4xx)", r_cross.status_code in (400, 409, 422), f"status={r_cross.status_code} {r_cross.text[:120]}")

    section("6. 推荐全链路（13 态状态机）")
    app = jreq("POST", "/api/applications", json={"candidate_id": cand_pub, "job_id": job_id, "stage": "screening",
                                                   "match_score": 92.0, "match_reason": "Python 后端经验扎实", "priority": 1})
    app_id = app["id"]
    ok("创建推荐单", app_id > 0 and app["stage"] == "screening")

    # 非法推进校验
    r_bad = c.post(f"{BASE}/api/applications/{app_id}/advance", headers=H, json={"to_stage": "completed"})
    ok("非法状态跳跃被拒绝(4xx)", r_bad.status_code in (400, 409, 422), f"status={r_bad.status_code}")

    for stage in ("intent_confirmed", "recommended"):
        a = jreq("POST", f"/api/applications/{app_id}/advance", json={"to_stage": stage, "reason": f"验收推进 {stage}"})
        ok(f"阶段推进 → {stage}", a["to_stage"] == stage)

    t0 = time.time()
    outline = jreq("POST", "/api/interviews/outline", json={"application_id": app_id, "use_ai": True, "focus": ["高并发", "微服务"]})
    ok("AI 面试提纲生成", outline.get("generated_by") == "ai" and len(outline.get("questions") or []) >= 5,
       f"{time.time()-t0:.1f}s q={len(outline.get('questions') or [])}")
    ok("面试提纲含风险追问", len(outline.get("risk_checks") or []) >= 1)

    scheduled = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    inv = jreq("POST", "/api/interviews", json={"application_id": app_id, "interviewer_name": "李总监",
                                                "scheduled_at": scheduled, "location": "上海", "interview_type": "onsite",
                                                "advance_application": True})
    det = jreq("GET", f"/api/applications/{app_id}/detail")
    ok("排面试自动推进到 interview_scheduled", det["stage"] == "interview_scheduled" and len(det.get("interviews") or []) == 1)
    ok("单子详情带候选人/岗位信息", (det.get("candidate") or {}).get("name") == "李娜" and (det.get("job") or {}).get("title") == "高级Java后端工程师")

    jreq("POST", f"/api/applications/{app_id}/advance", json={"to_stage": "interviewing"})
    fb = jreq("POST", f"/api/interviews/{inv['id']}/feedback", json={
        "feedback": {"overall": "pass", "scores": {"technical": 4, "communication": 5, "experience_match": 4,
                                                    "culture_fit": 5, "potential": 4, "stability": 4},
                     "strengths": ["沟通清晰", "项目扎实"], "concerns": ["期望薪资略高"], "recommendation": "推进"},
        "advance_application": True, "write_memory": True})
    ok("提交面试反馈并推进到 interview_passed", fb["stage_changed"] is True and fb["application_stage"] == "interview_passed" and fb["avg_score"] == 4.33,
       f"avg={fb.get('avg_score')}")
    ok("面试反馈写入记忆", (fb.get("memory_atom_id") or 0) > 0)

    t0 = time.time()
    adv = jreq("POST", "/api/offers/salary-advice", json={"application_id": app_id, "use_ai": True})
    ok("AI 谈薪建议生成", adv.get("generated_by") == "ai" and bool(adv.get("recommended_range")),
       f"{time.time()-t0:.1f}s range={adv.get('recommended_range')} prob={adv.get('acceptance_probability')}")

    offer = jreq("POST", "/api/offers", json={"application_id": app_id, "salary_base": 42000, "salary_months": 14,
                                               "bonus": 20000, "equity": "期权", "status": "draft", "advance_application": True})
    det = jreq("GET", f"/api/applications/{app_id}/detail")
    ok("创建 Offer 自动推进到 offer_pending", det["stage"] == "offer_pending" and det["offers"])
    s1 = jreq("POST", f"/api/offers/{offer['id']}/status", json={"status": "sent", "advance_application": True, "write_memory": True})
    ok("Offer 发送推进到 offer_sent", s1["application_stage_changed"] and s1["application_stage"] == "offer_sent")
    s2 = jreq("POST", f"/api/offers/{offer['id']}/status", json={"status": "accepted", "advance_application": True, "write_memory": True})
    ok("Offer 接受推进到 offer_accepted", s2["application_stage_changed"] and s2["application_stage"] == "offer_accepted")

    jreq("POST", f"/api/applications/{app_id}/advance", json={"to_stage": "onboarding", "reason": "候选人确认入职"})
    w_adv = jreq("POST", f"/api/applications/{app_id}/advance", json={"to_stage": "warranty", "reason": "质保期开始"})
    ok("入职→质保自动生成质保记录", "auto_create_warranty" in (w_adv.get("side_effects") or []),
       f"side_effects={w_adv.get('side_effects')}")
    ws = jreq("GET", "/api/warranty", params={"application_id": app_id})
    witems = ws.get("items") or []
    ok("质保记录 + 回访节点(7/30/60/90)", len(witems) == 1 and len(witems[0].get("checkpoints") or []) == 4)
    wid = witems[0]["id"]
    cp = jreq("POST", "/api/warranty/checkpoint", json={"warranty_id": wid, "day": 7, "status": "done",
                                                         "result": "已在职，状态稳定", "update_risk": True, "write_memory": True})
    ok("7天回访完成", cp["risk_level"] == "low" and cp["checkpoints"][0]["status"] == "done")
    mr = jreq("POST", f"/api/warranty/{wid}/mark-risk", json={"signals": {"job_change_signal": True}})
    ok("风险信号标记生效", mr["risk_level"] == "medium")
    fin = jreq("POST", f"/api/applications/{app_id}/advance", json={"to_stage": "completed", "reason": "质保完成"})
    ok("质保→完成", fin["to_stage"] == "completed")

    det = jreq("GET", f"/api/applications/{app_id}/detail")
    ok("最终详情: 事件流水完整", len(det.get("events") or []) >= 10, f"events={len(det.get('events') or [])}")
    ok("最终详情: 面试/Offer/质保齐全", len(det.get("interviews") or []) == 1 and len(det.get("offers") or []) == 1 and det.get("warranty") is not None)
    tl = jreq("GET", f"/api/applications/{app_id}/timeline")
    ok("时间线接口正常", len(tl) >= 10, f"timeline={len(tl)}")
    board = jreq("GET", "/api/applications/board")
    ok("流程看板接口正常", board.get("total", 0) >= 1 and "completed" in board.get("columns", {}))

    section("7. 记忆系统与数据飞轮")
    for etype, eid in (("client", client_a), ("job", job_id), ("candidate", cand_a), ("application", app_id)):
        m = jreq("GET", f"/api/memory/atoms/entity/{etype}/{eid}")
        ok(f"记忆原子已写入 entity={etype}", m.get("total", 0) >= 1, f"total={m.get('total')}")
    all_atoms = jreq("GET", "/api/memory/atoms/context", params={"limit": 200})
    levels = {a["tag_level"] for a in all_atoms["items"]}
    ok("存在 long_term 级原子", "long_term" in levels, f"levels={sorted(levels)}")
    ok("记忆原子总量充足", all_atoms.get("total", 0) >= 25, f"total={all_atoms.get('total')}")
    vc = jreq("GET", f"/api/memory/views/client/{client_a}")
    ok("客户画像视图有数据", vc.get("total_atoms", 0) >= 1, f"atoms={vc.get('total_atoms')}")
    vj = jreq("GET", f"/api/memory/views/job/{job_id}")
    ok("岗位画像视图有数据", vj.get("total_atoms", 0) >= 2, f"atoms={vj.get('total_atoms')} insights={len(vj.get('insights') or [])}")
    vcan = jreq("GET", f"/api/memory/views/candidate/{cand_pub}")
    ok("候选人视图有数据", vcan.get("total_atoms", 0) >= 1)
    ch = jreq("GET", "/api/memory/views/channels")
    ok("渠道效果视图聚合出数据", len(ch.get("channels") or []) >= 2, f"channels={ch.get('channels')}")
    sal = jreq("GET", "/api/memory/views/salary")
    ok("薪资区间视图聚合出数据", len(sal.get("salary_ranges") or []) >= 1 and sal["salary_ranges"][0]["count"] >= 1,
       f"bands={sal.get('salary_ranges')}")
    aq = jreq("POST", "/api/memory/atoms/ai-query", json={"task_type": "match_scoring",
                                                          "entity_ids": {"job": [job_id], "candidate": [cand_pub]}, "token_budget": 8000})
    ok("AI 任务记忆检索正常", aq.get("total", 0) >= 1, f"hits={aq.get('total')}")
    fw = jreq("GET", "/api/reports/flywheel")
    ok("数据飞轮五视图全部有数据",
       all(len(fw.get(k) or []) >= 1 for k in ("client_profiles", "job_profiles", "candidate_tags", "channel_effectiveness", "salary_bands")),
       {k: len(fw.get(k) or []) for k in ("client_profiles", "job_profiles", "candidate_tags", "channel_effectiveness", "salary_bands")})

    section("8. 主控 AI 早报 / 待办 / 复盘报告")
    # 先造一个活跃单子（主控早报只看活跃单；前面那单已走完到 completed）
    app2 = jreq("POST", "/api/applications", json={"candidate_id": cand_a, "job_id": job_id, "stage": "screening",
                                                    "match_score": 88.0, "match_reason": "Java 高并发", "priority": 2})
    ok("创建第二个活跃单子（客户催办）", app2["id"] > 0 and app2["stage"] == "screening")

    t0 = time.time()
    mb = jreq("POST", "/api/reports/master-brief", json={"use_ai": True, "write_memory": True})
    ok("主控 AI 早报由 DeepSeek 生成", mb.get("generated_by") == "ai" and mb.get("active_count", 0) >= 1 and len(mb.get("daily_brief") or "") >= 20,
       f"{time.time()-t0:.1f}s active={mb.get('active_count')}")
    print("  早报:", (mb.get("daily_brief") or "").replace("\n", " | ")[:220])

    t0 = time.time()
    dash = jreq("GET", "/api/reports/dashboard")
    ok("工作台仪表盘正常", dash.get("active_jobs", 0) >= 1 and dash.get("active_clients", 0) >= 2)
    ok("工作台带主控早报", bool(dash.get("master_brief")), f"{time.time()-t0:.1f}s")
    ok("工作台带待办与记忆统计", len(dash.get("todos") or []) >= 1 and (dash.get("memory_stats") or {}).get("total", 0) >= 20)

    weekly = jreq("GET", "/api/todos/weekly")
    ok("一周待办六分类结构", len(weekly.get("groups") or []) == 6, f"total={weekly.get('total')} groups={[(g['category'], g['count']) for g in weekly.get('groups') or []]}")
    ok("待办生成出条目", weekly.get("total", 0) >= 1)
    weekly2 = jreq("GET", "/api/todos/weekly")
    ok("活跃单子进入待办", weekly2.get("total", 0) >= 1, f"total={weekly2.get('total')}")
    top = (weekly2.get("top_3") or [{}])[0]
    if top.get("id"):
        dis = jreq("POST", "/api/todos/dismiss", json={"todo_id": top["id"], "reason": "验收标记已办", "write_memory": True})
        ok("待办可标记已办", dis.get("ok") is True)
    rp = jreq("GET", "/api/todos/stats")
    ok("待办统计正常", rp.get("total", 0) >= 1)

    t0 = time.time()
    rep = jreq("POST", "/api/reports/generate", json={"report_type": "delivery", "format": "markdown",
                                                       "job_id": job_id, "use_ai": True, "persist": True, "write_memory": True})
    ok("复盘报告由 AI 生成", rep.get("generated_by") == "ai" and len(rep.get("markdown") or "") >= 150, f"{time.time()-t0:.1f}s md={len(rep.get('markdown') or '')}")
    ok("复盘报告含岗位数据", len(rep.get("content", {}).get("job_sections") or []) == 1 and
       rep["content"]["job_sections"][0].get("total_applications", 0) >= 1)
    rlist = jreq("GET", "/api/reports")
    ok("报告列表可查", rlist.get("total", 0) >= 1, f"total={rlist.get('total')}")
    jreq("POST", "/api/reports/generate", json={"report_type": "internal_review", "format": "json",
                                                 "client_id": client_a, "use_ai": False, "persist": True, "write_memory": False})

    section("9. 管理端 / 前端页面")
    st = jreq("GET", "/api/admin/system-status")
    ok("系统状态: Milvus 正常", st.get("milvus_ok") is True)
    ok("系统状态: AI 可用", st.get("ai_available") is True)
    ok("系统状态: 计数正确", (st.get("counts") or {}).get("clients", 0) >= 2 and (st.get("counts") or {}).get("applications", 0) >= 2)
    al = jreq("GET", "/api/admin/audit-logs", params={"page_size": 5})
    ok("审计日志已记录", al.get("total", 0) >= 10, f"total={al.get('total')}")

    r_idx = c.get(f"{BASE}/", follow_redirects=False)
    ok("根路径跳转前端", r_idx.status_code in (301, 302, 307, 308) and "/static/index.html" in r_idx.headers.get("location", ""))
    r_html = c.get(f"{BASE}/static/index.html")
    ok("前端页面可访问", r_html.status_code == 200 and len(r_html.text) > 20000, f"len={len(r_html.text)}")

    # 清理：无（保留验收数据供用户查看）
    print("\n" + "=" * 40)
    print(f"验收结果：PASS {len(PASSED)} 项，FAIL {len(FAILED)} 项")
    if FAILED:
        for f in FAILED:
            print("  -", f)
        sys.exit(1)
    print("ALL PASS ✅")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        print("\n验收中止：出现未捕获异常")
        sys.exit(2)
