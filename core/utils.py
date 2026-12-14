"""通用工具：数值解析、列名模糊匹配、Excel/Markdown 输出。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


# ---------------------------------------------------------------------------
# 数值 / 文本解析
# ---------------------------------------------------------------------------

_NUM_CLEAN_RE = re.compile(r"[,，\s¥￥元]")


def to_num(value: Any) -> float:
    """把各种财务口径的单元格值转成 float，失败返回 0.0。"""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s or s in {"-", "—", "--", "N/A", "nan"}:
        return 0.0
    neg = s.startswith("(") and s.endswith(")")
    s = _NUM_CLEAN_RE.sub("", s).strip("()（）")
    if s.endswith("%"):
        try:
            v = float(s[:-1]) / 100
            return -v if neg else v
        except ValueError:
            return 0.0
    try:
        v = float(s)
    except ValueError:
        return 0.0
    return -v if neg else v


def fmt_num(value: float, digits: int = 2) -> str:
    return f"{value:,.{digits}f}"


def pct(change: float, base: float) -> str:
    if base == 0:
        return "—" if change == 0 else "新增"
    return f"{change / abs(base) * 100:.2f}%"


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", str(name))[:80]


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def write_json(path: str | Path, obj: Any) -> str:
    p = Path(path)
    ensure_dir(p.parent)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return str(p.resolve())


def write_markdown(path: str | Path, text: str) -> str:
    p = Path(path)
    ensure_dir(p.parent)
    p.write_text(text, encoding="utf-8")
    return str(p.resolve())


# ---------------------------------------------------------------------------
# 列名模糊匹配
# ---------------------------------------------------------------------------

def match_column(columns: Iterable[str], keywords: Iterable[str], exclude: Iterable[str] = ()) -> str | None:
    """按关键词在列名中做包含匹配，返回第一个命中的原始列名。"""
    cols = [str(c).strip() for c in columns]
    excludes = list(exclude)
    for kw in keywords:
        for c in cols:
            if any(e in c for e in excludes):
                continue
            if kw in c:
                return c
    # 放宽：去掉空格和括号后再匹配
    norm = [(c, re.sub(r"[\s（）()：:]", "", c)) for c in cols]
    for kw in keywords:
        for c, n in norm:
            if any(e in c for e in excludes):
                continue
            if kw in n:
                return c
    return None


def detect_header(df: pd.DataFrame, must_have: Iterable[str]) -> int:
    """在前 20 行中探测表头行索引。"""
    keys = list(must_have)
    for i in range(min(20, len(df))):
        row = [str(v) for v in df.iloc[i].tolist()]
        joined = "|".join(row)
        if sum(1 for k in keys if k in joined) >= 2:
            return i
    return 0


def read_table(path: str | Path, sheet: int | str | None = None) -> pd.DataFrame:
    """读取 Excel/CSV，自动尝试多 sheet。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在：{p}")
    if p.suffix.lower() in {".csv", ".txt"}:
        for enc in ("utf-8-sig", "gbk", "utf-8"):
            try:
                return pd.read_csv(p, encoding=enc, dtype=str)
            except UnicodeDecodeError:
                continue
        raise UnicodeDecodeError("无法识别 CSV 编码", p.read_bytes()[:100], 0, 100)
    xls = pd.ExcelFile(p)
    if sheet is not None:
        return pd.read_excel(xls, sheet_name=sheet, dtype=str)
    # 默认选第一个非空且行数最多的 sheet
    best, best_rows = None, -1
    for s in xls.sheet_names:
        try:
            d = pd.read_excel(xls, sheet_name=s, dtype=str, nrows=5000)
        except Exception:
            continue
        if len(d) > best_rows:
            best, best_rows = s, len(d)
    return pd.read_excel(xls, sheet_name=best or 0, dtype=str)


# ---------------------------------------------------------------------------
# Excel 输出美化
# ---------------------------------------------------------------------------

_HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
_TITLE_FONT = Font(bold=True, size=13, color="1F4E79")
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def write_workbook(path: str | Path, sheets: dict[str, pd.DataFrame], titles: dict[str, str] | None = None) -> str:
    """把多张 DataFrame 写成一个带样式的 Excel 工作簿。"""
    p = Path(path)
    ensure_dir(p.parent)
    titles = titles or {}
    with pd.ExcelWriter(p, engine="openpyxl") as writer:
        for name, df in sheets.items():
            safe = safe_name(name)[:31] or "Sheet"
            df.to_excel(writer, sheet_name=safe, index=False, startrow=1 if titles.get(name) else 0)
            ws = writer.sheets[safe]
            if titles.get(name):
                ws.cell(row=1, column=1, value=titles[name]).font = _TITLE_FONT
                start = 2
            else:
                start = 1
            for col_idx, col in enumerate(df.columns, 1):
                cell = ws.cell(row=start, column=col_idx)
                cell.fill = _HEADER_FILL
                cell.font = _HEADER_FONT
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = _BORDER
                width = max(10, min(30, max(len(str(col)) * 2, 10)))
                ws.column_dimensions[get_column_letter(col_idx)].width = width
            for row in ws.iter_rows(min_row=start + 1, max_row=start + len(df), max_col=len(df.columns)):
                for cell in row:
                    cell.border = _BORDER
                    if isinstance(cell.value, (int, float)):
                        cell.number_format = "#,##0.00"
                        cell.alignment = Alignment(horizontal="right")
                    else:
                        cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.freeze_panes = ws.cell(row=start + 1, column=1)
    return str(p.resolve())


def df_to_records(df: pd.DataFrame, limit: int | None = None) -> list[dict]:
    d = df if limit is None else df.head(limit)
    return json.loads(d.to_json(orient="records", force_asis=True, date_format="iso"))


def result_json(status: str, **kwargs: Any) -> dict:
    return {"status": status, **kwargs}
