"""文本切块：通用固定窗口 + 简历/JD 结构化分段"""
from __future__ import annotations

import re

_SENT_SPLIT = re.compile(r'(?<=[。！？；\n])\s*')


def fixed_chunker(text: str, chunk_size: int = 400, overlap: int = 80) -> list[str]:
    if not text or not text.strip():
        return []
    text = text.strip()
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start += chunk_size - overlap
    return chunks


def semantic_chunker(text: str, max_chunk: int = 500, min_chunk: int = 100) -> list[str]:
    if not text or not text.strip():
        return []
    text = text.strip()
    sentences = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    chunks = []
    buf = ""
    for s in sentences:
        if len(buf) + len(s) > max_chunk and len(buf) >= min_chunk:
            chunks.append(buf.strip())
            buf = s
        else:
            buf += s
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


# --- 简历专用分段 ---
_SECTION_PATTERNS = [
    ("personal_info", re.compile(r'基本信息|个人[信息概况]|个人信息|个人概况', re.I)),
    ("work_exp", re.compile(r'工作[经历经验]|工作经验|从业经历|工作履历', re.I)),
    ("project_exp", re.compile(r'项目[经历经验]|项目经验|项目实践', re.I)),
    ("education", re.compile(r'教育[经历背景]|学历|学习经历|学校', re.I)),
    ("skills", re.compile(r'技能[特长清单]?|专业技能|技术栈|证书[资质]?', re.I)),
    ("self_eval", re.compile(r'自我评价|个人评价|自我描述', re.I)),
]


def resume_chunker(text: str, max_chunk: int = 500) -> list[dict]:
    """简历分段：识别段落标题，分为6类段"""
    if not text or not text.strip():
        return []
    text = text.strip()
    lines = text.split("\n")
    sections: list[tuple[str, str]] = []
    current_section = "personal_info"
    current_content = ""

    for line in lines:
        stripped = line.strip()
        if not stripped:
            current_content += "\n"
            continue
        matched = None
        if len(stripped) <= 30:
            for sec_name, pat in _SECTION_PATTERNS:
                if pat.search(stripped):
                    matched = sec_name
                    break
        if matched:
            if current_content.strip():
                sections.append((current_section, current_content.strip()))
            current_section = matched
            current_content = ""
        else:
            current_content += stripped + "\n"

    if current_content.strip():
        sections.append((current_section, current_content.strip()))

    result = []
    for sec_name, content in sections:
        for i, chunk in enumerate(fixed_chunker(content, max_chunk, overlap=60)):
            result.append({"text": chunk, "section": sec_name, "chunk_index": i})
    return result


# --- JD 专用分段 ---
_JD_SECTIONS = [
    ("duties", re.compile(r'岗位[职责说明]|工作[职责内容]|职位[职责描述]|主要职责', re.I)),
    ("requirements", re.compile(r'任职[资格要求]|职位[要求资格]|应聘[要求资格]|能力要求', re.I)),
    ("bonus", re.compile(r'加分[项条件]|优先[条件录用]|prefer', re.I)),
]
JD_SECTIONS_ORDER = ["duties", "requirements", "bonus", "other"]


def jd_chunker(text: str, max_chunk: int = 500) -> list[dict]:
    """JD专用分段：岗位职责/任职要求/加分项"""
    if not text or not text.strip():
        return []

    current_section = "other"
    sections: dict[str, str] = {k: "" for k in JD_SECTIONS_ORDER}
    lines = text.strip().split("\n")

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        matched = None
        if len(stripped) <= 30:
            for sec_name, pat in _JD_SECTIONS:
                if pat.search(stripped):
                    matched = sec_name
                    break
        if matched:
            current_section = matched
        else:
            sections[current_section] += stripped + "\n"

    result = []
    for sec_name in JD_SECTIONS_ORDER:
        content = sections[sec_name].strip()
        if not content:
            continue
        for i, chunk in enumerate(fixed_chunker(content, max_chunk, overlap=60)):
            result.append({"text": chunk, "section": sec_name, "chunk_index": i})
    return result