"""Continuous measured feedback. No code rewriting, threshold changes or adoption."""
import copy
import datetime as dt
import re

from radar import SLUG


def gap_weight(previous, profile, pillar):
    value = previous.get('profiles', {}).get(profile, {}).get(pillar, {}).get('gap_streak', 0)
    return min(5, max(0, value)) if type(value) is int else 0


def evolve(run_id, coverage, measurements, previous=None, now=None):
    """Advance once per saved collection; keep product/front state isolated."""
    previous = previous or {}
    if not isinstance(run_id, str) or not re.fullmatch(r'[0-9]{1,30}', run_id):
        raise ValueError('Invalid evolution collection identity')
    if previous.get('run_id') == run_id:
        return {}
    now = now or dt.datetime.now(dt.timezone.utc)
    profiles, files = {}, {}
    stagnant = 0
    for profile, value in coverage.items():
        if not SLUG.fullmatch(profile): raise ValueError('Invalid evolution profile')
        fronts, actions = {}, []
        for p in value['pillars']:
            pid = p['id']
            if not SLUG.fullmatch(pid): raise ValueError('Invalid evolution pillar')
            old = previous.get('profiles', {}).get(profile, {}).get(pid, {})
            streak = min(1000, gap_weight_raw(old) + 1) if not p['screened_ideas'] else 0
            stagnant += int(streak >= 3)
            fronts[pid] = {'gap_streak':streak, 'sources':p['sources_routed'],
                           'screened_ideas':p['screened_ideas']}
            actions.append({'profile':profile, 'pillar':pid, 'gap_streak':streak,
                'action':'change_evidence_strategy' if streak >= 3 else
                         'collect_implementation_evidence' if streak else 'compare_consumer_baseline',
                'priority':min(5,streak), 'automatic_adjustment':'context_priority_only',
                'benefit_verified':False})
        profiles[profile] = fronts
        files['data/profiles/'+profile+'/research-evolution.json'] = {
            'schema_version':1, 'profile':profile, 'run_id':run_id,
            'actions':sorted(actions,key=lambda a:(-a['priority'],a['pillar'])),
            'observed_at':now.isoformat(), 'scope':'single_product'}
    summary = {'run_id':run_id, 'observed_at':now.isoformat(),
        'pillars_with_screened_ideas':measurements.get('pillars_with_screened_ideas',0),
        'new_contexts_per_100_core_requests':measurements.get('new_contexts_per_100_core_requests'),
        'stagnant_fronts':stagnant}
    history = copy.deepcopy(previous.get('history',[]))[-31:] + [summary]
    prior = history[-2] if len(history)>1 else None
    files['data/research-evolution.json'] = {'schema_version':1,'run_id':run_id,
        'observed_at':now.isoformat(),'profiles':profiles,'history':history,
        'coverage_delta':summary['pillars_with_screened_ideas']-prior['pillars_with_screened_ideas'] if prior else None,
        'stagnant_fronts':stagnant, 'evidence':'saved_collections_only_not_watchdog_invocations',
        'effect_causally_verified':False, 'automatic_code_changes':False,
        'automatic_threshold_changes':False,'product_benefit_verified':False}
    return files


def gap_weight_raw(value):
    count = value.get('gap_streak',0)
    return max(0,count) if type(count) is int else 0
