"""序时账清洗：日期/凭证号/摘要/科目/借贷方标准化。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .utils import match_column, read_table, to_num

DATE_KEYS = ["日期", "记账日期", "业务日期", "date", "制单日期"]
VOUCHER_KEYS = ["凭证字号", "凭证号", "凭证编号", "凭证字", "voucher", "记账凭证号"]
SUMMARY_KEYS = ["摘要", "说明", "remarks", "summary", "业务摘要"]
ACCOUNT_KEYS = ["科目名称", "科目", "会计科目", "account"]
CODE_KEYS = ["科目编码", "科目代码", "account_code"]
DEBIT_KEYS = ["借方金额", "借方", "借方发生额", "debit"]
CREDIT_KEYS = ["贷方金额", "贷方", "贷方发生额", "credit"]


def normalize_journal(path: str | Path, sheet: int | str | None = None) -> dict[str, Any]:
    raw = read_table(path, sheet=sheet).dropna(how="all")
    header = [str(c).strip() for c in raw.columns]
    col_score = sum(1 for k in ("日期", "凭证", "借方") if any(k in c for c in header))
    header_idx = None
    for i in range(min(5, len(raw))):
        row_vals = [str(v) for v in raw.iloc[i].tolist()]
        score = sum(1 for k in ("日期", "凭证", "借方") if any(k in v for v in row_vals))
        if score > col_score:
            header_idx = i
            break
    if header_idx is not None:
        header = [str(c).strip() for c in raw.iloc[header_idx].tolist()]
        df = raw.iloc[header_idx + 1 :].copy()
    else:
        df = raw.copy()
    df.columns = header

    mapping = {
        "date": match_column(header, DATE_KEYS),
        "voucher": match_column(header, VOUCHER_KEYS),
        "summary": match_column(header, SUMMARY_KEYS),
        "account": match_column(header, ACCOUNT_KEYS),
        "code": match_column(header, CODE_KEYS),
        "debit": match_column(header, DEBIT_KEYS),
        "credit": match_column(header, CREDIT_KEYS),
    }
    warnings: list[str] = []
    if not mapping["account"] and not mapping["code"]:
        raise ValueError("未识别到科目列")
    if not mapping["debit"] and not mapping["credit"]:
        raise ValueError("未识别到借方或贷方金额列")

    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        account = str(row.get(mapping["account"], "") or "").strip() if mapping["account"] else ""
        code = str(row.get(mapping["code"], "") or "").strip() if mapping["code"] else ""
        if not account and not code:
            continue
        if account.lower() in {"nan", "合计"}:
            continue
        debit = to_num(row.get(mapping["debit"])) if mapping["debit"] else 0.0
        credit = to_num(row.get(mapping["credit"])) if mapping["credit"] else 0.0
        if debit == 0 and credit == 0:
            continue
        date_val = row.get(mapping["date"], "") if mapping["date"] else ""
        voucher = str(row.get(mapping["voucher"], "") or "").strip() if mapping["voucher"] else ""
        summary = str(row.get(mapping["summary"], "") or "").strip() if mapping["summary"] else ""
        records.append(
            {
                "date": str(date_val)[:10] if date_val is not None else "",
                "voucher": voucher,
                "summary": summary,
                "account": account or code,
                "code": code,
                "debit": debit,
                "credit": credit,
            }
        )

    total_d = sum(r["debit"] for r in records)
    total_c = sum(r["credit"] for r in records)
    if abs(total_d - total_c) > 0.5:
        warnings.append(f"序时账借贷不平，差额 {total_d - total_c:,.2f}")

    # 按凭证汇总，便于抽凭
    vouchers: dict[str, dict[str, Any]] = {}
    for r in records:
        key = r["voucher"] or f"{r['date']}-{len(vouchers)}"
        v = vouchers.setdefault(key, {"voucher": key, "date": r["date"], "summary": "", "debit": 0.0, "credit": 0.0, "lines": 0})
        v["debit"] += r["debit"]
        v["credit"] += r["credit"]
        v["lines"] += 1
        if not v["summary"] and r["summary"]:
            v["summary"] = r["summary"]

    return {
        "source": str(Path(path).resolve()),
        "rows": len(records),
        "voucher_count": len(vouchers),
        "column_mapping": mapping,
        "warnings": warnings,
        "totals": {"debit": total_d, "credit": total_c, "diff": total_d - total_c},
        "records": records,
        "vouchers": sorted(vouchers.values(), key=lambda x: max(x["debit"], x["credit"]), reverse=True),
    }
