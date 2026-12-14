"""用 MCP 客户端实测轻量 server 的工具调用（准则检索 + 底稿生成）。

环境变量：
    SHENJI_PY  指定被测 Python 解释器（默认当前解释器，需已安装 mcp 客户端包）
"""
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
PY = os.environ.get("SHENJI_PY") or sys.executable
SERVER = str(ROOT / "server_lite.py")
SAMPLES = ROOT / "tests" / "sample_data"
TB25 = str(SAMPLES / "tb_2025.xlsx")
TB24 = str(SAMPLES / "tb_2024.xlsx")
OUT = str(ROOT / "output")


def ensure_samples() -> None:
    """样例账套缺失时自动生成（等价于先跑一遍 tests/test_smoke.py）。"""
    if Path(TB25).exists() and Path(TB24).exists():
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_smoke import make_sample_journal, make_sample_tb

    SAMPLES.mkdir(parents=True, exist_ok=True)
    make_sample_tb(Path(TB25), 2025)
    make_sample_tb(Path(TB24), 2024)
    make_sample_journal(SAMPLES / "journal_2025.xlsx")


async def main() -> None:
    ensure_samples()
    params = StdioServerParameters(command=PY, args=[SERVER])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await asyncio.wait_for(session.initialize(), timeout=5)
            print("INIT OK", flush=True)

            r = await session.call_tool("search_standards_tool", {"query": "总额法 净额法", "limit": 2})
            d = json.loads(r.content[0].text)
            print("standards:", d["status"], "| first:", d["results"][0]["条款"] if d["results"] else "none", flush=True)

            r2 = await session.call_tool("generate_workpapers_tool", {
                "current_path": TB25, "prior_path": TB24, "output_dir": OUT,
                "company": "测试公司", "current_period": "2025年度", "prior_period": "2024年度",
            })
            d2 = json.loads(r2.content[0].text)
            print("workpapers:", d2["status"], "|", d2.get("message"), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
