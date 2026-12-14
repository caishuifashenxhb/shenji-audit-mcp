"""审计小兵 MCP Server — 本地 AI 审计自动化引擎。

功能对标审小匠（截图 5 大提示词）：
1. 底稿编制：两年账套 → 审计底稿初稿
2. 报告复核：报表与附注勾稽、本期与上期一致性
3. 现金流量表：余额表 + 序时账 → 间接法 + 补充资料勾稽
4. 抽凭函证：按高风险与重要性水平抽凭 + 往来函证清单
5. 准则检索：本地已核对原文库，绑定条款与来源

运行：python server.py  （stdio 传输）
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.mcpserver import MCPServer

from core.cashflow import generate_cashflow
from core.journal_loader import normalize_journal
from core.report_review import review_audit_report
from core.sampling import generate_sampling_and_confirmation
from core.standards import search_standards
from core.tb_loader import normalize_trial_balance
from core.utils import result_json, write_json
from core.workpaper import generate_workpapers

SERVER_NAME = "shenji-xiaobing"
SERVER_VERSION = "1.0.0"

mcp = MCPServer(SERVER_NAME, version=SERVER_VERSION)


@mcp.tool()
def list_capabilities() -> dict[str, Any]:
    """列出审计小兵 MCP 的全部能力、所需材料与输出。调用此工具可了解如何使用。"""
    return result_json(
        "success",
        server=SERVER_NAME,
        version=SERVER_VERSION,
        capabilities=[
            {
                "tool": "normalize_trial_balance",
                "name": "清洗科目余额表",
                "inputs": "Excel/CSV 路径；可选 sheet、公司名、期间",
                "outputs": "标准余额表 JSON（编码/名称/借贷方/方向），含借贷平衡校验",
            },
            {
                "tool": "normalize_journal",
                "name": "清洗序时账",
                "inputs": "Excel/CSV 路径；可选 sheet",
                "outputs": "标准序时账 + 凭证汇总 JSON，含借贷平衡校验",
            },
            {
                "tool": "generate_workpapers",
                "name": "编制审计底稿初稿",
                "inputs": "本期余额表路径、上期余额表路径（可选）、输出目录、变动阈值",
                "outputs": "Excel 底稿（两期对比/重大波动/底稿模板清单）+ Markdown 说明",
            },
            {
                "tool": "review_audit_report",
                "name": "复核审计报告",
                "inputs": "结构化 JSON（当前期与可比期的报表、附注数据），容差",
                "outputs": "复核簿 Excel + 复核报告 Markdown（报表内/附注/跨期勾稽）",
            },
            {
                "tool": "generate_cashflow",
                "name": "编制现金流量表（间接法）",
                "inputs": "余额表路径、序时账路径（可选）、净利润（可选）",
                "outputs": "现金流量表 Excel + 补充资料勾稽说明",
            },
            {
                "tool": "generate_sampling_and_confirmation",
                "name": "按高风险抽凭并出往来函证",
                "inputs": "序时账路径、余额表路径（可选）、风险档 low/medium/high",
                "outputs": "重要性水平计算 + 抽凭 X 表 + 函证 H 表 + 询证函模板",
            },
            {
                "tool": "search_standards",
                "name": "准则原文检索",
                "inputs": "关键词，如「总额法 净额法」",
                "outputs": "准则条款原文、来源链接、核对日期",
            },
        ],
        disclaimer="生成结果仅供注册会计师复核参考，不构成专业意见；法规条款请使用时再次联网核对现行有效版本。",
    )


@mcp.tool()
def normalize_trial_balance_tool(
    path: str,
    sheet: str | None = None,
    company: str = "",
    period: str = "",
    output_dir: str = "output",
) -> dict[str, Any]:
    """清洗科目余额表：把任意格式的科目余额表（金蝶/用友/SAP/多期）标准化，并做借贷平衡校验。

    Args:
        path: 科目余额表文件绝对路径（xlsx/xls/csv）
        sheet: 可选，指定 sheet 名；不传则自动选择行数最多的 sheet
        company: 被审计单位名称，用于输出标识
        period: 会计期间标识，如 2025年度
        output_dir: 标准结构 JSON 输出目录
    """
    result = normalize_trial_balance(path, sheet=sheet, company=company, period=period)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    jp = write_json(out / "标准科目余额表.json", {k: v for k, v in result.items() if k != "records"})
    rp = write_json(out / "标准科目余额表_全量.json", result)
    return result_json(
        "success",
        message=f"已标准化 {result['rows']} 个科目",
        summary={k: result[k] for k in ("source", "company", "period", "rows", "column_mapping", "warnings", "totals", "balance_check")},
        sample=result["records"][:20],
        json=jp,
        json_full=rp,
    )


@mcp.tool()
def normalize_journal_tool(path: str, sheet: str | None = None, output_dir: str = "output") -> dict[str, Any]:
    """清洗序时账：把凭证/序时账 Excel/CSV 标准化为日期、凭证号、摘要、科目、借贷方，并生成凭证汇总。

    Args:
        path: 序时账文件绝对路径
        sheet: 可选 sheet 名
        output_dir: 输出目录
    """
    result = normalize_journal(path, sheet=sheet)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    jp = write_json(out / "标准序时账_凭证汇总.json", {k: v for k, v in result.items() if k != "records"})
    return result_json(
        "success",
        message=f"已标准化 {result['rows']} 条分录、{result['voucher_count']} 张凭证",
        summary={k: result[k] for k in ("source", "rows", "voucher_count", "column_mapping", "warnings", "totals")},
        sample_vouchers=result["vouchers"][:20],
        json=jp,
    )


@mcp.tool()
def generate_workpapers_tool(
    current_path: str,
    prior_path: str | None = None,
    output_dir: str = "output",
    company: str = "",
    current_period: str = "本期",
    prior_period: str = "上期",
    threshold_pct: float = 30.0,
    threshold_amount: float = 100000.0,
) -> dict[str, Any]:
    """用 2024、2025 两年账套帮我编制审计底稿初稿。

    基于两期科目余额表生成科目对比（变动额+变动率）、重大波动识别、建议底稿编号与审计程序清单。

    Args:
        current_path: 本期科目余额表绝对路径
        prior_path: 上期科目余额表绝对路径，可不填
        output_dir: 输出目录
        company: 被审计单位名称
        current_period: 本期标识，如 2025年度
        prior_period: 上期标识，如 2024年度
        threshold_pct: 重大波动变动率阈值（%），默认 30
        threshold_amount: 重大波动变动额阈值（元），默认 100000
    """
    return generate_workpapers(
        current_path, prior_path, output_dir, company, current_period, prior_period, threshold_pct, threshold_amount
    )


@mcp.tool()
def review_audit_report_tool(
    data: str,
    output_dir: str = "output",
    tolerance: float = 0.5,
) -> dict[str, Any]:
    """复核这份审计报告：报表与附注金额勾稽、本期与上期是否一致。

    输入为结构化 JSON 字符串或 JSON 文件路径，结构：
    {"current": {"balance_sheet": {...}, "income_statement": {...}, "notes": {...}},
     "prior": {"balance_sheet": {...}, "income_statement": {...}, "notes": {...}}}
    其中 notes 的每个科目可含明细项与「合计」字段。

    Args:
        data: JSON 字符串或 JSON 文件路径
        output_dir: 输出目录
        tolerance: 金额容差（元），默认 0.5
    """
    return review_audit_report(data, output_dir, tolerance)


@mcp.tool()
def generate_cashflow_tool(
    balance_path: str,
    journal_path: str | None = None,
    output_dir: str = "output",
    net_profit: float | None = None,
    company: str = "",
    period: str = "本期",
) -> dict[str, Any]:
    """用余额表和序时账编间接法现金流量表，核对补充资料勾稽。

    Args:
        balance_path: 科目余额表绝对路径
        journal_path: 序时账绝对路径，可选（用于更精确分类时参考）
        output_dir: 输出目录
        net_profit: 净利润，不填则从本年利润/未分配利润科目变动推断
        company: 被审计单位名称
        period: 期间标识
    """
    return generate_cashflow(balance_path, journal_path, output_dir, net_profit, company, period)


@mcp.tool()
def generate_sampling_and_confirmation_tool(
    journal_path: str,
    balance_path: str | None = None,
    output_dir: str = "output",
    risk: str = "high",
    materiality_base: float | None = None,
    company: str = "",
    audit_year: int | None = None,
) -> dict[str, Any]:
    """按高风险对这套账抽凭，出抽凭底稿和往来函证。

    Args:
        journal_path: 序时账绝对路径（必需）
        balance_path: 科目余额表绝对路径，用于计算重要性与往来函证清单
        output_dir: 输出目录
        risk: 重大错报风险档 low/medium/high，默认 high（风险越高抽得越多）
        materiality_base: 重要性基准金额（如营业收入），不填则从余额表/序时账推断
        company: 被审计单位名称
        audit_year: 审计年度，四位年份
    """
    return generate_sampling_and_confirmation(
        balance_path, journal_path, output_dir, risk, materiality_base, company, audit_year
    )


@mcp.tool()
def search_standards_tool(query: str, limit: int = 5) -> dict[str, Any]:
    """收入准则下总额法和净额法怎么判断？附准则原文出处。

    检索本地已核对的会计准则原文库，返回条款、原文、来源链接与核对日期。
    内置：CAS 14 收入（总额法/净额法、质量保证）、CAS 31 现金流量表（分类/直接法/补充资料/现金定义）。

    Args:
        query: 检索关键词，如「总额法 净额法」「现金流量表 补充资料」
        limit: 返回条数，默认 5
    """
    return search_standards(query, limit)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
