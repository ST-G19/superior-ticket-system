"""Verify and bundle disposable load fixtures without copying credentials or logs from other directories."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from perf.run_01.load_audit import audit
from perf.run_01.load_replay import replay, run_folders
from scripts.reconcile_tickets import reconcile

FILES = ('manifest.json', 'plan.json', 'events.json', 'requests.jsonl', 'traffic.jsonl',
         'server.jsonl', 'snapshot.json', 'ledger.json', 'audit.json')
PRIVATE = {'password', 'password_file', 'login', 'cookie', 'authorization', 'access_token',
           'token', 'secret', 'phone', 'email', 'holder', 'holders', 'contact'}


def check_fields(value):
    if isinstance(value, dict):
        # Seat names such as A1 are the only names needed in these fixtures.
        if PRIVATE.intersection(k.lower() for k in value) or ('name' in value and not (
                'id' in value and re.fullmatch(r'A[0-9]+', str(value['name']))
                and set(value) <= {'id', 'status', 'name'})):
            raise ValueError('Personal or credential field in evidence')
        for item in value.values():
            check_fields(item)
    elif isinstance(value, list):
        for item in value:
            check_fields(item)


def read(folder, name):
    text = (folder / name).read_text(encoding='utf-8')
    if name.endswith('.jsonl'):
        return list(map(json.loads, text.splitlines()))
    return json.loads(text)


def recheck(folder):
    """Preserve old verdicts and recompute both checks for archived lab versions."""
    manifest = read(folder, 'manifest.json')
    manifest['scenario'] = read(folder, 'plan.json')['scenario']
    snapshot = read(folder, 'snapshot.json')
    recalculated = {
        'ledger.json': reconcile(manifest, read(folder, 'requests.jsonl'), snapshot),
        'audit.json': audit(manifest, read(folder, 'traffic.jsonl'), snapshot, manifest['scenario']),
    }
    for name, result in recalculated.items():
        target = folder / name
        target.rename(folder / ('original-' + name))
        target.write_text(json.dumps(result, indent=2), encoding='utf-8')


def bundle(root, out, *, regrade=False, count=None):
    folders = run_folders(root)
    if count is not None and len(folders) != count:
        raise ValueError(f'Expected {count} runs, got {len(folders)}')
    results, ids = [], set()
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for source in folders:
            if source.is_symlink() or not source.name.isidentifier():
                raise ValueError('Invalid run directory')
            folder = stage / 'runs' / source.name
            folder.mkdir(parents=True)
            for name in FILES + ('resources.json', 'retry.json'):
                path = source / name
                if name in ('resources.json', 'retry.json') and not path.exists():
                    continue
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f'Missing or linked evidence: {path}')
                (folder / name).write_bytes(path.read_bytes())
                check_fields(read(folder, name))
            key = read(folder, 'manifest.json')['run_id']
            if key in ids:
                raise ValueError('Repeated run ID across folders')
            ids.add(key)
            if regrade:
                recheck(folder)
            result = replay(folder)
            if regrade:
                for field in ('ledger', 'audit'):
                    old = read(folder, 'original-' + field + '.json')
                    result['prior_' + field] = old['status']
                    result[field + '_changed'] = old != read(folder, field + '.json')
            checkout = [r for r in read(folder, 'requests.jsonl') if r['operation'] == 'checkout']
            status = Counter(r['http_status'] for r in checkout)
            result.update(checkout_201=status[201], checkout_400=status[400],
                          checkout_no_reply=status[None], run_id=key)
            results.append(result)
        (stage / 'replay.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in results), encoding='utf-8')
        with (stage / 'summary.csv').open('w', newline='', encoding='utf-8') as stream:
            fields = list(dict.fromkeys(k for r in results for k in r))
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for result in results:
                writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v
                                 for k, v in result.items()})
        with ZipFile(out, 'x', compression=ZIP_DEFLATED) as archive:
            checksums = []
            for path in sorted(stage.rglob('*')):
                if path.is_file():
                    name = path.relative_to(stage).as_posix()
                    content = path.read_bytes()
                    archive.writestr(name, content)
                    checksums.append(f'{hashlib.sha256(content).hexdigest()}  {name}\n')
            archive.writestr('SHA256SUMS', ''.join(checksums))
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--count', type=int)
    parser.add_argument('--regrade', action='store_true', help='Retain original verdicts and issue a separate new grading')
    args = parser.parse_args()
    try:
        results = bundle(args.root, args.output, regrade=args.regrade, count=args.count)
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.error(str(error))
    print(len(results), 'verified runs', dict(Counter(r['ledger'] for r in results)))
