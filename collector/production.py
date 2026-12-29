"""Bounded research work and productivity observations, never adoption approval."""
import datetime as dt
import re

from context_pack import eligible, PACK_VERSION
from radar import REPO
from research_library import digest, utc

RETRY_REASONS = {
    'implementation_evidence_too_thin', 'implementation_excerpt_missing',
    'mechanism_implementation_anchors_missing', 'semantic_relevance_not_demonstrated',
    'joint_passage_relevance_not_demonstrated', 'semantic_review_budget_deferred',
}


def uncovered_scopes(libraries, profiles, now=None):
    """Prioritize empty fresh fronts even when no task question was recorded yet."""
    now = now or dt.datetime.now(dt.timezone.utc)
    missing = set()
    for profile in profiles:
        identity = profile['id']
        index = (libraries or {}).get(identity, {})
        if index and index.get('profile') != identity:
            continue
        covered = set()
        configured = {p['id'] for p in profile.get('pillars', [])}
        for card in index.get('cards', []):
            try:
                fresh = 0 <= (now-utc(card['observed_at'])).total_seconds() <= 30*86400
            except (KeyError, ValueError, TypeError):
                fresh = False
            if fresh:
                covered.update(configured.intersection(card.get('pillars', [])))
        missing.update((identity, pillar) for pillar in configured-covered)
    return missing


def unanswered_scopes(libraries, evaluations):
    result = set()
    for profile, doc in (evaluations or {}).items():
        index = (libraries or {}).get(profile)
        if (not index or doc.get('profile') != profile or doc.get('corpus_digest') != digest(index)
                or not isinstance(doc.get('cases'), list) or len(doc['cases']) > 20):
            continue
        result.update((profile, c['pillar']) for c in doc['cases']
                      if c.get('pillar') in index.get('pillars', [])
                      and c.get('status') == 'insufficient_evidence')
    return result


def task_reference_paths(libraries, evaluations, source, commit):
    """Re-read paths supporting an answered query, at the same exact source revision."""
    paths = []
    for profile, doc in (evaluations or {}).items():
        index = (libraries or {}).get(profile)
        if not index or doc.get('profile') != profile or doc.get('corpus_digest') != digest(index):
            continue
        ids = {identity for case in doc.get('cases', [])[:20]
               if case.get('status') == 'references_available' for identity in case.get('card_ids', [])}
        for card in index.get('cards', []):
            if card['id'] not in ids or card['source'] != source or card['commit'] != commit:
                continue
            paths.extend(e['path'] for e in card['evidence'] if eligible(e['path']))
    return list(dict.fromkeys(paths))[:8]


def reinvestigation_queue(review, previous, profiles, snapshots=(), now=None, accepted_ideas=None):
    """Retain retry history by exact source revision; changed evidence is screened normally."""
    now = now or dt.datetime.now(dt.timezone.utc)
    scopes = {p['id']: {x['id'] for x in p.get('pillars', [])} for p in profiles}
    old = {r.get('key'): r for r in (previous or {}).get('items', [])[:60]}
    history = dict((previous or {}).get('attempt_history', {}))
    candidates = {}
    for card in (review or {}).get('quarantined', [])[:200]:
        reasons = set(card.get('semantic_review', {}).get('reasons', []))
        profile, source, commit = card.get('profile'), card.get('source', ''), card.get('commit', '')
        if (profile not in scopes or not REPO.fullmatch(source)
                or not re.fullmatch(r'[0-9a-f]{40}', commit) or not reasons.intersection(RETRY_REASONS)
                or reasons - RETRY_REASONS):
            continue
        paths = []
        prefix = 'https://github.com/'+source+'/blob/'+commit+'/'
        for url in card.get('source_paths', []):
            path = url.removeprefix(prefix)
            if url.startswith(prefix) and eligible(path) and path not in paths:
                paths.append(path)
        for pillar in card.get('project_pillars', []):
            if pillar not in scopes[profile]:
                continue
            key = digest([profile, pillar, source.lower(), commit, card.get('mechanism'), PACK_VERSION])
            prior = history.get(key, old.get(key, {}))
            candidates[key] = {'key': key, 'profile': profile, 'pillar': pillar,
                'source': source, 'commit': commit, 'mechanism': card.get('mechanism'),
                'paths': paths[:8], 'reasons': sorted(reasons),
                'attempts': prior.get('attempts', 0), 'last_attempt': prior.get('last_attempt'),
                'observed_at': now.isoformat(), 'status': 'pending'}
    # Keep absent work until it expires; a round that did not visit it is not a resolution.
    for key, row in old.items():
        if key not in candidates and row.get('profile') in scopes and row.get('pillar') in scopes[row['profile']]:
            candidates[key] = dict(row)
    packed = {s['reinvestigation_key'] for s in snapshots if s.get('reinvestigation_key') and s.get('context_pack')}
    revisions = {s['source']: s['commit'] for s in snapshots}
    accepted = {(profile, c['source'], c['commit'], pillar, c['mechanism'])
                for profile, doc in (accepted_ideas or {}).items() for c in doc.get('ideas', [])
                for pillar in c['project_pillars']}
    # Explicit acceptances can resolve retries; merely missing from quarantine cannot.
    for row in candidates.values():
        if (row['profile'], row['source'], row['commit'], row['pillar'], row['mechanism']) in accepted:
            row['status'] = 'resolved_by_normal_screening'
            continue
        if row['source'] in revisions and revisions[row['source']] != row['commit']:
            row['status'] = 'source_revision_superseded'
            continue
        if row['key'] in packed:
            row['attempts'] = min(3, row.get('attempts', 0)+1)
            row['last_attempt'] = now.isoformat()
        if row.get('attempts', 0) >= 3:
            row['status'] = 'retry_limit_reached'
    for key, row in candidates.items():
        if row.get('attempts', 0):
            history[key] = {field: row.get(field) for field in ('attempts', 'last_attempt', 'observed_at')}
    history = {k: v for k, v in history.items()
               if 0 <= (now-utc(v['observed_at'])).total_seconds() <= 7*86400}
    history = dict(sorted(history.items(), key=lambda kv: (kv[1]['observed_at'], kv[0]))[-5000:])
    rows = [r for r in candidates.values()
            if 0 <= (now-utc(r['observed_at'])).total_seconds() <= 7*86400]
    rows.sort(key=lambda r: (r.get('attempts', 0), r.get('last_attempt') or '', r['key']))
    return {'schema_version': 1, 'items': rows[:60], 'attempt_history': history,
            'observed_at': now.isoformat(),
            'max_attempts_per_revision': 3, 'automatic_acceptance': False}


def retry_lane(document, previous, now, maximum=8):
    result = []
    for row in (document or {}).get('items', [])[:60]:
        source = row['source']
        old = previous.get(source, {})
        if (row.get('status') != 'pending' or row.get('attempts', 0) >= 3
                or (old.get('retry_after') and utc(old['retry_after']) > now)
                or (old.get('observed_at') and (now-utc(old['observed_at'])).total_seconds() < 3600)):
            continue
        if source not in {r['source'] for r in result}:
            result.append(row)
        if len(result) >= maximum:
            break
    return result


def reinvestigation_paths(row, snapshot, previous):
    """Try unexamined implementation paths, using only fixed public mechanism vocabulary."""
    from discovery import MECHANISMS
    terms = MECHANISMS.get(row.get('mechanism'), {}).get('terms', [])
    examined = {f['path'] for f in previous.get('context_pack', {}).get('files', [])}
    paths = [e['path'] for e in snapshot['entries'] if e.get('type') == 'blob'
             and e.get('mode') in ('100644', '100755') and e.get('size', 0) <= 150_000
             and eligible(e['path'])]
    paths.sort(key=lambda p: (p in examined, -sum(t.lower() in p.lower() for t in terms), p))
    return list(dict.fromkeys(paths[:8]+row.get('paths', [])))[:24]


def priority_paths(records, unanswered):
    return list(dict.fromkeys(path for profile, rows in records.items() for row in rows
        for pillar in row.get('matched_pillars', []) if (profile, pillar['id']) in unanswered
        for path in pillar.get('suggested_paths', [])))[:24]


def productivity(libraries, evaluations, previous_evaluations, previous=None, stats=None, now=None):
    """Count evidence identity within a bounded ledger, and compare identical task queries."""
    now = now or dt.datetime.now(dt.timezone.utc)
    stats = stats or {}
    previous = previous or {}
    seen = dict(previous.get('evidence_ledger', {}))
    signatures = set()
    covered = set()
    for profile, index in libraries.items():
        for card in index.get('cards', []):
            for pillar in card['pillars']:
                covered.add((profile, pillar))
                signatures.add(digest([profile, pillar, card['source'].lower(), card['mechanism'],
                    sorted(e['excerpt_sha256'] for e in card['evidence'])]))
    new = signatures-set(seen)
    for key in signatures:
        seen[key] = now.isoformat()
    added, regressed, matched = 0, 0, 0
    answered, total = 0, 0
    for profile, doc in evaluations.items():
        old = {(c['id'], c['query_hash']): c for c in previous_evaluations.get(profile, {}).get('cases', [])}
        for case in doc.get('cases', []):
            total += 1
            yes = case.get('status') == 'references_available'
            answered += int(yes)
            prior = old.get((case['id'], case['query_hash']))
            if prior:
                matched += 1
                was = prior.get('status') == 'references_available'
                added += int(yes and not was)
                regressed += int(was and not yes)
    calls = stats.get('core_api_requests') or 0
    elapsed = stats.get('collection_elapsed_seconds') or 0
    return {'schema_version': 1, 'observed_at': now.isoformat(),
        'library_cards': sum(len(i.get('cards', [])) for i in libraries.values()),
        'covered_fronts': len(covered), 'configured_fronts': sum(len(i['pillars']) for i in libraries.values()),
        'new_evidence_identities': len(new), 'evidence_identity_includes_profile_and_pillar': True,
        'ledger_initialized_this_run': not bool(previous.get('evidence_ledger')),
        'evidence_ledger': dict(sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))[-5000:]),
        'deduplication_scope': 'last_5000_evidence_identities_not_lifetime_unique_total',
        'new_evidence_per_100_core_requests': round(100*len(new)/calls, 3) if calls else None,
        'new_evidence_per_minute': round(60*len(new)/elapsed, 3) if elapsed else None,
        'rate_timing_scope': 'source_collection_excludes_semantic_screening_and_storage',
        'tasks_with_references': answered, 'task_count': total, 'matched_prior_queries': matched,
        'newly_answered_tasks': added, 'task_regressions': regressed,
        'retrieval_is_not_correctness': True, 'product_benefit_verified': False}

