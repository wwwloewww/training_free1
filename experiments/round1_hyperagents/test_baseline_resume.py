import unittest
from experiments.round1_hyperagents.baseline_resume import merge_completed


class BaselineResumeTests(unittest.TestCase):
    def test_completed_wrong_answers_and_invalid_labels_are_not_replaced(self):
        old=[{'id':'a','prediction':'None','status':'completed'},
             {'id':'b','prediction':'reject','status':'completed'},
             {'id':'c','status':'infrastructure_error','error_type':'APITimeoutError'}]
        late=[{'id':'a','prediction':'accept','status':'completed'},
              {'id':'b','prediction':'accept','status':'completed'},
              {'id':'c','prediction':'partial','status':'completed'}]
        result=merge_completed(old,late)
        self.assertEqual(result['a'],old[0]);self.assertEqual(result['b'],old[1])
        self.assertEqual(result['c'],late[2])
