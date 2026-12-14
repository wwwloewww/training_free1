"""Trusted offline unit runner; full failures remain in private OSS evidence."""
from pathlib import Path
import json
import os
import sys
import time
import unittest


def main():
    if sys.platform!='linux':raise RuntimeError('Nebula Linux only')
    sys.path[:0]=['/code','/code/patched']
    os.environ['PYTHONPATH']='/code:/code/patched'
    from .test_contracts import suite
    from .test_native import NativeContracts
    from .test_ladder import LadderContracts
    from .test_rev7 import Rev7Contracts
    from .test_rev8 import Rev8Contracts
    records=[]
    class Result(unittest.TextTestResult):
        def startTest(self,test):self.started=time.monotonic();super().startTest(test)
        def addSuccess(self,test):
            super().addSuccess(test);records.append({'test':test.id(),'passed':True,'seconds':round(time.monotonic()-self.started,6)})
        def addFailure(self,test,error):
            super().addFailure(test,error);records.append({'test':test.id(),'passed':False,'kind':'failure'})
        def addError(self,test,error):
            super().addError(test,error);records.append({'test':test.id(),'passed':False,'kind':'error'})
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.TestSuite([suite(),unittest.defaultTestLoader.loadTestsFromTestCase(NativeContracts),unittest.defaultTestLoader.loadTestsFromTestCase(LadderContracts),unittest.defaultTestLoader.loadTestsFromTestCase(Rev7Contracts),unittest.defaultTestLoader.loadTestsFromTestCase(Rev8Contracts)]))
    imo=[r for r in records if '.test_imo_' in r['test']]
    report={'tests':records,'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
            'rev8_contracts_passed':sum(r['passed'] for r in records if '.test_rev8_' in r['test']), 'rev7_contracts_passed':sum(r['passed'] for r in records if '.test_rev7_' in r['test']), 'ladder_contracts_passed':sum(r['passed'] for r in records if '.test_ladder_' in r['test']), 'native_contracts_passed':sum(r['passed'] for r in records if '.test_native_' in r['test']), 'codec_contracts_passed':sum(r['passed'] for r in records if '.test_codec_' in r['test']),'pid_contracts_passed':sum(r['passed'] for r in records if '.test_pid_' in r['test']),'imo_contracts':imo,'imo_contracts_passed':sum(r['passed'] for r in imo),'passed':result.wasSuccessful(),
            'model_api_calls':0,'api_tokens':0,'synthetic_usage_is_not_real_token_usage':True}
    Path('/output/unit_tests_2b.new.json').write_text(json.dumps(report,indent=2)+'\n')
    return 0 if result.wasSuccessful() and len(imo)==9 else 1


if __name__=='__main__':raise SystemExit(main())
