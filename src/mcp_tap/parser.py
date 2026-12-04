"""JSON-RPC 消息解析：从一行文本提取方向、方法、耗时等调试元数据。

MCP stdio 传输使用 newline-delimited JSON。解析失败的行原样透传
（透明代理的第一原则：看不懂的也要转发，绝不吞帧）。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field


@dataclass
class Frame:
    """一帧 MCP 通信的解析结果"""

    raw: str                      # 原始行（透传用）
    direction: str                # 'C->S'（客户端→server 请求）或 'S->C'（响应/推送）
    ok: bool = False              # 是否为合法 JSON
    method: str | None = None     # 请求方法（tools/call 等）
    msg_id: str | None = None     # 请求/响应 id
    kind: str = 'unknown'         # request / response / notification / unknown
    result_is_error: bool = False # 响应是否为 JSON-RPC error
    summary: str = ''             # 人读摘要
    ts: float = field(default_factory=time.time)


def parse_line(raw: str, direction: str,
               pending: dict | None = None) -> Frame:
    """解析一行。

    Args:
        raw: 原始行文本
        direction: 'C->S' 或 'S->C'
        pending: 方向为 S->C 时传入请求侧的 {id: 发出时间戳}，用于计算耗时
    """
    frame = Frame(raw=raw, direction=direction)
    text = raw.strip()
    if not text:
        frame.kind = 'empty'
        return frame

    try:
        msg = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        frame.summary = '非 JSON 行（原样透传）'
        return frame

    frame.ok = True
    if not isinstance(msg, dict):
        frame.summary = f'JSON {type(msg).__name__}'
        return frame

    frame.msg_id = str(msg.get('id')) if msg.get('id') is not None else None
    method = msg.get('method')
    frame.method = method

    if method is not None:
        # 请求或通知
        frame.kind = 'notification' if frame.msg_id is None else 'request'
        params = msg.get('params') or {}
        frame.summary = _summarize_request(method, params)
    else:
        # 响应
        frame.kind = 'response'
        if pending and frame.msg_id in pending:
            frame.ts = pending[frame.msg_id]  # 起点为请求发出时刻
            elapsed = time.time() - pending.pop(frame.msg_id)
            frame.summary = _summarize_response(msg, elapsed=elapsed)
        else:
            frame.summary = _summarize_response(msg)
        frame.result_is_error = 'error' in msg
    return frame


def _summarize_request(method: str, params: dict) -> str:
    if method.startswith('notifications/'):
        return f'{method} {params.get("name", "")}'.rstrip()
    name = ''
    if method == 'tools/call':
        name = params.get('name', '')
        args = params.get('arguments') or {}
        arg_preview = ', '.join(
            f'{k}={_preview(v)}' for k, v in list(args.items())[:3])
        return f'tools/call {name}({arg_preview})'
    if method == 'tools/list':
        return 'tools/list'
    if method == 'initialize':
        return f'initialize client={_dive(params, "clientInfo", "name")}'
    extra = {k: _preview(v) for k, v in list((params or {}).items())[:2]}
    return f'{method} {extra}'.rstrip()


def _summarize_response(msg: dict, elapsed: float | None = None) -> str:
    prefix = f'{elapsed * 1000:.0f}ms ' if elapsed is not None else ''
    if 'error' in msg:
        err = msg['error']
        return f'{prefix}✗ error {err.get("code")}: {err.get("message", "")[:60]}'
    result = msg.get('result')
    if isinstance(result, dict) and 'tools' in result:
        names = [t.get('name') for t in result['tools']]
        shown = ', '.join(names[:6])
        more = ' ...' if len(names) > 6 else ''
        return f'{prefix}→ {len(names)} tools: {shown}{more}'
    if isinstance(result, dict) and 'content' in result:
        texts = [c.get('text', '') for c in result['content'] if isinstance(c, dict)]
        joined = ' '.join(texts)[:80]
        return f'{prefix}→ {joined}'
    return f'{prefix}→ {str(result)[:80]}'


def _preview(v) -> str:
    s = str(v)
    return s if len(s) <= 40 else s[:37] + '...'


def _dive(d: dict, *keys):
    cur = d
    for k in keys:
        cur = cur.get(k) if isinstance(cur, dict) else None
        if cur is None:
            return ''
    return cur
