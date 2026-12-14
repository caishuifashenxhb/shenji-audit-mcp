"""科目余额表清洗：兼容金蝶/用友/SAP 等常见导出格式。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from .utils import detect_header, match_column, read_table, to_num

CODE_KEYS = ["科目编码", "科目代码", "科目编号", "科目号", "account_code", "code"]
NAME_KEYS = ["科目名称", "科目全称", "account_name", "name"]
DIR_KEYS = ["余额方向", "方向", "借/贷", "direction"]
BEGIN_DEBIT_KEYS = ["年初余额借方", "期初余额借方", "期初借方", "年初借方", "上年结转借方", "begin_debit"]
BEGIN_CREDIT_KEYS = ["年初余额贷方", "期初余额贷方", "期初贷方", "年初贷方", "上年结转贷方", "begin_credit"]
PERIOD_DEBIT_KEYS = ["本期发生额借方", "本年累计借方", "本期借方", "本年借方", "发生额借方", "period_debit"]
PERIOD_CREDIT_KEYS = ["本期发生额贷方", "本年累计贷方", "本期贷方", "本年贷方", "发生额贷方", "period_credit"]
END_DEBIT_KEYS = ["期末余额借方", "期末借方", "年末借方", "end_debit", "closing_debit"]
END_CREDIT_KEYS = ["期末余额贷方", "期末贷方", "年末贷方", "end_credit", "closing_credit"]


def normalize_trial_balance(
    path: str | Path,
    sheet: int | str | None = None,
    company: str = "",
    period: str = "",
) -> dict[str, Any]:
    """读取科目余额表并输出标准结构。

    返回 dict：columns 映射、records 标准记录、warnings 清洗提示。
    """
    raw = read_table(path, sheet=sheet)
    raw = raw.dropna(how="all")
    # 默认 pandas 已把第一行读成列名；仅当数据行里出现更典型的表头时才替换
    header = [str(c).strip() for c in raw.columns]
    col_score = sum(1 for k in ("科目", "余额", "借方") if any(k in c for c in header))
    header_idx = None
    for i in range(min(5, len(raw))):
        row_vals = [str(v) for v in raw.iloc[i].tolist()]
        score = sum(1 for k in ("科目", "余额", "借方") if any(k in v for v in row_vals))
        if score > col_score:
            header_idx = i
            break
    if header_idx is not None:
        header = [str(c).strip() for c in raw.iloc[header_idx].tolist()]
        df = raw.iloc[header_idx + 1 :].copy()
    else:
        df = raw.copy()
    df.columns = header
    df = df.dropna(subset=[c for c in [match_column(header, CODE_KEYS), match_column(header, NAME_KEYS)] if c])

    mapping = {
        "code": match_column(header, CODE_KEYS),
        "name": match_column(header, NAME_KEYS),
        "direction": match_column(header, DIR_KEYS),
        "begin_debit": match_column(header, BEGIN_DEBIT_KEYS),
        "begin_credit": match_column(header, BEGIN_CREDIT_KEYS),
        "period_debit": match_column(header, PERIOD_DEBIT_KEYS),
        "period_credit": match_column(header, PERIOD_CREDIT_KEYS),
        "end_debit": match_column(header, END_DEBIT_KEYS),
        "end_credit": match_column(header, END_CREDIT_KEYS),
    }
    warnings: list[str] = []
    if not mapping["name"]:
        raise ValueError("未识别到科目名称列，请检查表头")
    if not (mapping["end_debit"] or mapping["end_credit"]):
        warnings.append("未识别到期末余额列，期末数将按 期初+本期借方-本期贷方 推算")

    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        name = str(row.get(mapping["name"], "") or "").strip()
        if not name or name.lower() in {"nan", "合计", "总计"}:
            continue
        code = str(row.get(mapping["code"], "") or "").strip() if mapping["code"] else ""
        if code.lower().endswith(".0"):
            code = code[:-2]
        bd = to_num(row.get(mapping["begin_debit"])) if mapping["begin_debit"] else 0.0
        bc = to_num(row.get(mapping["begin_credit"])) if mapping["begin_credit"] else 0.0
        pd_ = to_num(row.get(mapping["period_debit"])) if mapping["period_debit"] else 0.0
        pc = to_num(row.get(mapping["period_credit"])) if mapping["period_credit"] else 0.0
        ed = to_num(row.get(mapping["end_debit"])) if mapping["end_debit"] else 0.0
        ec = to_num(row.get(mapping["end_credit"])) if mapping["end_credit"] else 0.0
        if not (mapping["end_debit"] or mapping["end_credit"]):
            diff = bd - bc + pd_ - pc
            ed, ec = (diff, 0.0) if diff >= 0 else (0.0, -diff)
        direction = str(row.get(mapping["direction"], "") or "").strip() if mapping["direction"] else ""
        if not direction:
            direction = "借" if ed >= ec else "贷"
        records.append(
            {
                "code": code,
                "name": name,
                "direction": direction,
                "begin_debit": bd,
                "begin_credit": bc,
                "period_debit": pd_,
                "period_credit": pc,
                "end_debit": ed,
                "end_credit": ec,
                "end_net": (ed - ec) if direction == "借" else (ec - ed),
            }
        )

    std = pd.DataFrame(records)
    # 借贷平衡校验
    bal_begin = std["begin_debit"].sum() - std["begin_credit"].sum()
    bal_period = std["period_debit"].sum() - std["period_credit"].sum()
    bal_end = std["end_debit"].sum() - std["end_credit"].sum()
    if abs(bal_begin) > 0.5:
        warnings.append(f"期初借贷不平，差额 {bal_begin:,.2f}")
    if abs(bal_period) > 0.5:
        warnings.append(f"本期发生额借贷不平，差额 {bal_period:,.2f}")
    if abs(bal_end) > 0.5:
        warnings.append(f"期末借贷不平，差额 {bal_end:,.2f}")

    return {
        "source": str(Path(path).resolve()),
        "company": company,
        "period": period,
        "rows": len(records),
        "column_mapping": mapping,
        "warnings": warnings,
        "totals": {
            "begin_debit": float(std["begin_debit"].sum()),
            "begin_credit": float(std["begin_credit"].sum()),
            "period_debit": float(std["period_debit"].sum()),
            "period_credit": float(std["period_credit"].sum()),
            "end_debit": float(std["end_debit"].sum()),
            "end_credit": float(std["end_credit"].sum()),
        },
        "balance_check": {"begin_diff": float(bal_begin), "period_diff": float(bal_period), "end_diff": float(bal_end)},
        "records": records,
    }
