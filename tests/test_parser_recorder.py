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
