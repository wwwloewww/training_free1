"""Executed only inside the offline Linux test container."""
from pathlib import Path
import json
import os
import sys
import time
import unittest

assert sys.platform=='linux'
sys.path[:0]=['/code','/code/patched']
os.environ['PYTHONPATH']='/code:/code/patched'
import test_contract

class Evidence(unittest.TextTestResult):
    def startTest(self,test):
        self.started=time.monotonic();super().startTest(test)
    def addSuccess(self,test):
        super().addSuccess(test);records.append({'test':test.id(),'passed':True,'seconds':round(time.monotonic()-self.started,6)})
    def addFailure(self,test,err):
        super().addFailure(test,err);records.append({'test':test.id(),'passed':False,'kind':'failure'})
    def addError(self,test,err):
        super().addError(test,err);records.append({'test':test.id(),'passed':False,'kind':'error'})
records=[]
result=unittest.TextTestRunner(verbosity=2,resultclass=Evidence).run(unittest.defaultTestLoader.loadTestsFromModule(test_contract))
Path('/output/unit_tests.json').write_text(json.dumps({'tests':records,'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'passed':result.wasSuccessful(),'model_api_calls':0,'api_tokens':0,'synthetic_usage_is_not_real_token_usage':True},indent=2)+'\n')
raise SystemExit(0 if result.wasSuccessful() else 1)
