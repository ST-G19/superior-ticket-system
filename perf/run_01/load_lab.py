"""Host coordinator. Only touches services belonging to the isolated lab project."""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp
import time

DC = ['docker', 'compose', '--env-file', '/dev/null', '-p', 'st26lab', '-f', str(Path(__file__).with_name('compose.load.yaml'))]
ROOT = Path(os.environ['LOAD_OUT']).resolve()


def compose(*args):
    return sp.check_output([*DC, *args], text=True, timeout=15, stderr=sp.STDOUT).strip()


def trial(name, scenario, seconds, rate, variant, seats, targets, seed):
    if not name.isidentifier() or not 1 <= seconds <= 110 or not 0 < rate <= 50:
        raise ValueError('Check name, rate and duration')
    begin = time.monotonic()
    folder = ROOT/'runs'/name
    folder.mkdir(parents=True)
    plan = dict(scenario=scenario, seconds=seconds, rate=rate, variant=variant,
                seats=seats, targets=targets, seed=seed)
    (folder/'plan.json').write_text(json.dumps(plan))
    print(name, plan, flush=True)
    compose('stop', '-t', '3', 'app', 'worker')
    (ROOT/'server.jsonl').write_text('')
    (ROOT/'variant').write_text(variant)
    marker = ROOT/'restore-worker'
    marker.unlink(missing_ok=True)
    reset = compose('exec', '-T', 'driver', 'python', 'manage.py', 'reset_test_data',
                    '--users', '500', '--shows', '3', '--seats', str(seats), '--load-stopped')
    source = reset.splitlines()[-1]
    compose('start', 'app', *([] if scenario in ('worker', 'expiry') else ['worker']))
    proc = sp.Popen([*DC, 'exec', '-T', 'driver', 'python', '-m', 'perf.run_01.load_trial',
                     'artifacts/runs/'+name, source])
    events = {}
    restore = None
    try:
        while proc.poll() is None:
            if time.monotonic() - begin > 158:
                compose('stop', '-t', '2', 'app', 'driver', 'worker')
                raise TimeoutError(name)
            time.sleep(.05)
            start = folder/'start'
            if not start.exists() or not start.stat().st_size:
                continue
            t0 = float(start.read_text())
            offset = time.time() - t0
            if scenario in ('app', 'db') and offset >= 8 and not events:
                events['stop_command'] = offset
                restore = scenario
                compose('stop', '-t', '2', scenario)
                events['stopped'] = time.time() - t0
            if scenario == 'worker' and marker.exists() and not events:
                restore = 'worker'
            if restore and (restore == 'worker' or offset >= 15):
                events['restore_command'] = offset
                compose('start', restore)
                events['started'] = time.time() - t0
                restore = None
        if proc.returncode:
            raise RuntimeError(f'{name} failed')
    finally:
        if restore:
            compose('start', restore)
        events['wall_seconds'] = time.monotonic() - begin
        (folder/'events.json').write_text(json.dumps(events, indent=2))
        print(events, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('scenario', choices='normal flash hot show control app db overload worker expiry races'.split())
    parser.add_argument('seconds', type=int)
    parser.add_argument('rate', type=float)
    parser.add_argument('variant', choices=['baseline','batch'])
    parser.add_argument('--seats', type=int, default=100)
    parser.add_argument('--targets', type=int, default=20)
    parser.add_argument('--seed', type=int, default=26)
    trial(**vars(parser.parse_args()))
