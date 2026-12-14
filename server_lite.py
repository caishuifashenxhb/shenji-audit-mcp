"""审计小兵 MCP Server — 零依赖轻量 stdio 实现。

背景：官方 Python MCP SDK 导入需 3~4 秒，超过 WorkBuddy 的 initialize 超时窗口（约 3 秒）。
本文件直接实现 MCP 所需的 JSON-RPC 方法（initialize / tools/list / tools/call / ping），
启动时只 import 标准库；pandas/openpyxl 等重型依赖在工具真正被调用时才加载。

对标审小匠 5 大功能 + 3 个辅助工具，共 8 个工具。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

SERVER_NAME = "shenji-xiaobing"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2025-03-26"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")
# Windows 管道下 stdin 默认按 GBK 解码，客户端发来的 UTF-8 中文参数（检索词、中文路径）会乱码
if hasattr(sys.stdin, "reconfigure"):
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 工具 schema
# ---------------------------------------------------------------------------

def _s(t: str, desc: str = "") -> dict:
    return {"type": t, **({"description": desc} if desc else {})}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "additionalProperties": True, **({"required": required} if required else {})}


STR = _s("string")
NUM = _s("number")
INT = _s("integer")

TOOLS: dict[str, dict[str, Any]] = {
    "list_capabilities": {
        "description": "列出审计小兵 MCP 的全部能力、所需材料与输出。调用此工具可了解如何使用。",
        "inputSchema": _obj({}),
        "handler": "_capabilities",
    },
    "normalize_trial_balance_tool": {
        "description": "清洗科目余额表：把任意格式科目余额表（金蝶/用友/SAP/多期）标准化，含借贷平衡校验。\n\nArgs:\n    path: 科目余额表文件绝对路径（xlsx/xls/csv）\n    sheet: 可选 sheet 名\n    company: 被审计单位名称\n    period: 会计期间标识\n    output_dir: 输出目录",
        "inputSchema": _obj({"path": STR, "sheet": STR, "company": STR, "period": STR, "output_dir": STR}, ["path"]),
        "handler": "_normalize_tb",
    },
    "normalize_journal_tool": {
        "description": "清洗序时账：把凭证/序时账 Excel/CSV 标准化为日期、凭证号、摘要、科目、借贷方，并生成凭证汇总。\n\nArgs:\n    path: 序时账文件绝对路径\n    sheet: 可选 sheet 名\n    output_dir: 输出目录",
        "inputSchema": _obj({"path": STR, "sheet": STR, "output_dir": STR}, ["path"]),
        "handler": "_normalize_journal",
    },
    "generate_workpapers_tool": {
        "description": "用两年账套编制审计底稿初稿：科目两期对比（变动额+变动率）、重大波动识别、建议底稿编号与程序清单。\n\nArgs:\n    current_path: 本期科目余额表绝对路径\n    prior_path: 上期科目余额表绝对路径（可选）\n    output_dir: 输出目录\n    company: 被审计单位名称\n    current_period/prior_period: 期间标识\n    threshold_pct: 变动率阈值%，默认30\n    threshold_amount: 变动额阈值元，默认100000",
        "inputSchema": _obj({
            "current_path": STR, "prior_path": STR, "output_dir": STR, "company": STR,
            "current_period": STR, "prior_period": STR, "threshold_pct": NUM, "threshold_amount": NUM,
        }, ["current_path"]),
        "handler": "_workpapers",
    },
    "review_audit_report_tool": {
        "description": "复核审计报告：报表内/附注内/附注-报表/本期-上期四类金额勾稽。\n\nArgs:\n    data: JSON 字符串或 JSON 文件路径，结构 {\"current\":{\"balance_sheet\":{...},\"income_statement\":{...},\"notes\":{...}},\"prior\":{...}}\n    output_dir: 输出目录\n    tolerance: 金额容差元，默认0.5",
        "inputSchema": _obj({"data": STR, "output_dir": STR, "tolerance": NUM}, ["data"]),
        "handler": "_review_report",
    },
    "generate_cashflow_tool": {
        "description": "用余额表和序时账编间接法现金流量表，核对补充资料勾稽。\n\nArgs:\n    balance_path: 科目余额表绝对路径\n    journal_path: 序时账绝对路径（可选）\n    output_dir: 输出目录\n    net_profit: 净利润（可选）\n    company/period: 被审计单位与期间标识",
        "inputSchema": _obj({
            "balance_path": STR, "journal_path": STR, "output_dir": STR,
            "net_profit": NUM, "company": STR, "period": STR,
        }, ["balance_path"]),
        "handler": "_cashflow",
    },
    "generate_sampling_and_confirmation_tool": {
        "description": "按高风险抽凭并出往来函证：重要性水平计算 + 分层抽凭X表 + 函证H表 + 询证函模板。\n\nArgs:\n    journal_path: 序时账绝对路径（必需）\n    balance_path: 科目余额表绝对路径（可选）\n    output_dir: 输出目录\n    risk: low/medium/high，默认high\n    materiality_base: 重要性基准金额（可选）\n    company/audit_year: 被审计单位与审计年度",
        "inputSchema": _obj({
            "journal_path": STR, "balance_path": STR, "output_dir": STR, "risk": STR,
            "materiality_base": NUM, "company": STR, "audit_year": INT,
        }, ["journal_path"]),
        "handler": "_sampling",
    },
    "search_standards_tool": {
        "description": "检索会计准则原文（内置CAS14收入总额法/净额法、CAS31现金流量表），返回条款、原文、来源与核对日期。\n\nArgs:\n    query: 关键词，如「总额法 净额法」\n    limit: 返回条数，默认5",
        "inputSchema": _obj({"query": STR, "limit": INT}, ["query"]),
        "handler": "_standards",
    },
}


# ---------------------------------------------------------------------------
# 工具实现（重型依赖在此懒加载）
# ---------------------------------------------------------------------------

def _capabilities(**kw: Any) -> dict:
    return {
        "status": "success",
        "server": SERVER_NAME,
        "version": SERVER_VERSION,
        "capabilities": [
            {"tool": "generate_workpapers_tool", "name": "编制审计底稿初稿", "inputs": "两期科目余额表 xlsx/csv", "outputs": "底稿Excel+Markdown"},
            {"tool": "review_audit_report_tool", "name": "复核审计报告", "inputs": "结构化JSON(报表+附注)", "outputs": "复核簿Excel+报告"},
            {"tool": "generate_cashflow_tool", "name": "间接法现金流量表", "inputs": "余额表+序时账", "outputs": "现金流量表Excel+勾稽"},
            {"tool": "generate_sampling_and_confirmation_tool", "name": "高风险抽凭+函证", "inputs": "序时账+余额表", "outputs": "X表+H表+询证函"},
            {"tool": "search_standards_tool", "name": "准则原文检索", "inputs": "关键词", "outputs": "条款原文+来源+核对日期"},
            {"tool": "normalize_trial_balance_tool", "name": "清洗科目余额表", "inputs": "余额表路径", "outputs": "标准结构JSON+平衡校验"},
            {"tool": "normalize_journal_tool", "name": "清洗序时账", "inputs": "序时账路径", "outputs": "标准分录+凭证汇总"},
            {"tool": "list_capabilities", "name": "能力清单", "inputs": "无", "outputs": "能力说明"},
        ],
        "disclaimer": "结果仅供注册会计师复核参考，不构成专业意见；法规条款请使用时再次核对现行有效版本。",
    }


def _normalize_tb(path: str, sheet: str | None = None, company: str = "", period: str = "", output_dir: str = "output", **kw: Any) -> dict:
    from core.tb_loader import normalize_trial_balance
    from core.utils import write_json
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    r = normalize_trial_balance(path, sheet=sheet, company=company, period=period)
    jp = write_json(out / "标准科目余额表.json", {k: v for k, v in r.items() if k != "records"})
    rp = write_json(out / "标准科目余额表_全量.json", r)
    return {"status": "success", "message": f"已标准化 {r['rows']} 个科目", "summary": {k: r[k] for k in ("source", "rows", "column_mapping", "warnings", "totals", "balance_check")}, "sample": r["records"][:20], "json": jp, "json_full": rp}


def _normalize_journal(path: str, sheet: str | None = None, output_dir: str = "output", **kw: Any) -> dict:
    from core.journal_loader import normalize_journal
    from core.utils import write_json
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    r = normalize_journal(path, sheet=sheet)
    jp = write_json(out / "标准序时账_凭证汇总.json", {k: v for k, v in r.items() if k != "records"})
    return {"status": "success", "message": f"已标准化 {r['rows']} 条分录、{r['voucher_count']} 张凭证", "summary": {k: r[k] for k in ("source", "rows", "voucher_count", "warnings", "totals")}, "sample_vouchers": r["vouchers"][:20], "json": jp}


def _workpapers(current_path: str, prior_path: str | None = None, output_dir: str = "output", company: str = "", current_period: str = "本期", prior_period: str = "上期", threshold_pct: float = 30.0, threshold_amount: float = 100000.0, **kw: Any) -> dict:
    from core.workpaper import generate_workpapers
    return generate_workpapers(current_path, prior_path, output_dir, company, current_period, prior_period, threshold_pct, threshold_amount)


def _review_report(data: str, output_dir: str = "output", tolerance: float = 0.5, **kw: Any) -> dict:
    from core.report_review import review_audit_report
    return review_audit_report(data, output_dir, tolerance)


def _cashflow(balance_path: str, journal_path: str | None = None, output_dir: str = "output", net_profit: float | None = None, company: str = "", period: str = "本期", **kw: Any) -> dict:
    from core.cashflow import generate_cashflow
    return generate_cashflow(balance_path, journal_path, output_dir, net_profit, company, period)


def _sampling(journal_path: str, balance_path: str | None = None, output_dir: str = "output", risk: str = "high", materiality_base: float | None = None, company: str = "", audit_year: int | None = None, **kw: Any) -> dict:
    from core.sampling import generate_sampling_and_confirmation
    return generate_sampling_and_confirmation(balance_path, journal_path, output_dir, risk, materiality_base, company, audit_year)


def _standards(query: str, limit: int = 5, **kw: Any) -> dict:
    from core.standards import search_standards
    return search_standards(query, limit)


HANDLERS = {
    "_capabilities": _capabilities,
    "_normalize_tb": _normalize_tb,
    "_normalize_journal": _normalize_journal,
    "_workpapers": _workpapers,
    "_review_report": _review_report,
    "_cashflow": _cashflow,
    "_sampling": _sampling,
    "_standards": _standards,
}


# ---------------------------------------------------------------------------
# JSON-RPC 分发
# ---------------------------------------------------------------------------

def dispatch(msg: dict) -> dict | None:
    method = msg.get("method")
    rid = msg.get("id")

    if method == "initialize":
        params = msg.get("params") or {}
        client_version = params.get("protocolVersion", PROTOCOL_VERSION)
        # 协商：优先用客户端声明的版本，若不支持则回落到服务端版本
        version = client_version if client_version.startswith(("2024-", "2025-", "2026-")) else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0", "id": rid,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}

    if method == "tools/list":
        tools = [
            {"name": name, "description": t["description"], "inputSchema": t["inputSchema"]}
            for name, t in TOOLS.items()
        ]
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}}

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name", "")
        args = params.get("arguments") or {}
        t = TOOLS.get(name)
        if not t:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        try:
            result = HANDLERS[t["handler"]](**args)
            return {
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}],
                    "structuredContent": result,
                    "isError": False,
                },
            }
        except Exception as e:
            err = {"status": "error", "error": f"{type(e).__name__}: {e}"}
            return {
                "jsonrpc": "2.0", "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(err, ensure_ascii=False)}],
                    "structuredContent": err,
                    "isError": True,
                },
            }

    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        # 清理代理对字符（Windows 文件系统路径偶尔产生孤立 surrogate）
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in line):
            line = line.encode("utf-8", errors="replace").decode("utf-8", errors="replace")
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" not in msg:
            # notification, no response
            continue
        try:
            resp = dispatch(msg)
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
        if resp is not None:
            text = json.dumps(resp, ensure_ascii=False, default=str)
            # Windows 下路径可能含代理对字符，UTF-8 严格编码会抛 UnicodeEncodeError
            try:
                sys.stdout.write(text + "\n")
            except UnicodeEncodeError:
                sys.stdout.write(text.encode("utf-8", errors="replace").decode("utf-8", errors="replace") + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
