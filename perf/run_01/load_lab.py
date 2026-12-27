"""Host coordinator. Only touches services belonging to the isolated lab project."""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp
import time


def host_sample():
    # Linux host counters, including unrelated processes. Compute CPU use from successive deltas.
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
        if not ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, (idle, kernel, user))):
            raise OSError('GetSystemTimes failed')
        def ticks(x):
            return (x.dwHighDateTime << 32) + x.dwLowDateTime
        stats = (ctypes.c_ulonglong * 8)()
        stats[0] = ctypes.sizeof(stats)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stats)):
            raise OSError('GlobalMemoryStatusEx failed')
        return dict(cpu_total=ticks(kernel)+ticks(user), cpu_idle=ticks(idle), available_kib=stats[2]//1024)
    fields = Path('/proc/stat').read_text().splitlines()[0].split()[1:9]
    cpu = list(map(int, fields))
    memory = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    return dict(cpu_total=sum(cpu), cpu_idle=cpu[3]+cpu[4],
                available_kib=int(memory['MemAvailable'].split()[0]))

DC = ['docker', 'compose', '--env-file', os.devnull, '-p', 'st26lab', '-f', str(Path(__file__).with_name('compose.load.yaml'))]



def compose(*args):
    return sp.check_output([*DC, *args], text=True, timeout=15, stderr=sp.STDOUT).strip()


def trial(name, scenario, seconds, rate, variant, seats, targets, seed, warmup=0):
    root = Path(os.environ['LOAD_OUT']).resolve()
    if warmup and (scenario != 'normal' or warmup != 60 or seconds != 180 or rate not in (1, 4)):
        raise ValueError('Extended normal runs require 60 s warmup, 180 s measurement, 1 or 4 starts/s')
    if not name.isidentifier() or not 1 <= seconds <= (180 if warmup else 110) or not 0 < rate <= 50:
        raise ValueError('Check name, rate and duration')
    begin = time.monotonic()
    folder = root/'runs'/name
    folder.mkdir(parents=True)
    plan = dict(scenario=scenario, seconds=seconds, rate=rate, variant=variant,
                seats=seats, targets=targets, seed=seed, warmup=warmup,
                threads=int(os.getenv('LOAD_THREADS','2')), revision=os.getenv('LOAD_REVISION'), cap=int(os.getenv('LOAD_CAP', '0')),
                keyed=os.getenv('LOAD_LEGACY', '0') != '1',
                wall_limit_s=360 if warmup else 180, drain_deadline_s=300 if warmup else 135)
    (folder/'plan.json').write_text(json.dumps(plan))
    print(name, plan, flush=True)
    compose('stop', '-t', '3', 'app', 'worker')
    (root/'server.jsonl').write_text('')
    (root/'variant').write_text(variant)
    marker = root/'restore-worker'
    marker.unlink(missing_ok=True)
    reset = compose('exec', '-T', 'driver', 'python', 'manage.py', 'reset_test_data',
                    '--users', '500', '--shows', '3', '--seats', str(seats), '--load-stopped')
    source = reset.splitlines()[-1]
    compose('start', 'app', *([] if scenario in ('worker', 'expiry') else ['worker']))
    proc = sp.Popen([*DC, 'exec', '-T', 'driver', 'python', '-m', 'perf.run_01.load_trial',
                     'artifacts/runs/'+name, source])
    events = {}
    restore = None
    samples = []
    try:
        while proc.poll() is None:
            if time.monotonic() - begin > plan['wall_limit_s'] - 22:
                compose('stop', '-t', '2', 'app', 'driver', 'worker')
                raise TimeoutError(name)
            time.sleep(.05)
            elapsed = time.monotonic() - begin
            if not samples or elapsed - samples[-1]['s'] >= 1:
                try:
                    samples.append(dict(s=elapsed, **host_sample()))
                except (KeyError, ValueError, IndexError, OSError):
                    samples.append(dict(s=elapsed, unavailable=True))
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
        (folder/'resources.json').write_text(json.dumps(samples))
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
    parser.add_argument('--warmup', type=int, default=0)
    trial(**vars(parser.parse_args()))
