"""Run matching versions in separate disposable Compose projects on one host."""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory
import uuid
from zipfile import ZipFile

from perf.run_01 import load_lab
from perf.run_01.evidence import bundle
from perf.run_01.sustained import analyze

OLD = '499c57379a567c6be6a9e916a5f80b401bf09429'


def matrix():
    for seed, versions in [(26, 'ABC'), (42, 'BCA'), (73, 'CAB')]:
        for version in versions:
            for scenario, seconds, targets in [('flash',5,20), ('flash',10,100),
                                                ('flash',25,100), ('hot',5,20)]:
                yield 'sales', version, scenario, seconds, targets*5/seconds, targets, seed
            if version != 'B':
                for rate in (1, 4):
                    yield 'daily', version, 'normal', 180, rate, 20, seed
    for rate in (5,10,15,20,25,30,40,50):
        yield 'steps', 'C', 'show', 30, rate, 20, 26
    for version in ('C', 'D1', 'D2'):
        yield 'limits', version, 'flash', 10, 50, 100, 26
    for scenario in ('control','app','db'):
        yield 'recovery', 'C', scenario, 110, 2, 20, 26


def execute(root, jobs):
    if sp.check_output(['git','status','--porcelain']).strip():
        raise RuntimeError('Commit the tested source first')
    revision = sp.check_output(['git','rev-parse','HEAD'], text=True).strip()
    if sp.check_output(['docker','info','--format','{{.OSType}}'], text=True).strip() != 'linux':
        raise RuntimeError('Start Docker Desktop in Linux containers mode')
    if root.is_relative_to(Path.cwd()) and not root.is_relative_to(Path.cwd()/'artifacts'):
        raise ValueError('Keep lab credentials under ignored artifacts/ or outside the checkout')
    root.mkdir(parents=True)
    tag = 'st26lab' + uuid.uuid4().hex[:10]
    image = tag + ':local'
    os.environ.update(LOAD_OUT=root.as_posix(), LOAD_IMAGE=image,
                      LOAD_UID=f'{os.getuid()}:{os.getgid()}' if hasattr(os,'getuid') else '1000:1000')
    (root/'matrix.json').write_text(json.dumps(jobs, indent=2))
    with TemporaryDirectory() as tmp:
        archive = Path(tmp)/'old.zip'
        sp.run(['git','archive','--format=zip','-o',str(archive),OLD,'tickets','superior'], check=True)
        with ZipFile(archive) as z:
            z.extractall(tmp)
        sp.run(['docker','build','-t',image,'-f','Dockerfile.test','.'],check=True)
        active = set()
        def select(version):
            legacy = version in ('A','B')
            profile = 'old' if legacy else version.lower()
            load_lab.DC[load_lab.DC.index('-p')+1] = tag + profile
            os.environ.update(LOAD_LEGACY=str(int(legacy)), LOAD_REVISION=OLD if legacy else revision,
                              LOAD_SOURCE=Path(tmp if legacy else '.').resolve().as_posix(),
                              LOAD_CAP=version[1:] if version.startswith('D') else '0')
            return profile

        def dc(*args):
            sp.run([*load_lab.DC,*args],check=True,timeout=300)

        try:
            for group, version, scenario, seconds, rate, targets, seed in jobs:
                os.environ['LOAD_THREADS'] = '4' if group == 'limits' else '2'
                profile = select(version)
                first = profile not in active
                active.add(profile)
                dc('up','-d','--wait','db','driver')
                if first:
                    dc('exec','-T','driver','python','manage.py','reset_test_data','--check-only','--load-stopped')
                    dc('exec','-T','driver','python','manage.py','migrate','--noinput')
                dc('create','app','worker')
                name = f'{group}_{version}_{scenario}_{seconds}_{int(rate)}_{seed}'
                load_lab.trial(name,scenario,seconds,rate,'baseline' if version=='A' else 'batch',
                               100,targets,seed,60 if group=='daily' else 0)
                dc('stop','-t','3','app','worker')
            rows = bundle(root/'runs',root/'evidence.zip',count=len(jobs))
            print('Verified',len(rows),'runs')
            with ZipFile(root/'evidence.zip') as archive:
                (root/'summary.csv').write_bytes(archive.read('summary.csv'))
            columns = ['run','checkout_201','checkout_400','checkout_no_reply','http_429',
                       'checkout_p95_ms','show_p95_ms','completed','scheduled','ledger','audit']
            lines = ['# Superior Ticket 實驗結果', '',
                     '結帳 201 代表建單成功。400 需對照 audit 確認拒絕原因。429 是主動限制進場。時間單位為毫秒。', '',
                     '| ' + ' | '.join(columns) + ' |', '|' + '---|' * len(columns)]
            for row in rows:
                lines.append('| ' + ' | '.join(str(row[k]) if row[k] is not None else '—' for k in columns) + ' |')
            (root/'RESULTS.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
            if any(job[0]=='recovery' for job in jobs):
                def folder(scenario):
                    return root/'runs'/f'recovery_C_{scenario}_110_2_26'
                results = {s:analyze(folder('control'),folder(s)) for s in ('app','db')}
                (root/'recovery.json').write_text(json.dumps(results,indent=2))
        finally:
            for version in ('A','C','D1','D2'):
                if select(version) in active:
                    sp.run([*load_lab.DC,'down','-v'],timeout=90,check=False)
            sp.run(['docker','image','rm',image],check=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only',choices=['sales','daily','steps','limits','recovery'])
    parser.add_argument('--run',type=Path,help='New results directory. Otherwise preview only.')
    args = parser.parse_args()
    jobs = [j for j in matrix() if not args.only or j[0]==args.only]
    for job in jobs:
        print(job)
    if args.run:
        execute(args.run.resolve(), jobs)
