"""透明代理核心：客户端 ↔ tap ↔ 目标 MCP server。

数据面（绝不改动）：
    客户端 stdin  ─→ tap ─→ server stdin
    server stdout ─→ tap ─→ 客户端 stdout
控制面（调试信息）：
    每帧解析 → 渲染到 tap 自身 stderr → 可选录制 JSONL

第一原则：看不懂的行也要原样转发，绝不吞帧、绝不改写。
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import threading

from .parser import parse_line
from .recorder import Recorder
from .render import Renderer


class TapProxy:
    """stdin/stdout 透明代理 + 帧解析渲染 + 可选录制"""

    def __init__(self, server_cmd: list[str], renderer: Renderer | None = None,
                 recorder: Recorder | None = None):
        self.server_cmd = server_cmd
        self.renderer = renderer or Renderer()
        self.recorder = recorder
        self.pending: dict[str, float] = {}   # 请求 id -> 发出时间戳（算耗时）
        self.frames = 0
        self._server: asyncio.subprocess.Process | None = None
        self._stopping = False

    async def run(self) -> int:
        """启动代理直到任一管道关闭。返回退出码"""
        self._server = await asyncio.create_subprocess_exec(
            *self.server_cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=None,   # server 的 stderr 直接透传给用户（它的日志通道）
        )
        # Windows Proactor loop 不支持 connect_read_pipe（WinError 6），
        # stdin 改用专用线程同步读取，经线程安全队列喂给事件循环——双平台稳定
        self._stdin_queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        threading.Thread(target=self._stdin_thread, args=(loop,), daemon=True).start()

        await asyncio.gather(
            self._pump_client_to_server(),
            self._pump_server_to_client(),
        )
        await self._shutdown()
        return 0

    def _stdin_thread(self, loop: asyncio.AbstractEventLoop):
        """同步读 stdin 的专用线程（阻塞读在 Windows 上 100% 可移植）"""
        try:
            for raw in sys.stdin.buffer:
                loop.call_soon_threadsafe(self._stdin_queue.put_nowait, raw)
        except (OSError, ValueError):
            pass
        finally:
            loop.call_soon_threadsafe(self._stdin_queue.put_nowait, b'')

    async def _pump_client_to_server(self):
        """客户端 → server：从 stdin 队列取行，解析渲染后转发"""
        assert self._server is not None and self._server.stdin is not None
        while not self._stopping:
            line = await self._stdin_queue.get()
            if not line:   # 空字节 = stdin 关闭（线程 EOF），连带关闭 server stdin
                self._server.stdin.close()
                break
            raw = line.decode('utf-8', errors='replace')
            self._handle_line(raw, direction='C->S')
            self._server.stdin.write(line)
            await self._server.stdin.drain()

    async def _pump_server_to_client(self):
        """server → 客户端：逐行读 server stdout，解析渲染后回写"""
        assert self._server is not None and self._server.stdout is not None
        while not self._stopping:
            line = await self._server.stdout.readline()
            if not line:   # server 退出
                break
            raw = line.decode('utf-8', errors='replace')
            self._handle_line(raw, direction='S->C')
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def _handle_line(self, raw: str, direction: str):
        frame = parse_line(raw, direction, pending=self.pending)
        self.frames += 1
        self.renderer.render(frame)
        if self.recorder is not None:
            self.recorder.record(raw, direction, frame.kind,
                                 frame.method or '', msg_id=frame.msg_id)

    async def _shutdown(self):
        self._stopping = True
        if self.recorder is not None:
            self.recorder.stop()
        if self._server is not None and self._server.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._server.terminate()
            try:
                await asyncio.wait_for(self._server.wait(), timeout=3)
            except asyncio.TimeoutError:
                self._server.kill()


def run_tap(server_cmd: list[str], quiet: bool = False,
            record_path: str | None = None,
            filter_substr: str | None = None) -> int:
    """同步入口：组装渲染器/录制器并启动代理"""
    if not server_cmd:
        print('错误：-- 之后必须提供目标 MCP server 的启动命令', file=sys.stderr)
        return 2

    renderer = Renderer(quiet=quiet, filter_substr=filter_substr)
    recorder = Recorder(record_path) if record_path else None
    if recorder is not None:
        recorder.start()
        print(f'⏺ 录制中 → {record_path}', file=sys.stderr)
    print(f'🔗 mcp-tap 已接入: {" ".join(server_cmd)}  (Ctrl+C 退出)', file=sys.stderr)

    proxy = TapProxy(server_cmd, renderer=renderer, recorder=recorder)
    loop = asyncio.new_event_loop()
    try:
        code = loop.run_until_complete(proxy.run())
        return code
    except KeyboardInterrupt:
        loop.run_until_complete(proxy._shutdown())
        return 0
    finally:
        loop.close()


if __name__ == '__main__':
    sys.exit(run_tap(sys.argv[1:]))
