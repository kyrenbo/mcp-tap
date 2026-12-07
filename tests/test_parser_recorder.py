"""解析器与录制器单元测试（纯逻辑，零 IO）"""
import json

from mcp_tap.parser import parse_line
from mcp_tap.recorder import Recorder, load_recording, summary_of


class TestParser:
    def test_request_tools_call(self):
        raw = json.dumps({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                          'params': {'name': 'get_holidays', 'arguments': {'year': 2026}}})
        f = parse_line(raw, 'C->S')
        assert f.ok and f.kind == 'request'
        assert f.method == 'tools/call' and f.msg_id == '7'
        assert 'get_holidays' in f.summary and 'year=2026' in f.summary

    def test_response_with_tools_list(self):
        raw = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'tools': [
            {'name': f'tool_{i}'} for i in range(8)]}})
        f = parse_line(raw, 'S->C')
        assert f.kind == 'response'
        assert '8 tools' in f.summary and '...' in f.summary

    def test_error_response_flagged(self):
        raw = json.dumps({'jsonrpc': '2.0', 'id': 2,
                          'error': {'code': -32601, 'message': 'Method not found'}})
        f = parse_line(raw, 'S->C')
        assert f.result_is_error and 'error' in f.summary

    def test_notification(self):
        raw = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        f = parse_line(raw, 'C->S')
        assert f.kind == 'notification' and f.msg_id is None

    def test_non_json_passthrough(self):
        """非 JSON 行必须标记不 ok——透明代理要原样转发"""
        f = parse_line('some random garbage', 'C->S')
        assert not f.ok

    def test_latency_from_pending(self):
        """响应帧的 ts 取自请求发出时刻 → summary 带 ms 耗时"""
        import time
        pending = {'9': time.time() - 0.5}
        raw = json.dumps({'jsonrpc': '2.0', 'id': 9, 'result': {'ok': True}})
        f = parse_line(raw, 'S->C', pending=pending)
        assert 'ms' in f.summary and '9' not in pending  # 弹出防泄漏

    def test_initialize_summary(self):
        raw = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                          'params': {'clientInfo': {'name': 'claude-desktop'}, 'x': 1}})
        f = parse_line(raw, 'C->S')
        assert 'claude-desktop' in f.summary


class TestRecorder:
    def test_record_and_load_roundtrip(self, tmp_path):
        path = tmp_path / 's.jsonl'
        rec = Recorder(path)
        rec.start()
        rec.record(json.dumps({'a': 1}), 'C->S', 'request', 'tools/list')
        rec.record(json.dumps({'b': 2}), 'S->C', 'response')
        rec.stop()
        entries = load_recording(path)
        assert len(entries) == 2
        assert entries[0]['dir'] == 'C->S' and entries[0]['method'] == 'tools/list'

    def test_meta_line_skipped(self, tmp_path):
        path = tmp_path / 's.jsonl'
        rec = Recorder(path)
        rec.start()   # 写入 META 行
        rec.stop()
        assert load_recording(path) == []

    def test_summary_counts(self, tmp_path):
        path = tmp_path / 's.jsonl'
        rec = Recorder(path)
        rec.start()
        for _i in range(3):
            rec.record('{}', 'C->S', 'request', 'tools/call')
        rec.record('{}', 'S->C', 'response')
        rec.stop()
        info = summary_of(path)
        assert info['frames'] == 4
        assert info['methods']['tools/call'] == 3

    def test_corrupted_line_rejected(self, tmp_path):
        path = tmp_path / 'bad.jsonl'
        path.write_text('{"t":0,"dir":"C->S","raw":"x"}\n{broken\n', encoding='utf-8')
        import pytest
        with pytest.raises(ValueError, match='不是合法 JSON'):
            load_recording(path)


class TestLatencySummary:
    def _write_session(self, tmp_path):
        """一条完整请求/响应会话（带 id）+ 一条无 id 通知"""
        r = Recorder(tmp_path / 's.jsonl')
        r.start()
        r.record('{"id":"1","method":"tools/call"}', 'C->S', 'request',
                 'tools/call', msg_id='1')
        r.record('{"id":"1","result":{}}', 'S->C', 'response', '',
                 msg_id='1')
        r.record('{"method":"notify/x"}', 'C->S', 'notification', 'notify/x')
        r.stop()
        return tmp_path / 's.jsonl'

    def test_latency_paired_by_id(self, tmp_path):
        path = self._write_session(tmp_path)
        # 手工改时间制造可控耗时：请求 t 需与响应 t 差值——直接改文件
        import json
        lines = path.read_text(encoding='utf-8').splitlines()
        entries = [json.loads(line) for line in lines]
        for e in entries:
            if e.get('kind') == 'request':
                e['t'] = 1.0
            if e.get('kind') == 'response':
                e['t'] = 2.5
        path.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in entries),
                        encoding='utf-8')
        info = summary_of(path)
        lat = info['latency']
        assert lat['count'] == 1
        assert lat['avg_sec'] == 1.5
        assert lat['max_sec'] == 1.5
        assert lat['slowest'][0]['method'] == 'tools/call'

    def test_unpaired_response_ignored(self, tmp_path):
        r = Recorder(tmp_path / 'u.jsonl')
        r.start()
        r.record('{"id":"9","result":{}}', 'S->C', 'response', '', msg_id='9')
        r.stop()
        info = summary_of(tmp_path / 'u.jsonl')
        assert info['latency']['count'] == 0

    def test_old_format_without_id_still_loads(self, tmp_path):
        """旧格式录制（无 id）向后兼容：可加载，只是不参与配对"""
        p = tmp_path / 'old.jsonl'
        p.write_text(
            '{"t":0,"dir":"META"}\n'
            '{"t":1,"dir":"C->S","kind":"request","method":"x","raw":"{}"}\n',
            encoding='utf-8')
        info = summary_of(p)
        assert info['frames'] == 1
        assert info['latency']['count'] == 0


class TestRenderFilter:
    def _frame(self, method='tools/call', summary='调用工具'):
        from mcp_tap.parser import Frame
        f = Frame(raw='{}', direction='C->S')
        f.ok = True
        f.kind = 'request'
        f.method = method
        f.summary = summary
        return f

    def _captured_out(self):
        import io
        return io.StringIO()

    def test_filter_blocks_non_matching(self):
        import io
        out = io.StringIO()
        from mcp_tap.render import Renderer
        r = Renderer(out=out, filter_substr='tools/list')
        r.render(self._frame(method='tools/call', summary='调用工具'))
        assert out.getvalue() == ''

    def test_filter_passes_matching(self):
        import io
        out = io.StringIO()
        from mcp_tap.render import Renderer
        r = Renderer(out=out, filter_substr='tools/call')
        r.render(self._frame(method='tools/call', summary='调用工具'))
        assert '调用工具' in out.getvalue()

    def test_filter_matches_summary_too(self):
        import io
        out = io.StringIO()
        from mcp_tap.render import Renderer
        r = Renderer(out=out, filter_substr='出错')
        r.render(self._frame(method='zzz', summary='请求出错，降级'))
        assert '出错' in out.getvalue()
