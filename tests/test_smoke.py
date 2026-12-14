"""端到端冒烟测试：生成样例账套并调用全部工具。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.cashflow import generate_cashflow
from core.journal_loader import normalize_journal
from core.report_review import review_audit_report
from core.sampling import generate_sampling_and_confirmation
from core.standards import search_standards
from core.tb_loader import normalize_trial_balance
from core.workpaper import generate_workpapers


def make_sample_tb(path: Path, year: int) -> None:
    rows = [
        ["1001", "库存现金", "借", 50000, 0, 120000, 100000, 70000, 0],
        ["1002", "银行存款", "借", 2000000, 0, 8000000, 6500000, 3500000, 0],
        ["1122", "应收账款", "借", 1500000, 0, 6000000, 5200000, 2300000, 0],
        ["1405", "库存商品", "借", 900000, 0, 4500000, 4300000, 1100000, 0],
        ["1601", "固定资产", "借", 3000000, 0, 500000, 0, 3500000, 0],
        ["1602", "累计折旧", "贷", 0, 600000, 0, 300000, 0, 900000],
        ["2202", "应付账款", "贷", 0, 1200000, 4800000, 5000000, 0, 1400000],
        ["2221", "应交税费", "贷", 0, 200000, 800000, 900000, 0, 300000],
        ["4001", "实收资本", "贷", 0, 5000000, 0, 0, 0, 5000000],
        ["5001", "主营业务收入", "贷", 0, 0, 0, 8500000 if year == 2025 else 7000000, 0, 0],
        ["5401", "主营业务成本", "借", 0, 0, 6200000 if year == 2025 else 5100000, 0, 0, 0],
        ["6601", "销售费用", "借", 0, 0, 400000, 0, 0, 0],
        ["6602", "管理费用", "借", 0, 0, 500000, 0, 0, 0],
        ["6603", "财务费用", "借", 0, 0, 80000, 0, 0, 0],
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "科目编码", "科目名称", "余额方向", "期初余额借方", "期初余额贷方",
            "本期发生额借方", "本期发生额贷方", "期末余额借方", "期末余额贷方",
        ],
    )
    df.to_excel(path, index=False)


def make_sample_journal(path: Path) -> None:
    rows = []
    for i in range(1, 31):
        amt = 50000 + i * 13700
        rows.append([f"2025-01-{i:02d}", f"记-{i:03d}", f"销售货款{i}", "1122 应收账款", amt, 0])
        rows.append([f"2025-01-{i:02d}", f"记-{i:03d}", f"销售货款{i}", "5001 主营业务收入", 0, amt])
    for i in range(1, 11):
        amt = 80000 + i * 23000
        rows.append([f"2025-02-{i:02d}", f"付-{i:03d}", f"支付供应商货款{i}", "2202 应付账款", amt, 0])
        rows.append([f"2025-02-{i:02d}", f"付-{i:03d}", f"支付供应商货款{i}", "1002 银行存款", 0, amt])
    df = pd.DataFrame(rows, columns=["日期", "凭证字号", "摘要", "科目名称", "借方金额", "贷方金额"])
    df.to_excel(path, index=False)


def main() -> None:
    tmp = ROOT / "tests" / "sample_data"
    tmp.mkdir(parents=True, exist_ok=True)
    out = ROOT / "output"
    out.mkdir(parents=True, exist_ok=True)

    tb25 = tmp / "tb_2025.xlsx"
    tb24 = tmp / "tb_2024.xlsx"
    journal = tmp / "journal_2025.xlsx"
    make_sample_tb(tb25, 2025)
    make_sample_tb(tb24, 2024)
    make_sample_journal(journal)

    print("== 1. 清洗余额表 ==")
    r = normalize_trial_balance(str(tb25))
    print(r["rows"], r["balance_check"], r["warnings"])

    print("== 2. 清洗序时账 ==")
    j = normalize_journal(str(journal))
    print(j["rows"], j["voucher_count"], j["totals"])

    print("== 3. 底稿编制 ==")
    r3 = generate_workpapers(str(tb25), str(tb24), str(out), company="测试公司", current_period="2025年度", prior_period="2024年度")
    print(r3["message"], r3["excel"])

    print("== 4. 报告复核 ==")
    data = {
        "current": {
            "balance_sheet": {
                "货币资金": 3570000, "资产总计": 10370000,
                "负债合计": 1700000, "所有者权益合计": 8670000,
                "未分配利润": 3670000,
            },
            "income_statement": {"营业收入": 8500000, "净利润": 1200000},
            "notes": {
                "货币资金": {"库存现金": 70000, "银行存款": 3500000, "合计": 3570000},
                "应收账款": {"应收账款": 2300000, "合计": 2300000},
            },
        },
        "prior": {
            "balance_sheet": {
                "货币资金": 2050000, "资产总计": 7550000,
                "负债合计": 1400000, "所有者权益合计": 6150000,
                "未分配利润": 1150000,
            },
            "notes": {"货币资金": {"库存现金": 50000, "银行存款": 2000000, "合计": 2050000}},
        },
    }
    data_path = tmp / "report_data.json"
    data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r4 = review_audit_report(str(data_path), str(out))
    print(r4["message"], r4["excel"])

    print("== 5. 现金流量表 ==")
    r5 = generate_cashflow(str(tb25), str(journal), str(out), net_profit=1200000, company="测试公司", period="2025年度")
    print(r5["message"], r5["excel"])

    print("== 6. 抽凭函证 ==")
    r6 = generate_sampling_and_confirmation(str(tb25), str(journal), str(out), risk="high", company="测试公司", audit_year=2025)
    print(r6["message"], r6["excel"])

    print("== 7. 准则检索 ==")
    r7 = search_standards("总额法 净额法 主要责任人")
    print(r7["message"], r7["results"][0]["条款"] if r7["results"] else "")

    print("ALL SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
