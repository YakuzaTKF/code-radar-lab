"""Data-only trial evaluators in a bounded child process. Never executes mined code."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def evaluate(case):
    if not isinstance(case, dict) or case.get('kind') not in ('durable-delivery', 'bounded-work', 'schema-contract'):
        raise ValueError('Unsupported trial protocol')
    observations = case.get('observations')
    if not isinstance(observations, list) or not 1 <= len(observations) <= 10000:
        raise ValueError('Invalid trial observations')
    kind = case['kind']
    if kind == 'durable-delivery':
        expected = case.get('expected_ids')
        if not isinstance(expected, list) or not expected or not all(isinstance(x, str) for x in expected):
            raise ValueError('Invalid expected deliveries')
        if not all(isinstance(x, str) for x in observations):
            raise ValueError('Invalid delivery trace')
        missing = len(set(expected)-set(observations))
        unexpected = len(set(observations)-set(expected))
        duplicates = len(observations)-len(set(observations))
        metrics = {'lost': missing, 'duplicates': duplicates, 'unexpected': unexpected}
        passed = not (missing or unexpected or duplicates)
    elif kind == 'bounded-work':
        ceiling = case.get('ceiling')
        if type(ceiling) is not int or not 1 <= ceiling <= 100000:
            raise ValueError('Invalid work ceiling')
        if not all(type(x) is int and x >= 0 for x in observations):
            raise ValueError('Invalid work trace')
        metrics = {'peak_inflight': max(observations), 'ceiling': ceiling}
        passed = max(observations) <= ceiling and observations[-1] == 0
    else:
        if not all(isinstance(x, dict) and type(x.get('expected_valid')) is bool and
                   type(x.get('actual_valid')) is bool for x in observations):
            raise ValueError('Invalid contract observations')
        metrics = {'mismatches': sum(x['expected_valid'] != x['actual_valid'] for x in observations)}
        passed = not metrics['mismatches']
    return {'protocol': kind, 'passed': passed, 'metrics': metrics,
            'method': 'provided_trace_evaluation', 'source_execution': False,
            'semantic_quality_verified': False, 'benefit_verified': False}


def run_isolated(case):
    raw = json.dumps(case, allow_nan=False)
    if len(raw.encode()) > 100000:
        raise ValueError('Trial input limit exceeded')
    # Execute only this first-party evaluator with JSON data, no shell, inherited
    # credentials, package imports, remote code or user-selected program path.
    process = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--worker'],
        input=raw, text=True, capture_output=True, timeout=5, env={}, cwd='/tmp', check=False)
    if process.returncode or len(process.stdout) > 10000:
        raise ValueError('Trial worker failed')
    return json.loads(process.stdout)


def self_check():
    good = {'kind': 'durable-delivery', 'expected_ids': ['a', 'b'], 'observations': ['a', 'b']}
    bad = {**good, 'observations': ['a', 'a']}
    work = {'kind': 'bounded-work', 'ceiling': 2, 'observations': [0, 1, 2, 1, 0]}
    contract = {'kind': 'schema-contract', 'observations': [{'expected_valid': False, 'actual_valid': False}]}
    assert run_isolated(good)['passed']
    assert not run_isolated(bad)['passed']
    assert run_isolated(work)['passed']
    assert run_isolated(contract)['passed']
    return {'fixture_checks': 4, 'passed': True, 'source_benefit_verified': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', action='store_true')
    args = parser.parse_args()
    if args.worker:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
        resource.setrlimit(resource.RLIMIT_AS, (128*1024*1024, 128*1024*1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        raw = sys.stdin.read(100001)
        if len(raw.encode()) > 100000:
            raise ValueError('Trial input limit exceeded')
        print(json.dumps(evaluate(json.loads(raw)), allow_nan=False))
    else:
        print(json.dumps(self_check()))


if __name__ == '__main__':
    main()
