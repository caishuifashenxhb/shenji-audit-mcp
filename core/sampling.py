"""抽凭底稿与往来函证清单：按重要性水平和风险档分层选样。"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pandas as pd

from .journal_loader import normalize_journal
from .tb_loader import normalize_trial_balance
from .utils import fmt_num, result_json, write_json, write_markdown, write_workbook


RISK_FACTOR = {"low": 0.01, "medium": 0.0075, "high": 0.005}
HIGH_RISK_ACCOUNTS = ["银行存款", "应收账款", "其他应收款", "应付账款", "其他应付款", "营业收入", "营业成本", "库存现金"]
CONFIRM_ACCOUNTS = ["应收账款", "预付账款", "其他应收款", "应付账款", "预收账款", "其他应付款", "短期借款", "长期借款"]


def _sample_indices(items: list[dict], n: int, key: str) -> list[int]:
    """分层选样：先按金额降序取前 60%，其余随机等距抽取。"""
    if n <= 0 or not items:
        return []
    n = min(n, len(items))
    ordered = sorted(range(len(items)), key=lambda i: items[i].get(key, 0), reverse=True)
    high = max(1, math.ceil(n * 0.6))
    picked = ordered[:high]
    rest = ordered[high:]
    if rest and n - high > 0:
        step = max(1, len(rest) // (n - high))
        picked += rest[::step][: n - high]
    return sorted(set(picked))


def generate_sampling_and_confirmation(
    balance_path: str | None = None,
    journal_path: str | None = None,
    output_dir: str = "output",
    risk: str = "high",
    materiality_base: float | None = None,
    company: str = "",
    audit_year: int | None = None,
) -> dict[str, Any]:
    """按重要性水平与风险档抽凭，输出抽查底稿与函证清单。"""
    if not journal_path:
        raise ValueError("抽凭必须提供序时账路径 journal_path")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    jr = normalize_journal(journal_path)
    tb = normalize_trial_balance(balance_path) if balance_path else None

    # 重要性水平基准
    if materiality_base is None:
        if tb:
            materiality_base = sum(r["end_debit"] for r in tb["records"] if "营业收入" in r["name"])
        if not materiality_base:
            materiality_base = jr["totals"]["debit"]
    materiality = materiality_base * RISK_FACTOR.get(risk, 0.005)
    sampling_threshold = materiality * 0.3  # 单笔抽查阈值

    # 高风险凭证池
    high_risk_vouchers = [
        v for v in jr["vouchers"]
        if max(v["debit"], v["credit"]) >= sampling_threshold
        or any(k in v["summary"] for k in HIGH_RISK_ACCOUNTS)
    ]
    n_sample = max(5, min(40, math.ceil(len(high_risk_vouchers) * (0.3 if risk == "high" else 0.2 if risk == "medium" else 0.1))))
    picked = _sample_indices(high_risk_vouchers, n_sample, "debit")
    sample_rows = []
    for idx in picked:
        v = high_risk_vouchers[idx]
        sample_rows.append(
            {
                "凭证字号": v["voucher"],
                "日期": v["date"],
                "摘要": v["summary"],
                "借方金额": v["debit"],
                "贷方金额": v["credit"],
                "分录行数": v["lines"],
                "抽凭原因": "金额超过抽查阈值" if max(v["debit"], v["credit"]) >= sampling_threshold else "高风险摘要/科目",
                "检查结论": "待执行",
                "底稿索引": f"X-{len(sample_rows)+1:03d}",
            }
        )
    df_sample = pd.DataFrame(sample_rows) if sample_rows else pd.DataFrame([{"提示": "未抽取到符合阈值的凭证"}])

    # 往来函证清单：从 TB 取余额较大的往来科目
    confirm_rows = []
    if tb:
        for r in tb["records"]:
            if any(k in r["name"] for k in CONFIRM_ACCOUNTS) and abs(r["end_net"]) >= materiality * 0.05:
                confirm_rows.append(
                    {
                        "科目名称": r["name"],
                        "期末余额": r["end_net"],
                        "函证方式": "积极式" if abs(r["end_net"]) >= materiality * 0.2 else "消极式",
                        "选样理由": "余额超过重要性水平 5%",
                        "回函状态": "待发函",
                        "底稿索引": f"H-{len(confirm_rows)+1:03d}",
                    }
                )
    df_confirm = pd.DataFrame(confirm_rows) if confirm_rows else pd.DataFrame([{"提示": "余额表未提供或往来余额较小"}])

    df_calc = pd.DataFrame(
        [
            {"项目": "重要性水平基准", "金额/比例": materiality_base, "说明": "营业收入发生额或资产总额"},
            {"项目": f"重要性水平（{risk} 档）", "金额/比例": materiality, "说明": f"比例 {RISK_FACTOR.get(risk, 0.005)*100:.2f}%"},
            {"项目": "单笔抽查阈值", "金额/比例": sampling_threshold, "说明": "重要性水平 30%"},
            {"项目": "高风险凭证池", "金额/比例": len(high_risk_vouchers), "说明": "按阈值或高风险摘要筛选"},
            {"项目": "拟抽凭数量", "金额/比例": len(sample_rows), "说明": "分层选样"},
            {"项目": "拟函证往来科目数", "金额/比例": len(confirm_rows), "说明": "余额≥重要性 5%"},
        ]
    )

    xlsx = out / "抽凭底稿与函证清单.xlsx"
    write_workbook(
        xlsx,
        {"重要性水平计算": df_calc, "凭证抽查汇总": df_sample, "往来函证清单(H表)": df_confirm, "序时账凭证池": pd.DataFrame(jr["vouchers"])},
        titles={
            "重要性水平计算": f"{company or '被审计单位'} {audit_year or ''} 重要性水平与抽样参数",
            "凭证抽查汇总": "凭证抽查底稿（X表）",
            "往来函证清单(H表)": "往来款项函证清单（H表）",
        },
    )

    # 询证函模板
    letters = []
    for row in confirm_rows[:10]:
        letters.append(
            f"### 询证函 — {row['科目名称']}\n\n"
            f"致：{company or '被审计单位'} 相关往来单位\n\n"
            f"截至 {audit_year or '____'} 年 12 月 31 日，本单位与贵单位的下列往来余额列示如下：\n\n"
            f"| 科目 | 期末余额 |\n| --- | ---: |\n| {row['科目名称']} | {fmt_num(row['期末余额'])} |\n\n"
            "上述信息如与贵单位记录相符，请在本函下端「信息证明无误」处签章证明；如有不符，请在「信息不符」处列明不符金额及原因。\n\n"
            "回函请寄：__________ 会计师事务所 __________（地址：__________）\n"
        )
    md_lines = [
        f"# {company or '被审计单位'} 抽凭底稿与往来函证方案",
        "",
        "## 一、重要性水平与抽样参数",
        "",
        df_calc.to_markdown(index=False),
        "",
        "## 二、凭证抽查汇总（X表）",
        "",
        df_sample.to_markdown(index=False),
        "",
        "## 三、往来函证清单（H表）",
        "",
        df_confirm.to_markdown(index=False),
        "",
        "## 四、询证函模板（前 10 项）",
        "",
        "\n\n".join(letters) if letters else "（无符合条件的往来科目）",
        "",
        "> 本方案由审计小兵 MCP 自动生成，抽样结果与函证范围需注册会计师结合职业判断确定，不构成专业意见。",
    ]
    md = write_markdown(out / "抽凭与函证方案说明.md", "\n".join(md_lines))
    jp = write_json(
        out / "抽凭与函证_数据.json",
        {
            "risk": risk,
            "materiality": materiality,
            "sampling_threshold": sampling_threshold,
            "sample_count": len(sample_rows),
            "confirm_count": len(confirm_rows),
            "warnings": jr["warnings"] + (tb["warnings"] if tb else []),
        },
    )

    return result_json(
        "success",
        message=f"抽凭 {len(sample_rows)} 笔，往来函证 {len(confirm_rows)} 项；重要性水平 {fmt_num(materiality)}",
        excel=str(xlsx.resolve()),
        markdown=md,
        json=jp,
        materiality=materiality,
        sample_count=len(sample_rows),
        confirm_count=len(confirm_rows),
        warnings=jr["warnings"] + (tb["warnings"] if tb else []),
    )
