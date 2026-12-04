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

    def record(self, raw: str, direction: str, kind: str = '', method: str = ''):
        if self._file is None:
            return
        entry = {
            't': round(time.time() - self._start, 3),
            'dir': direction,
            'kind': kind,
            'method': method,
            'raw': raw,
        }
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
    """录制文件摘要：帧数、方法分布、时长。空录制返回零值摘要"""
    entries = load_recording(path)
    if not entries:
        return {'frames': 0, 'duration_sec': 0, 'methods': {}}
    methods: dict[str, int] = {}
    for e in entries:
        m = e.get('method') or e.get('kind') or 'unknown'
        methods[m] = methods.get(m, 0) + 1
    return {
        'frames': len(entries),
        'duration_sec': entries[-1].get('t', 0) if entries else 0,
        'methods': methods,
    }
