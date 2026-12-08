"""mcp-tap —— MCP 通信流量调试器。

用法：
    # 透明代理：所有调试信息走 stderr，stdout 始终是干净的 MCP 通道
    mcp-tap -- python -m your_mcp_server --your-args

    # 录制会话
    mcp-tap --record session.jsonl -- python -m your_mcp_server

    # 查看录制摘要
    mcp-tap --summary session.jsonl

AI 客户端配置（让 Claude Desktop / Qoder 等经由 tap 启动你的 server）：
    {"mcpServers": {"my-server": {"command": "mcp-tap",
                                   "args": ["--", "python", "-m", "your_mcp_server"]}}}
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .recorder import load_recording, summary_of


def main() -> int:
    parser = argparse.ArgumentParser(
        prog='mcp-tap',
        description='MCP 通信流量调试器：透明代理 stdio MCP server，'
                    '实时渲染 JSON-RPC 通信流（参数/响应/耗时），支持录制回放。')
    parser.add_argument('--record', metavar='FILE',
                        help='录制会话到 JSONL 文件')
    parser.add_argument('--quiet', action='store_true',
                        help='只录制不渲染（配合 --record 使用）')
    parser.add_argument('--summary', metavar='FILE',
                        help='查看录制文件摘要后退出')
    parser.add_argument('--replay', metavar='FILE',
                        help='把录制文件重放给目标 server（回归测试语义）')
    parser.add_argument('--per-request-timeout', type=float, default=10.0,
                        help='回放时每个请求的响应等待秒数（默认 10）')
    parser.add_argument('--json', action='store_true',
                        help='摘要以 JSON 输出（机器可读，配合 --summary 使用）')
    parser.add_argument('--filter', metavar='SUBSTR',
                        help='只渲染 method 含此子串的帧（录制仍全量；代理模式用）')
    parser.add_argument('--version', action='version', version='mcp-tap 0.1.0')
    parser.add_argument('server_cmd', nargs='*',
                        help='目标 MCP server 启动命令（-- 之后的部分）')
    args = parser.parse_args()

    if args.summary:
        try:
            info = summary_of(args.summary)
        except (ValueError, OSError) as e:
            print(f'错误: {e}', file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        print(f'帧数: {info["frames"]}  时长: {info["duration_sec"]:.1f}s')
        print('方法分布:')
        for m, c in sorted(info['methods'].items(), key=lambda kv: -kv[1]):
            print(f'  {m:40} x{c}')
        lat = info.get('latency') or {}
        if lat.get('count'):
            print(f'请求耗时: {lat["count"]} 次配对  '
                  f'平均 {lat["avg_sec"]:.2f}s  最慢 {lat["max_sec"]:.2f}s')
            for item in lat.get('slowest', []):
                print(f'  {item["method"]:40} {item["sec"]:.2f}s')
        return 0

    if args.replay:
        if not args.server_cmd:
            print('错误: --replay 需要目标 server 启动命令（-- 之后的部分）',
                  file=sys.stderr)
            return 2
        try:
            entries = load_recording(args.replay)
        except (ValueError, OSError) as e:
            print(f'错误: {e}', file=sys.stderr)
            return 2

        from .replay import replay_session, replay_summary

        async def _run_replay():
            return await replay_session(args.server_cmd, entries,
                                        per_request_timeout=args.per_request_timeout)

        results = asyncio.new_event_loop().run_until_complete(_run_replay())
        s = replay_summary(results)
        if args.json:
            print(json.dumps(s, ensure_ascii=False, indent=2))
        else:
            print(f"回放完成: {s['total']} 帧  有响应 {s['responded']}")
            for m in s['no_response']:
                print(f'  ⚠ 无响应: {m}')
            for m in s['unsent']:
                print(f'  ✗ 未送达: {m}')
        return 0 if not s['no_response'] and not s['unsent'] else 1

    if not args.server_cmd:
        parser.print_help()
        print('\n示例: mcp-tap -- python -m my_mcp_server --debug', file=sys.stderr)
        return 2

    from .proxy import run_tap
    return run_tap(args.server_cmd, quiet=args.quiet, record_path=args.record,
                   filter_substr=args.filter)


if __name__ == '__main__':
    sys.exit(main())
