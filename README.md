# 审计小兵 MCP Server

面向注册会计师的本地审计 MCP Server，覆盖「底稿编制、报告复核、现金流量表、抽凭函证、准则原文检索」5 大 AI 审计功能。全部计算在本地完成，账套数据不出本机。

- 版本：v1.0.0
- 协议：MCP（stdio，JSON-RPC 2.0），兼容 MCP 1.x / 2.x 客户端
- 入口：`server_lite.py`（零依赖轻量实现，实测 0.5 秒完成 initialize 握手）
- 仓库：<https://github.com/caishuifashenxhb/shenji-audit-mcp>

> 为什么有 `server_lite.py` 和 `server.py` 两个入口？
> 官方 Python MCP SDK 光导入就要 3~4 秒，超过 WorkBuddy 的 initialize 超时窗口（约 3 秒），会被判超时。
> `server_lite.py` 直接实现 MCP 所需的 JSON-RPC 方法（initialize / tools/list / tools/call / ping），启动只 import 标准库；
> 旧的 `server.py`（官方 SDK 2.x）仅保留作参考，已弃用。

## 已实现能力

| 截图提示词 | 对应工具 | 输入 | 输出 |
| --- | --- | --- | --- |
| 用 2024、2025 两年账套帮我编制审计底稿初稿 | `generate_workpapers_tool` | 两期科目余额表（xlsx/xls/csv） | 底稿 Excel（两期对比、重大波动、底稿模板清单）+ Markdown |
| 复核这份审计报告：报表与附注金额勾稽、本期与上期是否一致 | `review_audit_report_tool` | 结构化 JSON（报表+附注，本期+上期） | 复核簿 Excel + 复核报告 Markdown |
| 用余额表和序时账编间接法现金流量表，核对补充资料勾稽 | `generate_cashflow_tool` | 余额表 + 序时账（可选） | 现金流量表 Excel + 补充资料勾稽 |
| 按高风险对这套账抽凭，出抽凭底稿和往来函证 | `generate_sampling_and_confirmation_tool` | 序时账 + 余额表，风险档 | 重要性水平计算 + X 表 + H 表 + 询证函模板 |
| 收入准则下总额法和净额法怎么判断？附准则原文出处 | `search_standards_tool` | 关键词 | CAS 14/CAS 31 条款原文、来源、核对日期 |

辅助工具：`normalize_trial_balance_tool`（余额表清洗）、`normalize_journal_tool`（序时账清洗）、`list_capabilities`（能力清单）。

## 一键安装

需要 Python 3.10+（已在 3.13 实测）。

```bash
python install.py
```

脚本会依次完成：

1. 在 `~/.workbuddy/envs/shenji-audit-mcp` 创建独立虚拟环境（已存在则跳过）；
2. 安装 `pandas / openpyxl / tabulate`；
3. 把 `shenji-xiaobing` 合并写入 `~/.workbuddy/mcp.json`（保留其他 Server，原文件自动备份为 `mcp.json.bak`）；
4. 起一次 stdio 握手自检，打印注册工具数与耗时。

常用参数：

```bash
python install.py --skip-deps                  # 复用已有依赖，只写配置并自检
python install.py --dry-run                    # 只演示，不落盘
python install.py --config D:/tmp/mcp.json --venv-dir D:/tmp/venv
python install.py --no-config                  # 只建环境不写配置
```

## 接入 WorkBuddy / Claude Desktop

`install.py` 已自动写好配置。手工接入时把下面内容合并进客户端的 `mcp.json`：

```json
{
  "mcpServers": {
    "shenji-xiaobing": {
      "command": "~/.workbuddy/envs/shenji-audit-mcp/Scripts/python.exe",
      "args": ["<项目绝对路径>/server_lite.py"],
      "env": {"PYTHONIOENCODING": "utf-8"}
    }
  }
}
```

（macOS/Linux 把 `Scripts/python.exe` 换成 `bin/python`。）

写入配置后需重启客户端，并在**连接器管理页 → 右上角自定义连接器**对 `shenji-xiaobing` 点「信任」或「重连」才会启用。

## 使用示例

在对话中直接说：

- 「用 `tests/sample_data/tb_2025.xlsx` 和 `tb_2024.xlsx` 编制审计底稿初稿」
- 「用余额表和序时账编间接法现金流量表，核对补充资料勾稽」
- 「按高风险抽凭，出抽凭底稿和往来函证」
- 「收入准则下总额法和净额法怎么判断？附准则原文出处」

工具输出目录默认是运行目录下的 `output/`，返回 Excel 绝对路径。

## 复核数据格式（报告复核工具）

```json
{
  "current": {
    "balance_sheet": {"货币资金": 3570000, "资产总计": 10370000, "负债合计": 1700000, "所有者权益合计": 8670000},
    "income_statement": {"营业收入": 8500000, "净利润": 1200000},
    "notes": {"货币资金": {"库存现金": 70000, "银行存款": 3500000, "合计": 3570000}}
  },
  "prior": {"balance_sheet": {"货币资金": 2050000, "资产总计": 7550000}}
}
```

## 测试

```bash
python tests/test_smoke.py                  # 端到端冒烟测试（自动生成样例账套）
python install.py --dry-run                 # 安装器自检（不改本机配置）
```

协议兼容性测试需要客户端装有 `mcp` 包，并可用 `SHENJI_PY` 指定被测解释器：

```bash
SHENJI_PY=/path/to/python python tests/test_lite_compat.py
```

## 目录结构

```
shenji-audit-mcp/
├── server_lite.py        # 入口：零依赖 stdio JSON-RPC 实现（8 个工具）
├── server.py             # 旧版官方 SDK 实现（仅参考）
├── install.py            # 一键安装器
├── core/
│   ├── utils.py          # 读表、表头识别、列名匹配、数值解析、写 JSON
│   ├── tb_loader.py      # 科目余额表标准化 + 借贷平衡校验
│   ├── journal_loader.py # 序时账标准化 + 凭证汇总
│   ├── workpaper.py      # 底稿编制（两期对比、重大波动、程序清单）
│   ├── report_review.py  # 报告复核（四类勾稽）
│   ├── cashflow.py       # 间接法现金流量表 + 补充资料勾稽
│   ├── sampling.py       # 重要性水平、分层抽凭、函证清单
│   └── standards.py      # 准则检索
├── data/standards.json   # 已核对的准则原文摘录（附来源与核对日期）
├── config/mcp.json.example
├── tests/                # 冒烟测试、协议兼容性测试、工具调用测试
└── requirements.txt
```

## 设计参考（GitHub 调研）

- `modelcontextprotocol/python-sdk` — MCP 工具注册与 stdio 运行方式
- `openaccountants/openaccountants` — 每条结论绑定法条、来源、核对日期；`ToolInputError` 错误传播
- `Alpha-Park/genpark-complex-financial-formula-audit-validator-skill` — 报表算术一致性校验、容差机制、零依赖 stdio server
- `vinaysaraf/tallymcp-pro` — 只读账套连接、audit-lite 评分、Excel 导出
- `Chezhira/finops-mcp-server` — ingest→建议→审批→执行的多工具编排思路

## 边界与免责声明

- 本工具生成结果仅供注册会计师复核参考，**不构成专业意见、不出具审计意见**。
- 现金流量表投资/筹资活动为按科目变动的**简化推断**，必须人工按序时账逐笔核对后使用。
- 报告复核目前接受结构化 JSON，不直接读取扫描版 PDF；PDF/Word 需先提取为结构数据。
- 准则库为本地已核对摘录（核对日期 2026-12-14），使用前请再次核对现行有效版本。

## License

[MIT](LICENSE)
