import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
import urllib.request
from infra.proxy.ledger import Ledger
from infra.proxy.service import Proxy, serve


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proxy = Proxy('http://unused.invalid','unit-test-only',root=Path(self.tmp.name)/'global')
        self.calls = 0
        def provider(body):
            self.calls += 1
            return {'model':body['model'],'choices':[{'message':{'content':'OK'},'finish_reason':'stop'}],
                    'usage':{'prompt_tokens':100,'completion_tokens':10,'total_tokens':110,
                             'prompt_tokens_details':{'cached_tokens':20}}}
        self.proxy.provider = provider
        child = Ledger(str(Path(self.tmp.name)/'child.sqlite'),110,check_same_thread=False)
        self.server = serve(self.proxy,'solver_task','unit-only',child,110)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.tmp.cleanup()

    def request(self, body):
        request = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}/v1/chat/completions',
                  data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-Role':'coach_meta'})
        try:
            with self.opener.open(request,timeout=5) as r:
                return r.status,json.load(r)
        except urllib.error.HTTPError as e:
            return e.code,json.load(e)

    def body(self):
        return {'model':'qwen4-max','messages':[{'role':'user','content':'unit fixture'}],'max_tokens':10}

    def test_real_http_limit_and_server_owned_role(self):
        self.assertEqual(self.request(self.body())[0],200)
        status,result = self.request(self.body())
        self.assertEqual(status,429)
        self.assertEqual(result['error']['code'],'hard_token_budget_exhausted')
        self.assertEqual(self.calls,1)
        row = self.proxy.ledger.export()[0]
        self.assertEqual(row['role'],'solver_task')
        self.assertEqual(row['noncached_equivalent_tokens'],90)

    def test_search_bypass_is_rejected_before_provider(self):
        self.assertEqual(self.request({**self.body(),'enable_search':True})[0],400)
        self.assertEqual(self.calls,0)

    def test_remote_image_url_is_rejected_before_provider(self):
        body = self.body()
        body['messages'] = [{'role':'user','content':[{'type':'image_url','image_url':{'url':'https://example.com'}}]}]
        self.assertEqual(self.request(body)[0],400)
        self.assertEqual(self.calls,0)

    def test_unmapped_model_is_rejected_before_provider(self):
        self.assertEqual(self.request({**self.body(),'model':'https://example.com'})[0],400)
        self.assertEqual(self.calls,0)
