"""replay 回放测试——零子进程：fake server 流 + 录制条目注入"""
import asyncio

from mcp_tap.replay import replay_session, replay_summary


def _entries():
    return [
        {'t': 0.0, 'dir': 'C->S', 'kind': 'request', 'method': 'initialize',
         'raw': '{"id":"1","method":"initialize"}', 'id': '1'},
        {'t': 0.2, 'dir': 'S->C', 'kind': 'response', 'method': '',
         'raw': '{"id":"1","result":{}}', 'id': '1'},
        {'t': 0.5, 'dir': 'C->S', 'kind': 'request', 'method': 'tools/call',
         'raw': '{"id":"2","method":"tools/call"}', 'id': '2'},
        {'t': 1.0, 'dir': 'C->S', 'kind': 'notification', 'method': 'notify/x',
         'raw': '{"method":"notify/x"}'},
    ]


class TestReplaySummary:
    def test_counts(self):
        results = [{'method': 'a', 'sent': True, 'responded': True, 'elapsed': 0.1},
                   {'method': 'b', 'sent': True, 'responded': False, 'elapsed': 10.0},
                   {'method': 'c', 'sent': False, 'responded': False, 'elapsed': 0.0}]
        s = replay_summary(results)
        assert s['total'] == 3 and s['responded'] == 1
        assert s['no_response'] == ['b'] and s['unsent'] == ['c']


class TestReplaySession:
    def test_echo_server_all_respond(self):
        """真实零依赖 echo server（fixtures/echo_server.py）全响应"""
        import os
        echo = os.path.join(os.path.dirname(__file__), 'fixtures', 'echo_server.py')
        entries = [
            {'t': 0.0, 'dir': 'C->S', 'kind': 'request', 'method': 'initialize',
             'raw': '{"id":"1","method":"initialize","params":{}}', 'id': '1'},
            {'t': 0.1, 'dir': 'C->S', 'kind': 'request', 'method': 'tools/call',
             'raw': '{"id":"2","method":"tools/call"}', 'id': '2'},
        ]
        results = asyncio.run(replay_session(
            ['python', echo], entries, per_request_timeout=5.0))
        assert all(r['responded'] for r in results)

    def test_results_shape(self):
        results = asyncio.run(replay_session(
            ['python', '-c', 'import sys; sys.stdin.read()'],
            _entries()))
        # server 不响应 → 全部 responded=False（但 sent=True）
        assert all(r['sent'] for r in results)
        assert all(not r['responded'] for r in results)


class TestRecordReplayLoop:
    def test_record_then_replay_roundtrip(self, tmp_path):
        """录制 → 回放闭环：录下来的 C->S 帧能原样重放给 echo server"""
        import os

        from mcp_tap.recorder import Recorder, load_recording

        echo = os.path.join(os.path.dirname(__file__), 'fixtures', 'echo_server.py')
        rec = Recorder(str(tmp_path / 's.jsonl'))
        rec.start()
        rec.record('{"id":"1","method":"initialize","params":{}}', 'C->S',
                   'request', 'initialize', msg_id='1')
        rec.record('{"id":"1","result":{}}', 'S->C', 'response', '', msg_id='1')
        rec.record('{"id":"2","method":"tools/call","params":{}}', 'C->S',
                   'request', 'tools/call', msg_id='2')
        rec.stop()

        entries = load_recording(str(tmp_path / 's.jsonl'))
        c2s = [e for e in entries if e['dir'] == 'C->S']
        assert len(c2s) == 2

        results = asyncio.run(replay_session(
            ['python', echo], c2s, per_request_timeout=5.0))
        assert len(results) == 2
        assert all(r['sent'] for r in results)
        assert sum(r['responded'] for r in results) == 2
