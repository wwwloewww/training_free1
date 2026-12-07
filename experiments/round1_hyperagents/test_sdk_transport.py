from types import SimpleNamespace
import unittest
from experiments.round1_hyperagents.sdk_transport import configure_sdk


class TransportTests(unittest.TestCase):
    def test_client_timeout_exceeds_proxy_and_sdk_does_not_retry(self):
        calls=[]
        module=SimpleNamespace(completion=lambda *a,**k:calls.append((a,k)))
        configure_sdk(module);configure_sdk(module)
        module.completion(model='openai/solver_qwen',messages=[{'role':'user','content':'unchanged'}],
                          temperature=0,max_tokens=16384)
        self.assertEqual(len(calls),1)
        options=calls[0][1]
        self.assertEqual(options['timeout'],5100)
        self.assertEqual(options['num_retries'],0)
        self.assertEqual(options['max_retries'],0)
        self.assertEqual({k:v for k,v in options.items() if k not in ('timeout','num_retries','max_retries')},
            {'model':'openai/solver_qwen','messages':[{'role':'user','content':'unchanged'}],
             'temperature':0,'max_tokens':16384})
