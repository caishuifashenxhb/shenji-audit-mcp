#!/usr/bin/env python3
"""审计小兵 MCP 一键安装器（Windows / macOS / Linux）。

做的事情：
1. 在 ~/.workbuddy/envs/shenji-audit-mcp 创建独立虚拟环境（已存在则跳过）；
2. 安装 pandas / openpyxl / tabulate（--skip-deps 可跳过）；
3. 把 shenji-xiaobing 合并写入 ~/.workbuddy/mcp.json（保留其他 Server，自动备份原文件）；
4. 起一次 stdio 握手自检，打印工具数量与握手耗时。

用法：
    python install.py                 # 完整安装
    python install.py --skip-deps     # 复用已有依赖，只写配置并自检
    python install.py --dry-run       # 只打印将要做的事，不落盘
    python install.py --config D:/tmp/mcp.json --venv-dir D:/tmp/venv

也可以直接复制 config/mcp.json.example 到客户端配置里手工接入。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVER_ID = "shenji-xiaobing"
SERVER_FILE = ROOT / "server_lite.py"
REQUIREMENTS = ROOT / "requirements.txt"


def default_venv_dir() -> Path:
    base = os.environ.get("WORKBUDDY_HOME") or str(Path.home() / ".workbuddy")
    return Path(base) / "envs" / "shenji-audit-mcp"


def default_config() -> Path:
    base = os.environ.get("WORKBUDDY_HOME") or str(Path.home() / ".workbuddy")
    return Path(base) / "mcp.json"


def venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("  $", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, **kw)


def ensure_venv(venv_dir: Path) -> Path:
    py = venv_python(venv_dir)
    if py.exists():
        print(f"[1/4] 虚拟环境已存在：{venv_dir}")
        return py
    print(f"[1/4] 创建虚拟环境：{venv_dir}")
    venv_dir.parent.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    return py


def install_deps(py: Path, skip: bool) -> None:
    if skip:
        print("[2/4] 跳过依赖安装（--skip-deps）")
        return
    print("[2/4] 安装依赖：pandas / openpyxl / tabulate")
    run([str(py), "-m", "pip", "install", "--upgrade", "pip", "-q"], check=False)
    run([str(py), "-m", "pip", "install", "-r", str(REQUIREMENTS), "-q"], check=True)


def merge_config(config_path: Path, py: Path, dry_run: bool) -> None:
    entry = {
        "command": py.as_posix(),
        "args": [SERVER_FILE.as_posix()],
        "env": {"PYTHONIOENCODING": "utf-8"},
    }
    data: dict = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as e:  # 原文件损坏时不覆盖
            raise SystemExit(f"[3/4] 读取 {config_path} 失败，请先手工检查：{e}")
    servers = data.setdefault("mcpServers", {})
    servers[SERVER_ID] = entry
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    print(f"[3/4] 写入 MCP 配置：{config_path}")
    print("      " + json.dumps(entry, ensure_ascii=False))
    if dry_run:
        print("      （dry-run：未真正写入）")
        return
    config_path.parent.mkdir(parents=True, exist_ok=True)
    if config_path.exists():
        backup = config_path.with_name(config_path.name + ".bak")
        shutil.copy2(config_path, backup)
        print(f"      已备份原配置 -> {backup}")
    config_path.write_text(text, encoding="utf-8")


def self_check(py: Path) -> bool:
    print("[4/4] stdio 握手自检")
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                    "clientInfo": {"name": "install-check", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    payload = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in msgs)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    t0 = time.time()
    try:
        p = subprocess.run(
            [str(py), str(SERVER_FILE)],
            input=payload.encode("utf-8"),
            capture_output=True,
            timeout=60,
            cwd=str(ROOT),
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("      自检超时（60 秒）")
        return False
    elapsed = time.time() - t0
    lines = [ln for ln in p.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    try:
        init = json.loads(lines[0])
        tools = json.loads(lines[1])["result"]["tools"]
        name = init["result"]["serverInfo"]["name"]
        print(f"      OK：{name} 握手成功，注册工具 {len(tools)} 个，整轮自检 {elapsed:.2f}s")
        if p.stderr.strip():
            print("      stderr:", p.stderr.decode("utf-8", errors="replace")[:300])
        return True
    except Exception as e:
        print(f"      自检失败：{e}")
        out = p.stdout.decode("utf-8", errors="replace")[:500]
        err = p.stderr.decode("utf-8", errors="replace")[:500]
        print("      stdout:", out)
        print("      stderr:", err)
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="审计小兵 MCP 安装器")
    ap.add_argument("--venv-dir", default=str(default_venv_dir()), help="虚拟环境目录")
    ap.add_argument("--config", default=str(default_config()), help="mcp.json 路径")
    ap.add_argument("--skip-deps", action="store_true", help="跳过 pip 安装")
    ap.add_argument("--no-config", action="store_true", help="不写 mcp.json")
    ap.add_argument("--dry-run", action="store_true", help="只演示不落盘")
    args = ap.parse_args()

    venv_dir = Path(args.venv_dir).expanduser()
    config_path = Path(args.config).expanduser()

    if not SERVER_FILE.exists():
        raise SystemExit(f"找不到入口文件：{SERVER_FILE}")

    print(f"审计小兵 MCP 安装器 | 项目目录：{ROOT}")
    if args.dry_run:
        print("（dry-run 模式，不创建虚拟环境、不改配置）")
        py = venv_python(venv_dir)
    else:
        py = ensure_venv(venv_dir)
        install_deps(py, args.skip_deps)

    if not args.no_config:
        merge_config(config_path, py, args.dry_run)
    else:
        print("[3/4] 跳过 MCP 配置写入（--no-config）")

    ok = self_check(py)
    print()
    if ok:
        print("安装完成。下一步：")
        print("  1. 重启 WorkBuddy / 客户端；")
        print("  2. 到连接器管理页找到 shenji-xiaobing，点「信任」或「重连」；")
        print("  3. 新对话里说「列出审计小兵的能力」，返回 8 个工具即接入成功。")
    else:
        print("自检未通过，请把上面的报错发给维护者。")
        sys.exit(1)


if __name__ == "__main__":
    main()
