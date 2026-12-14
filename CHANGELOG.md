# 更新记录

## v1.0.0 — 2026-12-14

首个可发布版本。

### 新增
- 轻量 stdio 入口 `server_lite.py`：零第三方依赖启动，直接实现 MCP JSON-RPC（initialize / tools/list / tools/call / ping），initialize 握手实测 0.48s，解决官方 SDK 导入 3~4 秒导致 WorkBuddy 初始化超时的问题。
- 8 个工具：底稿编制、报告复核、间接法现金流量表、高风险抽凭与往来函证、准则原文检索、余额表清洗、序时账清洗、能力清单。
- `install.py` 一键安装器：建虚拟环境、装依赖、合并写入 `mcp.json`（自动备份）、stdio 握手自检。
- `data/standards.json`：CAS 14、CAS 31 已核对条文摘录，附来源链接与核对日期。

### 修复
- Windows 下路径含孤立代理对字符导致 stdout 编码崩溃（`UnicodeEncodeError: surrogates not allowed`）。
- Windows 管道下 stdin 默认按 GBK 解码，客户端发来的 UTF-8 中文参数（准则检索词、中文路径）乱码的问题。
- 表头识别在首行即表头时误读首条数据的问题。

### 已知边界
- 现金流量表投资/筹资活动为按科目变动的简化推断，需人工按序时账逐笔核对。
- 报告复核仅接受结构化 JSON，不直接解析 PDF/Word。
