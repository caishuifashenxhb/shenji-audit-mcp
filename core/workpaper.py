"""底稿编制：两期科目余额表对比 + 波动分析 + 底稿模板清单。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .tb_loader import normalize_trial_balance
from .utils import fmt_num, pct, result_json, write_json, write_markdown, write_workbook


# 常见科目 -> 底稿模板/程序映射（按用户偏好：A 违法 / B 障碍 / C 瑕疵 风险分级思路）
ACCOUNT_WORKPAPER_MAP = {
    "库存现金": ("C01 货币资金-现金", "监盘/倒轧、收支两条线核查"),
    "银行存款": ("C02 货币资金-银行存款", "余额调节表、对账单双向追查、受限资金核查"),
    "其他货币资金": ("C03 货币资金-其他", "保证金/票据/支付宝微信账户核查"),
    "应收账款": ("D01 应收账款", "账龄分析、函证、期后回款、坏账准备重新计算"),
    "预付账款": ("D02 预付账款", "合同核查、账龄、关联方识别、期后结转"),
    "其他应收款": ("D03 其他应收款", "性质分析、账龄、关联方资金占用核查、函证"),
    "存货": ("E01 存货", "出入库截止、计价测试、跌价准备、监盘"),
    "固定资产": ("F01 固定资产", "权属、折旧重新计算、资本化/费用化界限、处置"),
    "在建工程": ("F02 在建工程", "预算/决算、转固时点、利息资本化"),
    "无形资产": ("F03 无形资产", "权属、摊销、研发资本化条件"),
    "短期借款": ("G01 借款", "合同、利率、担保、函证"),
    "应付账款": ("G02 应付账款", "函证、期后付款、暂估冲回"),
    "预收账款": ("G03 合同负债", "合同核查、结转时点"),
    "其他应付款": ("G04 其他应付款", "性质分析、关联方核查、函证"),
    "应付职工薪酬": ("H01 职工薪酬", "计提与发放、社保公积金、个税"),
    "应交税费": ("H02 应交税费", "纳税申报表核对、税负分析"),
    "营业收入": ("I01 营业收入", "截止测试、总额法/净额法判断、收入确认五步法"),
    "营业成本": ("I02 营业成本", "成本结转、料工费分析、毛利率波动"),
    "销售费用": ("I03 销售费用", "招待费/广告费/运输费列报"),
    "管理费用": ("I04 管理费用", "折旧摊销/办公费/中介费列报"),
    "研发费用": ("I05 研发费用", "研发项目辅助账、资本化条件、加计扣除"),
    "财务费用": ("I06 财务费用", "利息支出/收入、汇兑损益"),
}


def _match_template(name: str) -> tuple[str, str]:
    for key, val in ACCOUNT_WORKPAPER_MAP.items():
        if key in name:
            return val
    return ("Z99 其他科目", "科目性质分析、发生额抽查、期末余额确认")


def generate_workpapers(
    current_path: str,
    prior_path: str | None = None,
    output_dir: str = "output",
    company: str = "",
    current_period: str = "本期",
    prior_period: str = "上期",
    threshold_pct: float = 30.0,
    threshold_amount: float = 100000.0,
) -> dict[str, Any]:
    """基于两期科目余额表生成审计底稿初稿。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    cur = normalize_trial_balance(current_path, company=company, period=current_period)
    pri = normalize_trial_balance(prior_path, company=company, period=prior_period) if prior_path else None

    cur_idx = {r["name"]: r for r in cur["records"]}
    pri_idx = {r["name"]: r for r in pri["records"]} if pri else {}

    # 以科目名称为主键合并（编码可能两期不一致）
    all_names = list(dict.fromkeys(list(cur_idx) + list(pri_idx)))
    comparison: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []
    templates: list[dict[str, Any]] = []

    for name in all_names:
        c = cur_idx.get(name, {})
        p = pri_idx.get(name, {})
        c_net = c.get("end_net", 0.0)
        p_net = p.get("end_net", 0.0)
        change = c_net - p_net
        rate = abs(change) / abs(p_net) if p_net else None
        template, procedure = _match_template(name)
        row = {
            "科目编码": c.get("code", "") or p.get("code", ""),
            "科目名称": name,
            f"{current_period}期末": c_net,
            f"{prior_period}期末": p_net,
            "变动额": change,
            "变动率": pct(change, p_net),
            "本期借方发生": c.get("period_debit", 0.0),
            "本期贷方发生": c.get("period_credit", 0.0),
            "建议底稿": template,
            "建议审计程序": procedure,
        }
        comparison.append(row)
        templates.append(
            {
                "科目名称": name,
                "底稿编号": template,
                "风险关注": "高" if (rate is not None and rate >= threshold_pct) or abs(change) >= threshold_amount else "常规",
                "建议程序": procedure,
            }
        )
        if (rate is not None and rate >= threshold_pct) or abs(change) >= threshold_amount:
            flags.append(
                {
                    "科目名称": name,
                    "变动额": change,
                    "变动率": row["变动率"],
                    "关注原因": (
                        f"变动率 {rate*100:.1f}% 超过阈值 {threshold_pct}%"
                        if rate is not None and rate >= threshold_pct
                        else f"变动额 {fmt_num(change)} 超过金额阈值 {fmt_num(threshold_amount)}"
                    ),
                    "建议程序": procedure,
                    "建议底稿": template,
                }
            )

    df_cmp = pd.DataFrame(comparison).sort_values("变动额", key=lambda s: s.abs(), ascending=False)
    df_flag = pd.DataFrame(flags) if flags else pd.DataFrame([{"提示": "未发现达到阈值的重大波动科目"}])
    df_tpl = pd.DataFrame(templates)
    df_tpl = df_tpl.sort_values(["风险关注", "科目名称"], ascending=[True, True])

    # 借贷平衡摘要
    df_summary = pd.DataFrame(
        [
            {"项目": "科目数", current_period: cur["rows"], prior_period: pri["rows"] if pri else 0},
            {"项目": "期末借方合计", current_period: cur["totals"]["end_debit"], prior_period: pri["totals"]["end_debit"] if pri else 0},
            {"项目": "期末贷方合计", current_period: cur["totals"]["end_credit"], prior_period: pri["totals"]["end_credit"] if pri else 0},
            {"项目": "期末借贷差额", current_period: cur["balance_check"]["end_diff"], prior_period: pri["balance_check"]["end_diff"] if pri else 0},
            {"项目": "本期借方发生合计", current_period: cur["totals"]["period_debit"], prior_period: pri["totals"]["period_debit"] if pri else 0},
            {"项目": "本期贷方发生合计", current_period: cur["totals"]["period_credit"], prior_period: pri["totals"]["period_credit"] if pri else 0},
        ]
    )

    xlsx = out / "审计底稿初稿_科目对比与程序清单.xlsx"
    write_workbook(
        xlsx,
        {
            "编制说明": df_summary,
            "科目两期对比": df_cmp,
            "重大波动识别": df_flag,
            "底稿模板清单": df_tpl,
            f"{current_period}标准余额表": pd.DataFrame(cur["records"]),
            **({f"{prior_period}标准余额表": pd.DataFrame(pri["records"])} if pri else {}),
        },
        titles={
            "编制说明": f"{company or '被审计单位'} 审计底稿初稿 — 编制说明与借贷平衡检查",
            "科目两期对比": "科目余额两期对比（变动额 + 变动率）",
            "重大波动识别": f"重大波动科目（阈值：变动率≥{threshold_pct}% 或 变动额≥{fmt_num(threshold_amount)}）",
            "底稿模板清单": "建议底稿编号与审计程序清单",
        },
    )

    md_lines = [
        f"# {company or '被审计单位'} 审计底稿初稿说明",
        "",
        f"- 本期：{current_period}（{cur['source']}）",
        f"- 上期：{prior_period}（{pri['source'] if pri else '未提供'}）",
        f"- 重大波动阈值：变动率 ≥ {threshold_pct}% 或 变动额 ≥ {fmt_num(threshold_amount)}",
        "",
        "## 一、借贷平衡检查",
        "",
        df_summary.to_markdown(index=False),
        "",
        "## 二、重大波动科目及建议程序",
        "",
        df_flag.to_markdown(index=False),
        "",
        "## 三、底稿模板清单（Top 30）",
        "",
        df_tpl.head(30).to_markdown(index=False),
        "",
        "> 本底稿由审计小兵 MCP 自动生成，仅供注册会计师复核参考，不构成专业意见。",
    ]
    md = write_markdown(out / "审计底稿初稿说明.md", "\n".join(md_lines))
    json_path = write_json(
        out / "审计底稿初稿_数据.json",
        {
            "company": company,
            "current": {k: cur[k] for k in ("source", "rows", "warnings", "totals", "balance_check")},
            "prior": {k: pri[k] for k in ("source", "rows", "warnings", "totals", "balance_check")} if pri else None,
            "flags": flags,
            "comparison": comparison,
            "templates": templates,
        },
    )

    return result_json(
        "success",
        message=f"已生成 {len(comparison)} 个科目对比、{len(flags)} 项重大波动提示",
        excel=str(xlsx.resolve()),
        markdown=md,
        json=json_path,
        warnings=cur["warnings"] + (pri["warnings"] if pri else []),
        flag_count=len(flags),
    )
