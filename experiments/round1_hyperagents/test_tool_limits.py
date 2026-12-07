from types import SimpleNamespace
import unittest
from experiments.round1_hyperagents.tool_limits import protect


class ToolLimitTests(unittest.TestCase):
    def test_shared_limit_blocks_before_41st_side_effect(self):
        executed=[]
        one=SimpleNamespace(tool_function=lambda:executed.append('one'))
        two=SimpleNamespace(tool_function=lambda:executed.append('two'))
        counts={'tool_calls':0,'blocked_tool_calls':0}
        protect([one,two],counts)
        for _ in range(20): one.tool_function(); two.tool_function()
        with self.assertRaises(SystemExit): one.tool_function()
        self.assertEqual(len(executed),40)
        self.assertEqual(counts,{'tool_calls':40,'blocked_tool_calls':1})

    def test_failed_invocations_still_consume_limit(self):
        def fail(): raise ValueError('fixture failure')
        module=SimpleNamespace(tool_function=fail)
        counts={'tool_calls':0,'blocked_tool_calls':0}
        protect([module],counts,1)
        with self.assertRaises(ValueError): module.tool_function()
        with self.assertRaises(SystemExit): module.tool_function()
