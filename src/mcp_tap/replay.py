"""会话回放——把录制的 C->S 帧按序重发给目标 server。

回归测试语义：server 改动后，把历史会话原样重放一遍，对照每个
请求是否仍得到响应（响应内容可以变，但「有响应」这个契约不能破）。

- 只重放 C->S 帧（S->C 是 server 的输出，重放它没有意义）
- 请求间加可选间隔（默认 0，压紧执行）
- 每个请求等待其 id 对应的响应（或超时），输出对照结果
"""
from __future__ import annotations

import asyncio
import contextlib
import json


async def replay_session(server_cmd: list, entries: list,
                         per_request_timeout: float = 10.0,
                         interval: float = 0.0) -> list[dict]:
    """把录制的 C->S 帧（entries）重放给新起的 server。

    Returns:
        [{'method': ..., 'sent': bool, 'responded': bool, 'elapsed': float}]
        sent=False 表示写入失败（server 提前退出）
    """
    proc = await asyncio.create_subprocess_exec(
        *server_cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    assert proc.stdin is not None and proc.stdout is not None

    c2s = [e for e in entries if e.get('dir') == 'C->S']
    results: list[dict] = []
    try:
        for e in c2s:
            raw = e.get('raw', '')
            method = e.get('method') or 'unknown'
            entry_id = e.get('id')

            try:
                proc.stdin.write(raw.encode('utf-8') + b'\n')
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                results.append({'method': method, 'sent': False,
                                'responded': False, 'elapsed': 0.0})
                break

            # 无 id（通知）：server 无需应答
            if entry_id is None:
                results.append({'method': method, 'sent': True,
                                'responded': False, 'elapsed': 0.0})
                if interval:
                    await asyncio.sleep(interval)
                continue

            # 等 id 对应的响应
            responded = False
            elapsed = 0.0
            deadline = asyncio.get_event_loop().time() + per_request_timeout
            while asyncio.get_event_loop().time() < deadline:
                try:
                    line = await asyncio.wait_for(
                        proc.stdout.readline(),
                        timeout=max(0.05, deadline - asyncio.get_event_loop().time()))
                except asyncio.TimeoutError:
                    break
                if not line:
                    break   # server 退出
                try:
                    msg = json.loads(line.decode('utf-8', errors='replace'))
                except json.JSONDecodeError:
                    continue
                if str(msg.get('id')) == str(entry_id) and 'method' not in msg:
                    responded = True
                    break
            elapsed = round(per_request_timeout - max(
                0.0, deadline - asyncio.get_event_loop().time()), 3)
            results.append({'method': method, 'sent': True,
                            'responded': responded, 'elapsed': elapsed})
            if interval:
                await asyncio.sleep(interval)
    finally:
        if proc.stdin:
            proc.stdin.close()
        with contextlib.suppress(Exception):
            proc.kill()
        await proc.wait()
    return results


def replay_summary(results: list[dict]) -> dict:
    """回放结果 → 摘要（总数/有响应数/未响应清单）"""
    total = len(results)
    responded = sum(1 for r in results if r['responded'])
    missing = [r['method'] for r in results if r['sent'] and not r['responded']]
    unsent = [r['method'] for r in results if not r['sent']]
    return {'total': total, 'responded': responded,
            'no_response': missing, 'unsent': unsent}
