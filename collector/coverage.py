"""Bounded research coverage. Counts describe evidence, never product adoption."""
from collections import deque
import copy
import datetime as dt
import re


def fair_order(names, memberships, profile_ids, rotation=0):
    """Interleave profile queues and unknown sources without losing age order within a queue."""
    names = list(dict.fromkeys(names))
    ids = list(profile_ids)
    if not ids:
        return names
    offset = rotation % len(ids)
    ids = ids[offset:] + ids[:offset]
    groups = [deque(n for n in names if p in memberships.get(n, ())) for p in ids]
    groups.append(deque(n for n in names if not set(ids).intersection(memberships.get(n, ()))))
    selected, seen = [], set()
    while any(groups):
        for group in groups:
            while group and group[0] in seen:
                group.popleft()
            if group:
                name = group.popleft()
                seen.add(name)
                selected.append(name)
    return selected


def evidence_paths(records, mechanisms, limit=24):
    """Take turns across pillars and mechanisms instead of exhausting the first pillar."""
    groups = [deque(p['suggested_paths']) for r in records for p in r.get('matched_pillars', [])]
    groups += [deque(m['paths']) for m in mechanisms]
    selected, seen = [], set()
    while any(groups) and len(selected) < limit:
        for group in groups:
            while group and group[0] in seen:
                group.popleft()
            if group and len(selected) < limit:
                path = group.popleft()
                seen.add(path)
                selected.append(path)
    return selected


def coverage_summary(profiles, routes, ideas, review=None):
    result = {}
    for profile in profiles:
        identity = profile['id']
        cards = ideas.get(identity, {}).get('ideas', [])
        pillars = []
        for pillar in profile.get('pillars', []):
            pid = pillar['id']
            sources = {r['source'] for r in routes.get(identity, [])
                       if any(p['id'] == pid for p in r.get('matched_pillars', []))}
            screened = [c for c in cards if pid in c['project_pillars']
                        and c.get('semantic_review', {}).get('status') == 'relevance_screened']
            quarantined = [c for c in (review or {}).get('quarantined', [])
                           if c.get('profile') == identity and pid in c.get('project_pillars', [])]
            pillars.append({'id': pid, 'sources_routed': len(sources),
                            'screened_ideas': len(screened), 'quarantined_ideas': len(quarantined),
                            'status': 'screened_evidence' if screened else
                                      'evidence_required' if sources else 'discovery_required',
                            'benefit_verified': False})
        result[identity] = {'pillars': pillars, 'screening_available': (review or {}).get('status') == 'available',
                            'consumer_baseline_compared': False, 'product_improvement_verified': False,
                            'scope': 'current_collection_not_complete_architecture_audit'}
    return result


def comparison_queue(profiles, ideas, baseline_document, now=None):
    """Prepare comparisons against exact consumer identities; do not qualify their behavior."""
    now = now or dt.datetime.now(dt.timezone.utc)
    baselines = {b.get('profile'): b for b in baseline_document.get('baselines', [])}
    queue = []
    for profile in profiles:
        baseline = baselines.get(profile['id'], {})
        current = False
        try:
            age = (now - dt.datetime.fromisoformat(baseline['observed_at'].replace('Z', '+00:00'))).total_seconds()
            current = (baseline.get('repository') == profile.get('target_repository')
                       and bool(re.fullmatch(r'[0-9a-f]{40}', baseline.get('commit', '')))
                       and 0 <= age <= 7 * 86400)
        except (KeyError, TypeError, ValueError):
            pass
        for card in ideas.get(profile['id'], {}).get('shortlist', []):
            if card.get('semantic_review', {}).get('status') != 'relevance_screened':
                continue
            queue.append({'profile': profile['id'], 'idea_id': card['id'],
                'source': card['source'], 'source_commit': card['commit'],
                'consumer_commit': baseline['commit'] if current else None,
                'status': 'consumer_review_required' if current else 'consumer_identity_refresh_required',
                'acceptance': card['acceptance'], 'experiment': card['experiment'],
                'required_checks': ['current_implementation', 'smaller_alternative', 'license_and_compatibility',
                                    'baseline_measurement', 'candidate_measurement', 'counterevidence', 'recovery'],
                'source_execution_authorized': False, 'consumer_code_compared': False,
                'benefit_verified': False, 'integration_approved': False})
    return {'schema_version': 1, 'items': queue, 'executed': False,
            'purpose': 'Comparisons prepared for qualified review; no source execution or adoption.'}


def partition_outputs(profiles, routes, ideas, review, comparisons, snapshots):
    """Separate each consumer and pillar; share only exact archived-source references."""
    outputs = {}
    archives = {s['source']: s.get('archive_path') for s in snapshots}
    workspaces = []
    for profile in profiles:
        identity = profile['id']
        prefix = 'data/profiles/' + identity + '/'
        fronts = []
        for pillar in profile.get('pillars', []):
            pid = pillar['id']
            path = prefix + 'pillars/' + pid + '.json'
            sources = []
            for record in routes.get(identity, []):
                match = next((m for m in record.get('matched_pillars', []) if m['id'] == pid), None)
                if match:
                    sources.append({'source': record['source'], 'commit': record['commit'],
                                    'status': record['status'], 'suggested_paths': match['suggested_paths'],
                                    'archive_path': archives.get(record['source']),
                                    'content_verified': False})
            def scoped(card):
                value = copy.deepcopy(card)
                value.pop('profile', None)
                value['project_pillars'] = [pid]
                value['why_this_project'] = [pillar['goal']]
                value['acceptance'] = [pillar['acceptance']]
                scores = value.get('semantic_review', {}).get('scores', {})
                if 'pillar_need_similarity' in scores:
                    scores['pillar_need_similarity'] = {pid: scores['pillar_need_similarity'][pid]}
                if 'joint_passage_counts' in scores:
                    scores['joint_passage_counts'] = {pid: scores['joint_passage_counts'][pid]}
                return value
            screened = [scoped(c) for c in ideas.get(identity, {}).get('ideas', [])
                        if pid in c['project_pillars']
                        and c.get('semantic_review', {}).get('status') == 'relevance_screened']
            quarantined = [scoped(c) for c in (review or {}).get('quarantined', [])
                           if c.get('profile') == identity and pid in c.get('project_pillars', [])]
            ids = {c['id'] for c in screened}
            queue = [copy.deepcopy(c) for c in comparisons.get('items', [])
                     if c['profile'] == identity and c['idea_id'] in ids]
            outputs[path] = {'schema_version': 1, 'profile': identity, 'pillar': pid,
                'goal': pillar['goal'], 'acceptance': pillar['acceptance'],
                'scope': 'single_profile_single_pillar', 'sources': sources,
                'screened_ideas': screened, 'quarantined_ideas': quarantined,
                'relevance_rejections': [copy.deepcopy(c) for c in (review or {}).get('pillar_rejections', [])
                                         if c['profile'] == identity and c['pillar'] == pid],
                'comparison_queue': queue,
                'screening_available': (review or {}).get('status') == 'available',
                'integration_approved': False, 'raw_evidence_storage': 'shared_archive_by_exact_source_commit'}
            fronts.append({'pillar': pid, 'path': path, 'sources': len(sources),
                           'screened_ideas': len(screened), 'quarantined_ideas': len(quarantined)})
        index = prefix + 'research-index.json'
        outputs[index] = {'schema_version': 1, 'profile': identity, 'fronts': fronts,
                          'scope': 'single_profile_index_no_cross_profile_results'}
        workspaces.append({'profile': identity, 'index_path': index, 'front_count': len(fronts)})
    outputs['data/research-workspaces.json'] = {'schema_version': 1, 'workspaces': workspaces,
        'purpose': 'Navigation index only; substantive results are partitioned by consumer and pillar.'}
    return outputs
