"""准则原文检索：本地已核对知识库，每个结论绑定条款、来源与核对日期。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .utils import result_json


DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "standards.json"


def search_standards(
    query: str,
    limit: int = 5,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """按关键词检索会计准则原文，返回条款、原文、来源与核对日期。"""
    p = Path(db_path) if db_path else DEFAULT_DB
    if not p.exists():
        raise FileNotFoundError(f"准则库不存在：{p}")
    records = json.loads(p.read_text(encoding="utf-8"))
    q = query.strip().lower()
    if not q:
        return result_json("success", message="请输入检索关键词", results=[])

    scored: list[tuple[int, dict]] = []
    for rec in records:
        hay = " ".join(
            [rec.get("standard", ""), rec.get("article", ""), rec.get("title", ""), rec.get("text", ""), " ".join(rec.get("keywords", []))]
        ).lower()
        score = 0
        for kw in [k.strip() for k in q.replace("，", " ").replace(",", " ").split() if k.strip()]:
            if kw in hay:
                score += hay.count(kw)
        if q in hay:
            score += 10
        if score:
            scored.append((score, rec))
    scored.sort(key=lambda x: -x[0])
    results = [
        {
            "id": r["id"],
            "准则": r["standard"],
            "条款": r["article"],
            "标题": r["title"],
            "原文": r["text"],
            "来源": r["source"],
            "核对日期": r.get("verified_date", ""),
            "提示": r.get("note", ""),
            "相关度": s,
        }
        for s, r in scored[:limit]
    ]
    return result_json(
        "success",
        message=f"检索到 {len(results)} 条相关准则" if results else "未检索到匹配条款，建议补充本地准则库或联网核对",
        query=query,
        results=results,
    )
