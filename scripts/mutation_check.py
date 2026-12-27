"""Run targeted mutations only in disposable copies, against pytest's test database."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

CASES = {
    'limit': ('used+len(seats)>2', 'used+len(seats)>3'),
    'refund': ('order.refund_amount=order.total', 'order.refund_amount=Decimal("1")'),
    'hold': ('timedelta(minutes=15)', 'timedelta(minutes=30)'),
    'retry': ('if existing.checkout_fingerprint != fingerprint:', 'if False:'),
    'release': ('Claim.objects.filter(order_id__in=ids).delete()', 'pass'),
}
ROOT = Path(__file__).resolve().parents[1]


def run():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for directory in ('tickets', 'superior', 'tests', 'templates', 'locale', 'static'):
            shutil.copytree(ROOT/directory, root/directory, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT/'pytest.ini', root)
        src = root/'tickets/services.py'
        clean = src.read_text(encoding='utf8')
        report = {}
        for label, pair in [('control', None), *CASES.items()]:
            if pair and clean.count(pair[0]) != 1:
                raise ValueError(f'Check mutation target: {label}')
            src.write_text(clean.replace(*pair) if pair else clean, encoding='utf8')
            xml = root/f'{label}.xml'
            proc = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '--tb=short',
                                   '--junitxml', str(xml), 'tests/test_booking.py',
                                   'tests/test_checkout_retry.py', 'tests/test_api_v1.py'],
                                  cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors='replace', timeout=180,
                                  env=dict(os.environ, DJANGO_SETTINGS_MODULE='superior.settings'))
            if not xml.exists() or proc.returncode not in (0, 1):
                raise RuntimeError(proc.stdout[-2000:])
            tests = ElementTree.parse(xml).findall('.//testcase')
            failed = [t.get('name') for t in tests if t.find('failure') is not None]
            if (not tests or any(t.find('error') is not None or t.find('skipped') is not None for t in tests)
                    or (not pair and failed) or (pair and len(tests) != report['control']['tests'])):
                raise RuntimeError(proc.stdout[-2000:])
            report[label] = dict(tests=len(tests), failed=failed)
        report['detected'] = sum(bool(report[k]['failed']) for k in CASES)
        report['total'] = len(CASES)
        print(json.dumps(report, indent=2))
        return report['detected'] == len(CASES)


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
