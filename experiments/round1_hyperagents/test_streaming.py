import io
import json
from pathlib import Path
import tempfile
import http.server
import threading
import itertools
from unittest.mock import patch
import unittest
from infra.proxy.service import Proxy
from infra.proxy.streaming import IncompleteStream, StreamWallTimeout, collect_sse


def stream(*events):
    return io.BytesIO(b''.join(b'data: ' + json.dumps(e).encode() + b'\n\n' for e in events))


class StreamingTests(unittest.TestCase):
    def test_total_deadline_is_distinguishable_from_socket_idle_timeout(self):
        payload=stream({'choices':[{'delta':{'content':'partial'},'finish_reason':None}]})
        with patch('infra.proxy.streaming.time.monotonic',return_value=601):
            with self.assertRaises(StreamWallTimeout) as caught:
                collect_sse(payload,max_seconds=600,started=0)
        self.assertFalse(caught.exception.transport['usage_observed'])

    def test_active_stream_can_exceed_read_idle_timeout_without_losing_usage(self):
        payload=stream({'model':'glm-5','choices':[{'delta':{'content':'OK'},'finish_reason':'stop'}]},
            {'choices':[],'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}})
        with patch('infra.proxy.streaming.time.monotonic',side_effect=itertools.chain([0],itertools.repeat(601))):
            self.assertEqual(collect_sse(payload)['usage']['total_tokens'],15)

    def test_real_http_provider_requests_stream_usage_and_settles_reasoning(self):
        received = []
        class Provider(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                received.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                events = stream({'model':'glm-5', 'choices':[{'index':0, 'delta':{'content':'OK'}, 'finish_reason':'stop'}]},
                    {'choices':[], 'usage':{'prompt_tokens':10, 'completion_tokens':5, 'total_tokens':15,
                        'completion_tokens_details':{'reasoning_tokens':3}}}).getvalue()
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(events)))
                self.end_headers()
                self.wfile.write(events)
        server = http.server.ThreadingHTTPServer(('127.0.0.1',0), Provider)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                proxy = Proxy('http://127.0.0.1:' + str(server.server_port), 'fixture', root=Path(directory))
                proxy.dispatch({'model':'glm-5','messages':[{'role':'user','content':'fixture'}]}, 'solver_task', 'fixture')
                self.assertTrue(received[0]['stream'])
                self.assertEqual(received[0]['stream_options'], {'include_usage':True})
                self.assertEqual(proxy.ledger.export()[0]['used'], 15)
                self.assertEqual(proxy.ledger.export()[0]['reasoning_tokens'], 3)
        finally:
            server.shutdown()
            server.server_close()

    def test_reasoning_answer_and_final_usage_are_separate(self):
        result = collect_sse(stream(
            {'model':'fixture', 'choices':[{'delta':{'reasoning_content':'internal'}, 'finish_reason':None}]},
            {'choices':[{'delta':{'content':'{"response":"accept"}'}, 'finish_reason':'stop'}]},
            {'choices':[], 'usage':{'prompt_tokens':20,'completion_tokens':10,'total_tokens':30,
                'completion_tokens_details':{'reasoning_tokens':7}}}))
        self.assertEqual(result['choices'][0]['message']['content'], '{"response":"accept"}')
        self.assertEqual(result['usage']['completion_tokens_details']['reasoning_tokens'], 7)

    def test_disconnect_before_usage_retains_reservation(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy = Proxy('http://unused.invalid', 'fixture', root=Path(directory))
            proxy.provider = lambda body: collect_sse(stream({'choices':[{'delta':{'content':'partial'},'finish_reason':None}]}))
            with self.assertRaises(IncompleteStream):
                proxy.dispatch({'model':'glm-5', 'messages':[{'role':'user','content':'fixture'}]}, 'solver_task', 'fixture')
            rows = proxy.ledger.export()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['state'], 'pending')
            self.assertEqual(rows[0]['reserved'], 2000000)

    def test_conflicting_thinking_mode_rejected_before_reservation(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy = Proxy('http://unused.invalid', 'fixture', root=Path(directory),
                          model_policy={'glm-5':{'enable_thinking':True}})
            with self.assertRaises(ValueError):
                proxy.dispatch({'model':'glm-5','messages':[{'role':'user','content':'fixture'}],
                                'enable_thinking':False}, 'solver_task', 'fixture')
            self.assertEqual(proxy.ledger.export(), [])
