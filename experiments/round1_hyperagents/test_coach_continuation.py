"""Only synthetic controller code runs here; actual agents stay on Native CPU."""
import json
import unittest
from experiments.round1_hyperagents.coach_continuation import body_sha,first_response,restored_function,original_system_prompt


class CoachContinuationTests(unittest.TestCase):
    def test_exact_failed_body_and_legacy_history_are_restored_once(self):
        body={'model':'coach_qwen','messages':[{'role':'user','content':'fixture','text':'fixture'}],
              'max_tokens':16384,'temperature':0}
        sent=[];later=[]
        def send(request):
            sent.append(json.loads(json.dumps(request)))
            return {'choices':[{'message':{'content':'finished'}}]}
        fn=first_response(body,body_sha(body),lambda *a,**k:later.append((a,k)),send)
        answer,history,_=fn(msg='do not send this',msg_history=[])
        self.assertEqual(sent,[body]);self.assertEqual(answer,'finished')
        self.assertEqual(history,[{'role':'user','content':'fixture','text':'fixture'},
                                  {'role':'assistant','content':'finished','text':'finished'}])
        fn(msg='next',msg_history=history)
        self.assertEqual(len(sent),1);self.assertEqual(len(later),1)
        with self.assertRaises(AssertionError):first_response(body,'wrong',lambda:None,send)

    def test_original_tool_prompt_order_survives_a_different_filesystem_order(self):
        original="tools in original order\n\n"
        body={'messages':[{'role':'user','content':original+"Modify any part of the codebase at `/workspace`."}]}
        self.assertEqual(original_system_prompt(body),original)
        source='def chat_with_agent():\n    system_msg="different regenerated order"\n    num_tool_calls=0\n    return get_response_from_llm(system_msg,num_tool_calls)\n'
        calls=[]
        fn=restored_function(source,{},37,lambda *args:calls.append(args),system_prompt=original_system_prompt(body))
        fn();self.assertEqual(calls,[(original,37)])
        with self.assertRaises(AssertionError):original_system_prompt({'messages':[{'role':'user','content':'unexpected'}]})

    def test_actual_loop_local_counter_is_restored_and_other_behavior_retained(self):
        source='''def chat_with_agent():
    num_tool_calls=0
    values=[]
    while num_tool_calls<40:
        values.append(get_response_from_llm(num_tool_calls))
        num_tool_calls+=1
    return values
'''
        calls=[]
        fn=restored_function(source,{},37,lambda n:calls.append(n) or n)
        self.assertEqual(fn(),[37,38,39]);self.assertEqual(calls,[37,38,39])
        with self.assertRaises(AssertionError):restored_function(source.replace('num_tool_calls=0','num_tool_calls=2'),{},37,lambda:None)


if __name__=='__main__':unittest.main()
