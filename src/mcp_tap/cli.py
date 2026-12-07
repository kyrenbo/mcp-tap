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
import json
import sys

from .recorder import summary_of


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

    if not args.server_cmd:
        parser.print_help()
        print('\n示例: mcp-tap -- python -m my_mcp_server --debug', file=sys.stderr)
        return 2

    from .proxy import run_tap
    return run_tap(args.server_cmd, quiet=args.quiet, record_path=args.record,
                   filter_substr=args.filter)


if __name__ == '__main__':
    sys.exit(main())
