"""LLM 调用层：DeepSeek + 公司网关，指数退避重试"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from openai import AsyncOpenAI

from backend.config import settings

logger = logging.getLogger(__name__)

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        kwargs: dict[str, Any] = dict(
            api_key=settings.llm_api_key or "",
            timeout=60.0,
            max_retries=0,
        )
        if settings.llm_base_url:
            kwargs["base_url"] = settings.llm_base_url
        _client = AsyncOpenAI(**kwargs)
        logger.info("llm: client ready, model=%s base=%s", settings.llm_model, settings.llm_base_url)
    return _client


async def chat(messages: list[dict], temperature: float = 0.3, max_tokens: int = 2048) -> str:
    """发送对话，返回文本。3次指数退避，60s超时。"""
    last_err = None
    for attempt in range(3):
        try:
            client = _get_client()
            resp = await client.chat.completions.create(
                model=settings.llm_model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = resp.choices[0].message.content or ""
            usage = resp.usage
            if usage:
                logger.info("llm: chat ok, tokens in=%d out=%d", usage.prompt_tokens, usage.completion_tokens)
            return content
        except Exception as e:
            last_err = e
            wait = 2 ** attempt
            logger.warning("llm: attempt %d failed (%s), retry in %ds", attempt + 1, e, wait)
            await asyncio.sleep(wait)
    raise RuntimeError("LLM call failed after 3 retries: {}".format(last_err))


async def chat_json(messages: list[dict], temperature: float = 0.1, max_tokens: int = 2048) -> dict:
    """发送对话，返回 JSON dict。自动加 '请以JSON格式返回' 到 system prompt。"""
    system_added = False
    msgs = list(messages)
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = dict(msgs[0])
        msgs[0]["content"] = msgs[0]["content"] + "\n\n请始终以有效的 JSON 格式返回结果，不要包含其他文本。"
        system_added = True
    if not system_added:
        msgs.insert(0, {"role": "system", "content": "请始终以有效的 JSON 格式返回结果，不要包含其他文本。"})

    last_err = None
    for attempt in range(3):
        try:
            client = _get_client()
            resp = await client.chat.completions.create(
                model=settings.llm_model,
                messages=msgs,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            content = resp.choices[0].message.content or "{}"
            import json
            import re
            text = content.strip()
            if text.startswith("```"):
                text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
                text = re.sub(r"\s*```$", "", text)
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                m = re.search(r"\{.*\}", text, re.S) or re.search(r"\[.*\]", text, re.S)
                if m:
                    return json.loads(m.group(0))
                raise
        except Exception as e:
            last_err = e
            wait = 2 ** attempt
            logger.warning("llm: chat_json attempt %d failed (%s)", attempt + 1, e)
            await asyncio.sleep(wait)
    raise RuntimeError("LLM JSON call failed after 3 retries: {}".format(last_err))


async def chat_with_tools(
    messages: list[dict],
    tools: list[dict],
    temperature: float = 0.2,
    max_tokens: int = 2000,
    max_retries: int = 2,
):
    """带 tools 的对话（主控AI 调度底座用）。返回 OpenAI message 对象（可能含 tool_calls）。"""
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            client = _get_client()
            resp = await client.chat.completions.create(
                model=settings.llm_model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                temperature=temperature,
                max_tokens=max_tokens,
            )
            usage = resp.usage
            if usage:
                logger.info("llm: tools ok, tokens in=%d out=%d", usage.prompt_tokens, usage.completion_tokens)
            return resp.choices[0].message
        except Exception as e:  # noqa: BLE001
            last_err = e
            wait = 2 ** attempt
            logger.warning("llm: tools attempt %d failed (%s), retry in %ds", attempt + 1, e, wait)
            if attempt < max_retries:
                await asyncio.sleep(wait)
    raise RuntimeError("LLM tools call failed after retries: {}".format(last_err))
