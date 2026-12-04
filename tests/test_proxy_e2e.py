"""端到端测试：tap 透明代理一个真实 MCP server，客户端经 tap 完成协议握手与工具调用。

被代理目标 = 本仓库自带的 fixtures/echo_server.py（最小 MCP server，零依赖）。
"""
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / 'src'
FIXTURE = REPO / 'tests' / 'fixtures' / 'echo_server.py'

sys.path.insert(0, str(SRC))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_tap.recorder import load_recording, summary_of


def tap_params(record_path=None) -> StdioServerParameters:
    """经 mcp-tap 启动 echo server 的参数（Python 解释器 + 两条命令）"""
    env = {**os.environ, 'PYTHONPATH': str(SRC),
           'PYTHONIOENCODING': 'utf-8'}
    cmd = [sys.executable, '-m', 'mcp_tap.cli']
    if record_path:
        cmd += ['--record', str(record_path)]
    cmd += ['--', sys.executable, str(FIXTURE)]
    return StdioServerParameters(command=cmd[0], args=cmd[1:], env=env)


@pytest.mark.asyncio
async def test_transparent_proxy_full_session(tmp_path):
    """经 tap 的完整会话：initialize → tools/list → tools/call 全部正常"""
    record = tmp_path / 'session.jsonl'
    async with (stdio_client(tap_params(record_path=str(record))) as (read, write),
                ClientSession(read, write) as session):
        await session.initialize()
        tools = await session.list_tools()
        assert 'echo' in {t.name for t in tools.tools}
        result = await session.call_tool('echo', {'text': '穿透测试'})
        assert result.content[0].text == '穿透测试'

    # 数据通道没被调试信息污染 + 会话被完整录制
    entries = load_recording(record)
    dirs = {e['dir'] for e in entries}
    assert 'C->S' in dirs and 'S->C' in dirs
    info = summary_of(record)
    assert info['methods'].get('initialize') == 1


@pytest.mark.asyncio
async def test_quiet_mode_still_records(tmp_path):
    """--quiet 只关渲染不关录制"""
    record = tmp_path / 'quiet.jsonl'
    params = tap_params(record_path=str(record))
    # args = [-m, mcp_tap.cli, --record, path, --, ...]，--quiet 插在 cli 名之后
    params.args.insert(2, '--quiet')
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        await session.call_tool('echo', {'text': 'x'})
    assert len(load_recording(record)) >= 4
