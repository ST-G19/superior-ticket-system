"""The local app must not inherit unrelated tools' DEBUG settings."""
import os
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent

def debug_setting(value=None):
    env=dict(os.environ,DEBUG='release')
    if value is None: env.pop('SUPERIOR_DEBUG',None)
    else: env['SUPERIOR_DEBUG']=value
    return subprocess.check_output([sys.executable,'-c','from superior.settings import DEBUG; print(DEBUG)'],cwd=ROOT,env=env,text=True).strip()

def test_local_configuration_ignores_unrelated_debug_environment():
    assert debug_setting()=='True'

def test_explicit_app_debug_can_be_disabled():
    assert debug_setting('0')=='False'
