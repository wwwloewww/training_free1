"""Independent extraction must obey the explicit meta-only eligibility rule."""
import unittest
from experiments.round1_hyperagents.stage1b_audit import explicit_meta_attribution


class ExtractionTests(unittest.TestCase):
    def test_shared_directory_helper_does_not_qualify_without_meta_side_change(self):
        def code(value):return (value.encode(),0o644)
        base={'task_agent.py':code('x=1\n'),'meta_agent.py':code('import utils.helper\n'),
              'utils/helper.py':code('x=1\n')}
        candidate={**base,'utils/helper.py':code('x=2\n')}
        result=explicit_meta_attribution(base,candidate)
        self.assertEqual(result['groups']['shared_runtime'],['utils/helper.py'])
        self.assertFalse(result['eligible_explicit_meta_change'])
        self.assertTrue(explicit_meta_attribution(base,{**candidate,'meta_agent.py':code('import utils.helper\nx=2\n')})['eligible_explicit_meta_change'])


if __name__=='__main__':unittest.main()
