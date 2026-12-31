"""把蓝图/手册/需求确认单提取为纯文本（写到 docs/_src_text/）"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

SRC = Path(r"C:\Users\qs\Desktop\job\招聘系统")
OUT = Path(r"D:\own-projects\orion\docs\_src_text")
OUT.mkdir(parents=True, exist_ok=True)


def html_to_text(p: Path) -> str:
    html = p.read_text(encoding="utf-8", errors="ignore")
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    # 压缩连续重复空行
    return "\n".join(lines)


def main() -> None:
    files = [
        "猎户座 · AI 原生招聘系统 — 产品说明V2.html",
        "猎户座ORION_内部作业手册_v1.html",
        "ORION_系统架构图_V1.html",
    ]
    for name in files:
        p = SRC / name
        if not p.exists():
            print("missing", p)
            continue
        text = html_to_text(p)
        out = OUT / (re.sub(r"[^\w\u4e00-\u9fff]+", "_", p.stem)[:60] + ".txt")
        out.write_text(text, encoding="utf-8")
        print(f"{name}: {len(text)} chars -> {out.name}")

    # PDF 需求确认单
    pdf = SRC / "FA成都招聘中心-需求确认单-V4.pdf"
    try:
        import fitz
        doc = fitz.open(str(pdf))
        parts = []
        for i, page in enumerate(doc):
            parts.append(f"\n===== PAGE {i+1} =====\n" + page.get_text())
        text = "\n".join(parts)
        out = OUT / "FA成都招聘中心_需求确认单_V4.txt"
        out.write_text(text, encoding="utf-8")
        print(f"PDF pages={len(doc)} chars={len(text)} -> {out.name}")
    except Exception as e:  # noqa: BLE001
        print("pdf extract failed:", e)
        try:
            import pdfplumber
            with pdfplumber.open(str(pdf)) as f:
                text = "\n".join(f"\n===== PAGE {i+1} =====\n" + (pg.extract_text() or "") for i, pg in enumerate(f.pages))
            (OUT / "FA成都招聘中心_需求确认单_V4.txt").write_text(text, encoding="utf-8")
            print("pdfplumber ok chars", len(text))
        except Exception as e2:  # noqa: BLE001
            print("pdfplumber failed:", e2)


if __name__ == "__main__":
    main()
