"""Generate reproducible paired trials for the isolated st26lab Compose project."""
import argparse


def plans():
    for i, seed in enumerate((26, 42, 73), 1):
        variants = ('baseline', 'batch') if i % 2 else ('batch', 'baseline')
        for variant in variants:
            yield dict(name=f'sale_{i}_{variant}', scenario='flash', seconds=5, rate=20,
                       variant=variant, seats=100, targets=20, seed=seed)
        for seconds in (10, 25):
            yield dict(name=f'large_{i}_{seconds}', scenario='flash', seconds=seconds,
                       rate=500 / seconds, variant='batch', seats=100, targets=100, seed=seed)
        for rate in (1, 4):
            for variant in variants:
                yield dict(name=f'normal_{i}_{rate}_{variant}', scenario='normal', seconds=180,
                           warmup=60, rate=rate, variant=variant, seats=100, targets=20, seed=seed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true', help='Run on the already prepared disposable Compose lab')
    parser.add_argument('--only', choices=['normal', 'flash'])
    args = parser.parse_args()
    for plan in plans():
        if args.only and plan['scenario'] != args.only:
            continue
        print(plan, flush=True)
        if args.run:
            from perf.run_01.load_lab import trial
            trial(**plan)
