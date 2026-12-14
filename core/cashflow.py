"""现金流量表（间接法）：由科目余额表 + 序时账编制，并校验补充资料勾稽。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .tb_loader import normalize_trial_balance
from .utils import fmt_num, result_json, write_json, write_markdown, write_workbook


def _sum_accounts(records: list[dict], keywords: list[str], field: str = "period_debit") -> float:
    """按科目名称关键词汇总发生额。"""
    total = 0.0
    for r in records:
        name = r["name"]
        if any(k in name for k in keywords):
            total += r.get(field, 0.0)
    return total


def _net_change(records: list[dict], keywords: list[str], exclude: list[str] | None = None) -> float:
    """计算科目期末-期初净变动（资产类：增加为负向现金流调整）。"""
    total = 0.0
    exclude = exclude or []
    for r in records:
        name = r["name"]
        if any(k in name for k in keywords) and not any(e in name for e in exclude):
            total += r["end_net"] - (r["begin_debit"] - r["begin_credit"])
    return total


def generate_cashflow(
    balance_path: str,
    journal_path: str | None = None,
    output_dir: str = "output",
    net_profit: float | None = None,
    company: str = "",
    period: str = "本期",
) -> dict[str, Any]:
    """用余额表（可加序时账）编制间接法现金流量表及补充资料。"""
    tb = normalize_trial_balance(balance_path, company=company, period=period)
    recs = tb["records"]

    # 净利润：优先外部传入，否则从本年利润/未分配利润科目推断
    if net_profit is None:
        net_profit = _net_change(recs, ["本年利润", "未分配利润"])

    # 非现金项目（取自损益类科目发生额）
    impairment = _sum_accounts(recs, ["资产减值损失", "信用减值损失"])
    depreciation = _sum_accounts(recs, ["折旧"])
    amortization = _sum_accounts(recs, ["摊销"])
    disposal_loss = _sum_accounts(recs, ["处置固定资产", "处置无形资产", "资产处置损益"])
    financial_exp = _sum_accounts(recs, ["财务费用"]) - _sum_accounts(recs, ["利息收入"])
    investment_loss = _sum_accounts(recs, ["投资收益", "投资损失"])

    # 营运资本变动（资产增加视为现金流出，负债增加视为现金流入）
    inv_change = _net_change(recs, ["存货"])
    ar_change = _net_change(recs, ["应收账款", "应收票据", "预付账款", "其他应收款"])
    ap_change = _net_change(recs, ["应付账款", "应付票据", "预收账款", "合同负债", "其他应付款"])

    operating_cf = (
        net_profit
        + impairment
        + depreciation
        + amortization
        + disposal_loss
        + financial_exp
        - investment_loss
        - inv_change
        - ar_change
        + ap_change
    )

    # 现金及现金等价物净增加额
    cash_start = sum(r["begin_debit"] - r["begin_credit"] for r in recs if any(k in r["name"] for k in ["库存现金", "银行存款", "其他货币资金"]))
    cash_end = sum(r["end_debit"] - r["end_credit"] for r in recs if any(k in r["name"] for k in ["库存现金", "银行存款", "其他货币资金"]))
    cash_increase = cash_end - cash_start

    # 投资/筹资活动（简化：从长期资产与借款/权益科目变动推断）
    investing_cf = -_net_change(recs, ["固定资产", "在建工程", "无形资产", "长期股权投资"])
    financing_cf = _net_change(recs, ["短期借款", "长期借款", "实收资本", "股本", "资本公积"])

    # 勾稽差异
    diff = operating_cf + investing_cf + financing_cf - cash_increase

    main = pd.DataFrame(
        [
            {"项目": "一、经营活动产生的现金流量", "金额": None, "说明": ""},
            {"项目": "  净利润", "金额": net_profit, "说明": "起点"},
            {"项目": "  加：资产减值准备/信用减值准备", "金额": impairment, "说明": "非现金项目"},
            {"项目": "  固定资产折旧等", "金额": depreciation, "说明": "非现金项目"},
            {"项目": "  无形资产/长期待摊费用摊销", "金额": amortization, "说明": "非现金项目"},
            {"项目": "  处置长期资产损失(收益以-号)", "金额": disposal_loss, "说明": "非经营项目"},
            {"项目": "  财务费用(收益以-号)", "金额": financial_exp, "说明": "非经营项目"},
            {"项目": "  投资损失(收益以-号)", "金额": -investment_loss, "说明": "非经营项目"},
            {"项目": "  存货的减少(增加以-号)", "金额": -inv_change, "说明": "营运资本"},
            {"项目": "  经营性应收项目的减少(增加以-号)", "金额": -ar_change, "说明": "营运资本"},
            {"项目": "  经营性应付项目的增加(减少以-号)", "金额": ap_change, "说明": "营运资本"},
            {"项目": "经营活动产生的现金流量净额", "金额": operating_cf, "说明": "间接法计算结果"},
            {"项目": "二、投资活动产生的现金流量净额", "金额": investing_cf, "说明": "简化推断，需人工复核"},
            {"项目": "三、筹资活动产生的现金流量净额", "金额": financing_cf, "说明": "简化推断，需人工复核"},
            {"项目": "四、汇率变动对现金的影响", "金额": 0.0, "说明": "如有外币业务需手工补充"},
            {"项目": "五、现金及现金等价物净增加额", "金额": cash_increase, "说明": "期末现金-期初现金"},
            {"项目": "勾稽差异(间接法三大活动合计-现金净增加)", "金额": diff, "说明": "差异需逐笔核查/补充分类调整"},
        ]
    )

    supplement = pd.DataFrame(
        [
            {"项目": "将净利润调节为经营活动现金流量", "本期金额": net_profit, "上期金额": None},
            {"项目": "经营活动产生的现金流量净额", "本期金额": operating_cf, "上期金额": None},
            {"项目": "现金的期末余额", "本期金额": cash_end, "上期金额": cash_start},
            {"项目": "减：现金的期初余额", "本期金额": cash_start, "上期金额": None},
            {"项目": "现金及现金等价物净增加额", "本期金额": cash_increase, "上期金额": None},
            {"项目": "间接法与直接法差异", "本期金额": diff, "上期金额": None},
        ]
    )

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    xlsx = out / "现金流量表_间接法.xlsx"
    write_workbook(
        xlsx,
        {"现金流量表(间接法)": main, "补充资料": supplement, "标准余额表": pd.DataFrame(recs)},
        titles={
            "现金流量表(间接法)": f"{company or '被审计单位'} {period} 现金流量表（间接法）",
            "补充资料": "现金流量表补充资料与勾稽检查",
        },
    )

    md_lines = [
        f"# {company or '被审计单位'} {period} 现金流量表（间接法）",
        "",
        main.to_markdown(index=False),
        "",
        "## 勾稽结论",
        "",
        f"- 现金净增加额：{fmt_num(cash_increase)}",
        f"- 三大活动合计：{fmt_num(operating_cf + investing_cf + financing_cf)}",
        f"- 差异：**{fmt_num(diff)}**",
        "- " + ("差异在容差范围内，勾稽通过" if abs(diff) <= 1 else "存在差异，需按序时账逐笔补充经营/投资/筹资分类并核查"),
        "",
        "> 依据《企业会计准则第31号——现金流量表》第八条、第十六条。本表由审计小兵 MCP 自动生成，仅供复核参考，不构成专业意见。",
    ]
    md = write_markdown(out / "现金流量表编制说明.md", "\n".join(md_lines))
    jp = write_json(
        out / "现金流量表_数据.json",
        {
            "net_profit": net_profit,
            "operating_cf": operating_cf,
            "investing_cf": investing_cf,
            "financing_cf": financing_cf,
            "cash_increase": cash_increase,
            "diff": diff,
            "warnings": tb["warnings"],
        },
    )

    return result_json(
        "success",
        message=f"现金流量表已编制，勾稽差异 {fmt_num(diff)}",
        excel=str(xlsx.resolve()),
        markdown=md,
        json=jp,
        operating_cf=operating_cf,
        cash_increase=cash_increase,
        diff=diff,
        warnings=tb["warnings"],
    )
