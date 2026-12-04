"""极简 MCP echo server（测试夹具）：零依赖 JSON-RPC，newline-delimited。

实现了 tap 端到端测试所需的最低协议面：initialize / tools/list / tools/call echo。
"""
import contextlib
import json
import sys

TOOLS = [
    {'name': 'echo', 'description': '原样返回输入文本',
     'inputSchema': {'type': 'object',
                     'properties': {'text': {'type': 'string'}},
                     'required': ['text']}},
]


def emit(msg: dict):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def handle(msg: dict):
    method = msg.get('method')
    msg_id = msg.get('id')

    if msg_id is not None:
        if method == 'initialize':
            emit({'jsonrpc': '2.0', 'id': msg_id, 'result': {
                'protocolVersion': '2024-11-05',
                'capabilities': {'tools': {}},
                'serverInfo': {'name': 'echo-server', 'version': '0.1.0'}}})
        elif method == 'tools/list':
            emit({'jsonrpc': '2.0', 'id': msg_id, 'result': {'tools': TOOLS}})
        elif method == 'tools/call':
            text = (msg.get('params', {}).get('arguments') or {}).get('text', '')
            emit({'jsonrpc': '2.0', 'id': msg_id, 'result': {
                'content': [{'type': 'text', 'text': text}]}})
        else:
            emit({'jsonrpc': '2.0', 'id': msg_id,
                  'error': {'code': -32601, 'message': f'Method not found: {method}'}})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        with contextlib.suppress(json.JSONDecodeError):
            handle(json.loads(line))   # 非 JSON 行静默忽略（与真实 server 一致）


if __name__ == '__main__':
    main()
