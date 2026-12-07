"""会话录制与回放：JSONL 格式，每行一帧。

录制文件结构（每行一个 JSON 对象）：
    {"t": 0.123, "dir": "C->S", "raw": "原始行", "kind": "...", "method": "..."}
t 为相对会话开始的秒数——回放时可按时间差重演节奏。
"""

from __future__ import annotations

import json
import time
from pathlib import Path


class Recorder:
    """录制 MCP 通信会话到 JSONL 文件"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._file = None
        self._start = None
        self.count = 0

    def start(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open('w', encoding='utf-8')
        self._start = time.time()
        self._write_meta()

    def _write_meta(self):
        meta = {'t': 0.0, 'dir': 'META', 'started_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                'format': 'mcp-tap-recording-v1'}
        json_line = json.dumps(meta, ensure_ascii=False)
        self._file.write(json_line + '\n')
        self._file.flush()

    def record(self, raw: str, direction: str, kind: str = '', method: str = '',
               msg_id: str | None = None):
        if self._file is None:
            return
        entry = {
            't': round(time.time() - self._start, 3),
            'dir': direction,
            'kind': kind,
            'method': method,
            'raw': raw,
        }
        if msg_id is not None:
            entry['id'] = msg_id   # 供 summary 按请求/响应配对计算耗时
        self._file.write(json.dumps(entry, ensure_ascii=False) + '\n')
        self._file.flush()
        self.count += 1

    def stop(self):
        if self._file is not None:
            self._file.close()
            self._file = None


def load_recording(path: str | Path) -> list[dict]:
    """读取录制文件，返回帧条目列表（跳过 META 行，校验格式）"""
    entries = []
    with open(path, encoding='utf-8') as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f'录制文件第 {line_no} 行不是合法 JSON: {e}') from None
            if obj.get('dir') == 'META':
                continue
            if 'raw' not in obj or 'dir' not in obj:
                raise ValueError(f'录制文件第 {line_no} 行缺少 raw/dir 字段')
            entries.append(obj)
    return entries


def summary_of(path: str | Path) -> dict:
    """录制文件摘要：帧数、方法分布、时长、请求耗时统计。

    耗时统计：按 id 配对 C->S 请求与 S->C 响应，elapsed = 响应t − 请求t；
    无 id 的帧（通知/坏行）与旧格式录制（无 id 字段）不参与配对。
    """
    entries = load_recording(path)
    if not entries:
        return {'frames': 0, 'duration_sec': 0, 'methods': {},
                'latency': {'count': 0, 'avg_sec': 0.0, 'max_sec': 0.0, 'slowest': []}}
    methods: dict[str, int] = {}
    pending: dict[str, dict] = {}   # id -> 请求条目
    latencies: list[tuple[str, float]] = []   # (method, elapsed)
    for e in entries:
        m = e.get('method') or e.get('kind') or 'unknown'
        methods[m] = methods.get(m, 0) + 1
        msg_id = e.get('id')
        if msg_id is None:
            continue
        if e.get('kind') == 'request' and e.get('dir') == 'C->S':
            pending[msg_id] = e
        elif e.get('kind') == 'response' and e.get('dir') == 'S->C':
            req = pending.pop(msg_id, None)
            if req is not None:
                elapsed = round(max(0.0, e.get('t', 0) - req.get('t', 0)), 3)
                latencies.append((req.get('method') or 'unknown', elapsed))

    latencies.sort(key=lambda pair: -pair[1])
    slowest = [{'method': m, 'sec': s} for m, s in latencies[:3]]
    count = len(latencies)
    total = sum(s for _, s in latencies)
    return {
        'frames': len(entries),
        'duration_sec': entries[-1].get('t', 0) if entries else 0,
        'methods': methods,
        'latency': {
            'count': count,
            'avg_sec': round(total / count, 3) if count else 0.0,
            'max_sec': latencies[0][1] if latencies else 0.0,
            'slowest': slowest,
        },
    }
