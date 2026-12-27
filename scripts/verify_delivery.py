"""Inside a networkless container, recheck our own archived Group 19 delivery."""
import hashlib
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import sys
from zipfile import ZipFile

if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError("Validation requires enabled assertions")
    package = Path(sys.argv[1])
    print(platform.platform(), platform.python_version(), 'SHA256', hashlib.sha256(package.read_bytes()).hexdigest())
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with ZipFile(package) as archive:
            archive.extractall(root)
        sys.path.insert(0, str(root))
        from perf.run_01.load_replay import replay, run_folders
        from perf.run_01.sustained import analyze
        import verify
        with ZipFile(root/'evidence.zip') as archive:
            archive.extractall(root)
        expected = {r['run']: r for r in map(json.loads,(root/'replay.jsonl').read_text().splitlines())}
        folders = run_folders(root/'runs')
        assert len(folders) == len(expected) == 62
        for folder in folders:
            result = json.loads(json.dumps(replay(folder)))
            assert all(expected[folder.name][k] == v for k,v in result.items()), folder.name
        for kind in ('app','db'):
            data = analyze(root/'runs/recovery_C_control_110_2_26', root/f'runs/recovery_C_{kind}_110_2_26')
            assert data == json.loads((root/'recovery.json').read_text())[kind]
        print('PASS: 62/62 replays and 2/2 recovery analyses reproduced.')
