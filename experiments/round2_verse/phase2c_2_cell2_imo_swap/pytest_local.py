"""Isolated test runner. Optional offline dependency directory is not sent to the worker."""
import sys,os
if __name__=='__main__':
    if os.getenv('SWAP_TEST_SITE'):sys.path.append(os.path.abspath(os.environ['SWAP_TEST_SITE']))
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'
    import pytest
    sys.exit(pytest.main(['-p','no:cacheprovider','--tb=short','--assert=plain','-q',sys.argv[1]]))
