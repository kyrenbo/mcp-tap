"""终端渲染：把解析后的帧渲染成彩色可读的调试流。

全部 ANSI 转义纯手写，零第三方依赖。所有渲染写入 stderr——
stdout 是 MCP 数据通道，调试信息走 stderr 是透明代理的铁律。
"""

from __future__ import annotations

import sys
import time

from .parser import Frame

# ANSI 色彩
_DIM = '\033[2m'
_RESET = '\033[0m'
_CYAN = '\033[36m'
_GREEN = '\033[32m'
_RED = '\033[31m'
_YELLOW = '\033[33m'
_MAGENTA = '\033[35m'
_BOLD = '\033[1m'


class Renderer:
    """把 Frame 渲染为一行彩色调试输出"""

    def __init__(self, quiet: bool = False, show_ts: bool = True,
                 out=None, filter_substr: str | None = None):
        self.quiet = quiet
        self.show_ts = show_ts
        self.filter_substr = (filter_substr or '').lower() or None
        self.start = time.time()
        self._out = out or sys.stderr

    def render(self, frame: Frame):
        if self.quiet:
            return
        if self.filter_substr and frame.kind != 'empty':
            # 过滤只影响渲染：method/summary 任一命中即显示（录制仍全量）
            haystack = f'{frame.method or ""} {frame.summary or ""}'.lower()
            if self.filter_substr not in haystack:
                return
        ts = f'{time.time() - self.start:7.2f}s ' if self.show_ts else ''
        if frame.kind == 'empty':
            return
        if not frame.ok:
            line = f'{ts}{_DIM}[{frame.direction}] 透传非 JSON 行{_RESET}'
        else:
            arrow, color = self._direction_style(frame)
            kind_tag = self._kind_tag(frame)
            line = f'{ts}{arrow} {color}{_BOLD}{kind_tag}{_RESET} {frame.summary}'
        print(line, file=self._out)

    def _direction_style(self, frame: Frame) -> tuple[str, str]:
        if frame.direction == 'C->S':
            return '→', _CYAN
        return '←', _GREEN

    def _kind_tag(self, frame: Frame) -> str:
        if frame.kind == 'request':
            return 'REQ'
        if frame.kind == 'notification':
            return f'{_MAGENTA}NOTE{_RESET}{_YELLOW}'
        if frame.kind == 'response':
            return f'{_RED if frame.result_is_error else "OK "}{_RESET}{_GREEN}'
        return '???'
