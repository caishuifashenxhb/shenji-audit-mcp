"""审计报告复核：报表内勾稽、附注加总、附注-报表勾稽、本期-上期衔接。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from .utils import fmt_num, result_json, to_num, write_json, write_markdown, write_workbook


TOLERANCE = 0.5  # 金额容差（元）

# 报表项目 -> 附注科目别名（用于附注与报表勾稽）
NOTE_TO_STATEMENT = {
    "货币资金": ["货币资金"],
    "应收账款": ["应收账款"],
    "存货": ["存货"],
    "固定资产": ["固定资产"],
    "无形资产": ["无形资产"],
    "短期借款": ["短期借款"],
    "应付账款": ["应付账款"],
    "营业收入": ["营业收入"],
    "营业成本": ["营业成本"],
}


def _get(d: dict, *keys: str, default: Any = 0.0) -> Any:
    for k in keys:
        if k in d:
            return d[k]
    return default


def _num(d: dict, *keys: str) -> float:
    return to_num(_get(d, *keys))


def review_audit_report(
    data: dict[str, Any] | str | Path,
    output_dir: str = "output",
    tolerance: float = TOLERANCE,
) -> dict[str, Any]:
    """复核审计报告的金额勾稽。

    data 可以是 dict、JSON 文件路径，结构：
    {
      "current": {
        "balance_sheet": {"资产总计": ..., "负债合计": ..., "所有者权益合计": ..., "货币资金": ...},
        "income_statement": {"营业收入": ..., "净利润": ...},
        "notes": {"货币资金": {"库存现金": ..., "银行存款": ..., "合计": ...}}
      },
      "prior": { ...同上... }
    }
    """
    if isinstance(data, (str, Path)):
        p = Path(data)
        if not p.exists():
            raise FileNotFoundError(f"复核数据文件不存在：{p}")
        if p.suffix.lower() == ".json":
            data = json.loads(p.read_text(encoding="utf-8"))
        else:
            raise ValueError("目前仅支持 JSON 结构化数据输入；PDF/Word 请先在客户端提取为结构化 JSON")
    if not isinstance(data, dict) or "current" not in data:
        raise ValueError("输入数据必须包含 current 节点")

    cur = data["current"]
    pri = data.get("prior")
    findings: list[dict[str, Any]] = []

    def add(level: str, category: str, item: str, expected: float, actual: float, note: str = "") -> None:
        diff = actual - expected
        findings.append(
            {
                "级别": level,
                "类别": category,
                "项目": item,
                "应有金额": expected,
                "实际金额": actual,
                "差额": diff,
                "说明": note or ("勾稽一致" if abs(diff) <= tolerance else "存在差异，建议执行进一步审计程序"),
            }
        )

    # 1. 报表内勾稽
    bs_c = cur.get("balance_sheet", {})
    assets = _num(bs_c, "资产总计", "资产合计")
    liab = _num(bs_c, "负债合计")
    equity = _num(bs_c, "所有者权益合计", "股东权益合计")
    add("报表勾稽", "报表内", "资产=负债+所有者权益", liab + equity, assets,
        "资产总计与负债和所有者权益总计差异" if abs(assets - liab - equity) > tolerance else "平衡")

    is_c = cur.get("income_statement", {})
    net_profit = _num(is_c, "净利润")
    # 净利润与资产负债表未分配利润变动的简化勾稽（不含分红/提取盈余公积调整）
    if "未分配利润" in bs_c and pri and "balance_sheet" in pri:
        ub_cur = _num(bs_c, "未分配利润")
        ub_pri = _num(pri["balance_sheet"], "未分配利润")
        add("报表勾稽", "报表内", "净利润≈未分配利润变动（未考虑分红/提取）", ub_cur - ub_pri, net_profit,
            "若存在差异，请核查利润分配、盈余公积提取及前期差错更正")

    # 2. 附注表内加总
    notes_c = cur.get("notes", {})
    for note_name, note_body in notes_c.items():
        if not isinstance(note_body, dict):
            continue
        total = _num(note_body, "合计", "小计", "总计")
        detail_sum = sum(to_num(v) for k, v in note_body.items() if k not in {"合计", "小计", "总计"})
        if total or detail_sum:
            add("附注勾稽", "附注表内", f"{note_name} 明细加总=合计", total, detail_sum,
                f"附注「{note_name}」明细项之和与合计数核对")

    # 3. 附注与报表勾稽
    bs_flat = {**bs_c, **is_c}
    for note_name, aliases in NOTE_TO_STATEMENT.items():
        if note_name not in notes_c:
            continue
        note_total = _num(notes_c[note_name], "合计", "小计", "总计")
        if note_total == 0:
            continue
        stmt_val = 0.0
        matched = None
        for a in aliases:
            if a in bs_flat:
                stmt_val = _num(bs_flat, a)
                matched = a
                break
        if matched:
            add("附注勾稽", "附注-报表", f"{note_name} 附注合计 = 报表「{matched}」", stmt_val, note_total)

    # 4. 本期与上期衔接
    if pri:
        bs_p = pri.get("balance_sheet", {})
        for item in ["货币资金", "应收账款", "存货", "固定资产", "资产总计", "负债合计", "所有者权益合计"]:
            if item in bs_c and item in bs_p:
                add("跨期勾稽", "本期-上期", f"{item} 本期期初 = 上期期末", _num(bs_p, item), _num(bs_c, item),
                    "本期期初余额应与上期期末余额一致；不一致需核查重分类/前期差错更正")
        # 附注跨期
        notes_p = pri.get("notes", {})
        for note_name in set(notes_c) & set(notes_p):
            vt = _num(notes_c[note_name], "合计", "小计", "总计")
            vp = _num(notes_p[note_name], "合计", "小计", "总计")
            if vt or vp:
                add("跨期勾稽", "附注跨期", f"{note_name} 附注合计 本期 vs 上期", vp, vt)

    df = pd.DataFrame(findings)
    if not df.empty:
        df["差异"] = df["差额"].abs() > tolerance
        df = df.sort_values("差额", key=lambda s: s.abs(), ascending=False)

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    xlsx = out / "审计报告复核簿.xlsx"
    write_workbook(
        xlsx,
        {"复核记录": df, "复核结论": pd.DataFrame([
            {"项目": "复核项目数", "结果": len(findings)},
            {"项目": "存在差异项数", "结果": int(df["差异"].sum()) if not df.empty else 0},
            {"项目": "容差", "结果": tolerance},
            {"项目": "结论", "结果": "存在差异，建议执行进一步审计程序" if (not df.empty and df["差异"].any()) else "勾稽一致（在容差范围内）"},
        ])},
        titles={"复核记录": "审计报告复核记录（报表勾稽 / 附注勾稽 / 跨期衔接）"},
    )

    diff_count = int(df["差异"].sum()) if not df.empty else 0
    md_lines = [
        "# 审计报告复核报告",
        "",
        f"- 复核项目：{len(findings)} 项",
        f"- 存在差异：{diff_count} 项",
        f"- 容差：{fmt_num(tolerance)} 元",
        "",
        "## 复核记录",
        "",
        df.to_markdown(index=False) if not df.empty else "无数据",
        "",
        "> 本复核由审计小兵 MCP 自动执行，仅列示差异与建议程序，不评价报告能否出具、不发表审计意见。",
    ]
    md = write_markdown(out / "审计报告复核报告.md", "\n".join(md_lines))
    jp = write_json(out / "审计报告复核数据.json", {"findings": findings, "diff_count": diff_count, "tolerance": tolerance})

    return result_json(
        "success",
        message=f"复核完成：{len(findings)} 项，发现差异 {diff_count} 项",
        excel=str(xlsx.resolve()),
        markdown=md,
        json=jp,
        diff_count=diff_count,
        findings=findings[:50],
    )
