"""Bind reported task measurements; never turn reports into independent proof."""
import re


def validate_trial(trial, consumer):
    if not isinstance(trial,dict):raise ValueError('Invalid trial')
    if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',trial.get('pair_id',''))
            or trial.get('arm') not in {'baseline','assisted'}
            or not re.fullmatch(r'[a-f0-9]{40}',trial.get('input_commit',''))
            or not all(re.fullmatch(r'[a-f0-9]{64}',trial.get(k,'')) for k in ('input_digest','checks_digest'))
            or type(trial.get('passed')) is not bool
            or type(trial.get('elapsed_ms')) is not int or not 0<=trial['elapsed_ms']<=10**9
            or (trial.get('tokens') is not None and (type(trial['tokens']) is not int or not 0<=trial['tokens']<=10**9))
            or not re.fullmatch(re.escape('https://github.com/'+consumer+'/actions/runs/')+r'[1-9][0-9]*',trial.get('run_url',''))):
        raise ValueError('Invalid bound trial')
    result = {k:trial.get(k) for k in ('pair_id','arm','input_commit','input_digest','checks_digest','passed','elapsed_ms','tokens','run_url')}
    if 'verification' in trial:
        from radar import safe_source_path
        proof = trial['verification']
        if (not isinstance(proof, dict) or set(proof) != {'execution_commit', 'run_attempt', 'checks_path', 'input_path', 'job_name', 'step_name'}
                or not re.fullmatch(r'[a-f0-9]{40}', proof.get('execution_commit', ''))
                or type(proof.get('run_attempt')) is not int or not 1 <= proof['run_attempt'] <= 100
                or not re.fullmatch(r'\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml', proof.get('checks_path', ''))
                or not all(isinstance(proof.get(k), str) and 1 <= len(proof[k]) <= 120 for k in ('input_path', 'job_name', 'step_name'))):
            raise ValueError('Invalid execution verification binding')
        safe_source_path(proof['input_path'])
        result['verification'] = dict(proof)
    return result


def paired_trials(index,feedback):
    groups={};invalid=0
    for event in feedback.get('events',[]):
        if event.get('profile')!=index['profile'] or 'trial' not in event:continue
        if event.get('pillar') not in index['pillars']:
            invalid+=1;continue
        try:trial=validate_trial(event['trial'],index['consumer_repository'])
        except (TypeError,ValueError,KeyError):invalid+=1;continue
        key=(event.get('pillar'),trial['pair_id'])
        groups.setdefault(key,[]).append(trial)
    pairs=[];unpaired=0
    for (pillar,identity),rows in groups.items():
        baseline=[r for r in rows if r['arm']=='baseline'];assisted=[r for r in rows if r['arm']=='assisted']
        if len(baseline)!=1 or len(assisted)!=1:unpaired+=1;continue
        a,b=baseline[0],assisted[0]
        if (any(a[k]!=b[k] for k in ('input_commit','input_digest','checks_digest')) or a['run_url']==b['run_url']):
            invalid+=1;continue
        pairs.append({'pair_id':identity,'pillar':pillar,'latency_delta_ms':b['elapsed_ms']-a['elapsed_ms'],
            'token_delta':b['tokens']-a['tokens'] if a['tokens'] is not None and b['tokens'] is not None else None,
            'regression':a['passed'] and not b['passed'],'new_pass':not a['passed'] and b['passed'],
            'baseline_run':a['run_url'],'assisted_run':b['run_url']})
    return {'schema_version':1,'profile':index['profile'],'pairs':pairs,'pair_count':len(pairs),
        'unpaired_groups':unpaired,'invalid_groups_or_events':invalid,
        'status':'reported_pairs_available' if pairs else 'no_real_paired_task_measurements',
        'method':'schema_bound_agent_reports_execution_and_causality_not_independently_verified',
        'product_benefit_verified':False,'causal_benefit_verified':False}
