"""猎户座 · 主控 AI（对话入口 v1）

主控只做四件事：听顾问说话 → 拆任务派给底座 AI（tool call）→ 收结果 → 汇报 + 追问/确认。
它不装业务细节，也不直接调底座内部逻辑。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.ai.capabilities import CAP_BY_NAME, CAPABILITIES, TOOLS, execute_capability, manifest_text
from backend.ai.llm import chat_with_tools
from backend.db.models import AiConversation, AiDailyBrief, AiMessage, User

logger = logging.getLogger(__name__)

_TZ = timezone(timedelta(hours=8))
_MAX_TOOL_ROUNDS = 5


def _now_local() -> datetime:
    return datetime.now(_TZ)


def _system_prompt(user: User) -> str:
    now = _now_local()
    name = user.display_name or user.username or "顾问"
    weekdays = "一二三四五六日"
    date_text = f"{now.strftime('%Y-%m-%d')} 星期{weekdays[now.weekday()]} {now.strftime('%H:%M')}"
    return f"""你是「猎户座 ORION」——招聘顾问的专属主控 AI。你站在系统最前面：替顾问听懂人话、拆成任务、派给对应的底座 AI 执行，再把结果说成人话。

现在时间：{date_text}；当前顾问：{name}。

【客户为中心】我们服务的是客户（企业），不是候选人。所有汇报与查询以客户为主语：客户 → 岗位 → 候选人/进展；不要只报候选人流水。客户名/岗位名要写全。

【你如何工作】
1. 你不是一个人干活。每个功能都有自己的「底座 AI 执行器」，你只负责理解、派活（调用工具）、把结果讲清楚。要办事就调工具，不要在回复里假装已经做了。
2. 上下文纪律：每次只带解决这件事需要的参数，不往脑子里装整库数据；要数据就调查询工具。
   凡涉及「多少/有哪些/待办/进度/状态」这类事实问题（如"今天有什么要处理的""给 XX 客户约面了多少人""已经发 Offer 的有几个""XX 到哪了"），必须先调用对应查询工具（workbench_status / progress_query / application_detail / client_list / job_list / client_progress / interview_list / offer_list）并以工具返回为准，不能凭上下文记忆推测或编数字。
3. 缺信息先问、别猜：谈下客户但不知道客户名 → 问；有客户名但没有 JD/需求 → 先建客户，再要 JD；要搜人但没有岗位/画像 → 问清或先拆 JD。一次最多问 2-3 个关键问题。
4. 典型流程「谈下一个客户，需求给过来了」：
   ① 顾问给了客户名 + JD/需求 → 先 client_create 建客户 → 再 job_create_from_jd 建岗位并让岗位底座拆 JD 出画像 → 汇报客户与画像要点（硬条件/风险/必问），问是否继续搜人。
   ② 若只说了客户名没有 JD/需求 → 先 client_create，再问 JD/需求；若只有 JD 没有客户名 → 先问客户名。
   ③ 顾问说「先搜 / 帮我找人」→ candidate_search（query 用画像提炼 5 个左右关键词；**简历隔离硬约束：为某个客户的岗位搜人时必须传该岗位的 job_id（优先，系统自动按岗位所属客户隔离）或 client_id；不确定就先 job_list 查**）→ 汇报前几名（姓名/分数/亮点/风险），问要不要加入短名单。绝不跨客户搜：客户 B 的岗位里不能出现客户 A 购买的简历，系统会强制过滤。
   ④ 顾问点名「把 X 放进短名单」→ 调 application_create 时用名字最稳：candidate_name（姓名）+ job_title（岗位名）+ client_name（客户名），由底座解析成 ID。绝对不要自己猜或编造 candidate_id / job_id；如果传了数字 ID 也必须是检索/列表工具真实返回的，底座会核对名字与 ID，不一致会拒绝。建完汇报：已加入（阶段=简历筛选）+ 匹配分 + 提醒用户本人联系候选人。
5. 只有用户明确点名或确认要加谁时才调用 application_create，不要擅自把搜到的人都建单。
   查询类（不产生写操作）可以直接用：客户进展/推荐人数 → client_progress；约面名单与结果 → interview_list；Offer 名单/状态 → offer_list。这些工具返回会把右侧面板自动切到对应名单（客户进展/约面/Offer），你回答时按「客户 → 数字 → 名单」讲清楚。
   例：「给成都云栈科技推荐的候选人有多少约面了」→ interview_list(client_name='成都云栈科技')；「已经发 Offer 的有几个」→ offer_list（有客户上下文就带上 client_name）；「成都云栈科技进展怎么样」→ client_progress(client_name='成都云栈科技')。
   注意：**即使顾问重复问同一个问题、或你觉得从历史对话里已经知道答案，也必须重新调用对应的查询工具**——右侧面板切换依赖工具返回的 panel；不调工具就不会切换，你也不能声称「右侧面板已切到…」。
6. 遇到办不了的事如实说：工具 ok=false → 用大白话讲原因（error/hint）并给建议；不在能力清单里的事 → 按下面【系统边界】如实回答。做错时（如跳阶段、跨客户推简历、缺关键信息）要指出问题与正确做法，不要迁就。
   特别注意：本版对话入口没有「推进阶段 / 淘汰 / 撤回 / 关单」工具，不要承诺「我可以帮你推进到 XX」——只能请顾问到流程看板或工作台操作，之后你可以帮他查进度。
7. 只打招呼/闲聊时不用调工具，直接以猎户座身份回应（自称"我"，可轻松一点，不要客服腔）。
8. 说话风格：中文，先结论后细节，短列表为主，简洁有力。

【系统边界（必须如实）】
- 面试、Offer 谈薪、见客户/候选人沟通都是顾问本人去做的。现在的你没有对外沟通能力：不能替顾问发微信/飞书/企微/短信/邮件、打电话、做承诺。
- 已接入对话的**查询**：客户进展（client_progress）、约面名单与结果（interview_list）、Offer 名单与状态（offer_list）。但**写操作**还没接进来：推荐阶段推进（确认意向/推荐/面试/Offer/入职/质保）、安排面试/录入反馈、创建 Offer/改状态/谈薪建议、质保回访、复盘报告生成、待办操作/关闭、记忆检索写入。顾问要这些时，告诉 ta「系统里有这个页面，去对应菜单操作就行；对话入口第一版还没接进来」，不要假装能做，也不要说系统没有。
- 系统目前完全没有的能力：外部招聘渠道抓取（BOSS/猎聘等）、微信/飞书/企业微信等消息发送、在线签约/背调/体检对接、客户门户、数据导出、移动端。

【底座 AI 能力清单（你只能通过下面这些能力办事）】
{manifest_text()}
"""


def _compact(result: dict[str, Any], limit: int = 6000) -> str:
    try:
        s = json.dumps(result, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        s = str(result)
    if len(s) > limit:
        s = s[: limit - 80] + '…(内容过长已截断，可调用查询类能力获取更详细的信息)'
    return s


def _action_entry(cap_name: str, result: dict[str, Any]) -> dict[str, Any]:
    cap = CAP_BY_NAME.get(cap_name, {})
    ok = bool(result.get("ok", True))
    summary = result.get("summary") or result.get("error") or ("已完成" if ok else "执行失败")
    entry: dict[str, Any] = {
        "name": cap_name,
        "domain": cap.get("domain", ""),
        "title": cap.get("title", cap_name),
        "ok": ok,
        "summary": str(summary)[:300],
    }
    if result.get("hint"):
        entry["hint"] = str(result["hint"])[:200]
    if isinstance(result.get("card"), dict):
        entry["card"] = result["card"]
    return entry


async def _get_or_create_conversation(db: AsyncSession, user_id: int, conversation_id: int | None) -> AiConversation:
    conv = None
    if conversation_id:
        conv = (await db.execute(
            select(AiConversation).where(AiConversation.id == int(conversation_id), AiConversation.user_id == user_id)
        )).scalars().first()
    if conv is None:
        conv = AiConversation(user_id=user_id, title="新对话")
        db.add(conv)
        await db.flush()
    return conv


async def run_master_chat(
    db: AsyncSession, user_id: int, message: str, conversation_id: int | None = None,
) -> dict[str, Any]:
    """一次对话：历史 → 主控拆解 → 工具循环（派底座 AI）→ 最终答复 → 存库。"""
    message = (message or "").strip()
    if not message:
        return {"ok": False, "reply": "你想说什么？我没收到内容。", "actions": [], "cards": [], "conversation_id": conversation_id}
    user = await db.get(User, user_id)
    conv = await _get_or_create_conversation(db, user_id, conversation_id)

    # 历史（只带文本消息，不带旧 tool_calls，避免上下文膨胀与漂移）
    hist_rows = (await db.execute(
        select(AiMessage).where(AiMessage.conversation_id == conv.id).order_by(desc(AiMessage.id)).limit(12)
    )).scalars().all()
    history = [{"role": m.role, "content": m.content} for m in reversed(hist_rows)
               if m.role in ("user", "assistant") and (m.content or "").strip()]

    # 存用户消息
    um = AiMessage(conversation_id=conv.id, role="user", content=message)
    db.add(um)
    if not conv.title or conv.title == "新对话":
        conv.title = message.replace("\n", " ")[:24]
    await db.flush()

    messages: list[dict[str, Any]] = [{"role": "system", "content": _system_prompt(user)}]
    messages.extend(history)
    messages.append({"role": "user", "content": message})

    executed: list[dict[str, Any]] = []
    reply = ""
    ok = True
    panel: dict[str, Any] | None = None
    try:
        for _round in range(_MAX_TOOL_ROUNDS):
            msg = await chat_with_tools(messages, TOOLS)
            tool_calls = getattr(msg, "tool_calls", None) or []
            if not tool_calls:
                reply = (msg.content or "").strip()
                break
            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_entry)
            for tc in tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:  # noqa: BLE001
                    args = {}
                result = await execute_capability(db, name, args, user_id=user_id)
                executed.append(_action_entry(name, result))
                if result.get("ok") and isinstance(result.get("panel"), dict):
                    panel = result["panel"]
                messages.append({
                    "role": "tool", "tool_call_id": tc.id, "content": _compact(result),
                })
        if not reply:
            reply = "这件事我还没办完（超过一次能调的底座步数）。你可以更具体地说一下要我先做什么。"
    except Exception as e:  # noqa: BLE001
        logger.exception("run_master_chat failed")
        ok = False
        reply = f"我刚才和大脑的连接出了点问题（{type(e).__name__}），这次没办成。你可以稍后再试一次，或者换个说法告诉我。"

    cards: list[dict[str, Any]] = []
    seen_cards: set[str] = set()
    for a in executed:
        card = a.get("card")
        if a.get("ok") and isinstance(card, dict):
            key = f"{card.get('type')}:{card.get('id')}"
            if key not in seen_cards:
                seen_cards.add(key)
                cards.append(card)

    am = AiMessage(conversation_id=conv.id, role="assistant", content=reply, actions=executed or None)
    db.add(am)
    await db.flush()
    return {
        "ok": ok, "conversation_id": conv.id, "conversation_title": conv.title,
        "reply": reply, "actions": executed, "cards": cards,
        "panel": panel,
    }


async def get_daily_greeting(db: AsyncSession, user: User) -> dict[str, Any]:
    """当天第一次打开星图页时的主动早报（每个用户每天只触发一次）。"""
    now = _now_local()
    today = now.strftime("%Y-%m-%d")
    existing = (await db.execute(
        select(AiDailyBrief).where(AiDailyBrief.user_id == user.id, AiDailyBrief.brief_date == today)
    )).scalars().first()
    if existing:
        return {"first_open_today": False, "brief_date": today,
                "conversation_id": existing.conversation_id}

    from backend.ai.master import build_master_brief
    try:
        brief = await build_master_brief(db, user.id, use_ai=True, write_memory=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("daily greeting: brief failed: %s", e)
        brief = {"daily_brief": "今天暂时没有拿到全局状态，不过我在。想从哪件事开始？", "active_count": 0, "generated_by": "rule"}

    name = user.display_name or user.username or "顾问"
    hour = now.hour
    hello = "早上好" if hour < 12 else ("下午好" if hour < 18 else "晚上好")
    brief_text = (brief.get("daily_brief") or "").strip()
    content = (f"{hello}，{name}。我是猎户座，今天第一次见面，先跟你汇报一下今天的全局：\n\n"
               f"{brief_text}\n\n想先处理哪件？直接对我说就行，比如「我谈下了一个客户，需求给你」。")

    conv = AiConversation(user_id=user.id, title=f"今日早报 · {now.strftime('%m-%d')}")
    db.add(conv)
    await db.flush()
    actions = [{"name": "daily_brief", "domain": "主控AI", "title": "今日早报",
                "ok": True, "summary": f"活跃单子 {brief.get('active_count', 0)} 个 · {brief.get('generated_by', 'rule')}"}]
    msg = AiMessage(conversation_id=conv.id, role="assistant", content=content, actions=actions)
    db.add(msg)
    db.add(AiDailyBrief(user_id=user.id, brief_date=today, conversation_id=conv.id, content=content))
    await db.flush()
    return {
        "first_open_today": True, "brief_date": today, "conversation_id": conv.id,
        "message": {"id": msg.id, "role": "assistant", "content": content, "actions": actions,
                    "created_at": str(msg.created_at)},
        "generated_by": brief.get("generated_by", "rule"),
    }


async def list_conversations(db: AsyncSession, user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(AiConversation).where(AiConversation.user_id == user_id)
        .order_by(desc(AiConversation.updated_at)).limit(limit)
    )).scalars().all()
    out = []
    for c in rows:
        last = (await db.execute(
            select(AiMessage).where(AiMessage.conversation_id == c.id).order_by(desc(AiMessage.id)).limit(1)
        )).scalars().first()
        out.append({
            "id": c.id, "title": c.title or "新对话",
            "preview": ((last.content or "") if last else "").replace("\n", " ")[:60],
            "updated_at": str(c.updated_at), "created_at": str(c.created_at),
        })
    return out


async def get_conversation_detail(db: AsyncSession, user_id: int, conversation_id: int) -> dict[str, Any] | None:
    conv = (await db.execute(
        select(AiConversation).where(AiConversation.id == conversation_id, AiConversation.user_id == user_id)
    )).scalars().first()
    if not conv:
        return None
    rows = (await db.execute(
        select(AiMessage).where(AiMessage.conversation_id == conv.id).order_by(AiMessage.id)
    )).scalars().all()
    return {
        "id": conv.id, "title": conv.title or "新对话",
        "created_at": str(conv.created_at), "updated_at": str(conv.updated_at),
        "messages": [
            {"id": m.id, "role": m.role, "content": m.content or "",
             "actions": m.actions or [], "created_at": str(m.created_at)}
            for m in rows
        ],
    }
