"""用 MCP 1.x 客户端连接旧版 server.py（官方 SDK 2.x 实现），验证协议兼容性。

环境变量：
    SHENJI_PY  指定被测 Python 解释器（默认当前解释器，需已安装 mcp 1.x）
"""
import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
PY = os.environ.get("SHENJI_PY") or sys.executable
SERVER = str(ROOT / "server.py")


async def main() -> None:
    params = StdioServerParameters(command=PY, args=[SERVER])
    print("Connecting MCP client to legacy server.py ...", flush=True)
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                result = await asyncio.wait_for(session.initialize(), timeout=12)
                print("INIT OK, protocol:", result.protocolVersion, flush=True)
                tools = await session.list_tools()
                print("TOOLS:", len(tools.tools), flush=True)
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
