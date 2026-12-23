"""Explainable research routing. Configuration is data, never agent instructions."""
import datetime as dt
import re

from context_pack import eligible


def _terms(value):
    return (isinstance(value, list) and 0 < len(value) <= 40
            and all(isinstance(x, str) and 1 <= len(x.strip()) <= 120 for x in value))


def term_matches(term, text):
    # Avoid form->format, rust->trust and random words inside identifiers.
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text).lower().replace('_', '-')
    term = term.lower().replace('_', '-')
    return bool(re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?:s|es|er|ers|ing|ed)?(?![a-z0-9])', text))


def validate_research(profile):
    pillars = profile.get('pillars', [])
    if not isinstance(pillars, list) or len(pillars) > 24:
        raise ValueError('Invalid research pillars')
    ids = []
    for pillar in pillars:
        identity = pillar.get('id', '')
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', identity):
            raise ValueError('Invalid pillar ID')
        ids.append(identity)
        if not _terms(pillar.get('keywords')):
            raise ValueError('Pillar keywords required')
        minimum = pillar.get('min_matches', 2)
        if type(minimum) is not int or not 1 <= minimum <= len(pillar['keywords']):
            raise ValueError('Invalid pillar match threshold')
        for field in ('goal', 'acceptance'):
            if not isinstance(pillar.get(field), str) or not 1 <= len(pillar[field]) <= 1200:
                raise ValueError('Pillar goal and acceptance required')
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate pillar IDs')
    if 'domain_keywords' in profile and not _terms(profile['domain_keywords']):
        raise ValueError('Invalid domain keywords')
    bottlenecks = profile.get('bottlenecks', [])
    if not isinstance(bottlenecks, list) or len(bottlenecks) > 30:
        raise ValueError('Invalid bottleneck budget')
    for item in bottlenecks:
        if (item.get('state') not in ('open', 'closed')
                or type(item.get('priority')) is not int or not 0 <= item['priority'] <= 3
                or not item.get('pillar_ids') or not set(item['pillar_ids']) <= set(ids)
                or not re.fullmatch(r'https://github.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*', item.get('url', ''))):
            raise ValueError('Invalid bottleneck evidence')
        stamp = dt.datetime.fromisoformat(item.get('observed_at', '').replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError('Bottleneck observation needs timezone')
    rules = profile.get('source_rules', {})
    if not isinstance(rules, dict) or len(rules) > 10:
        raise ValueError('Invalid source rules')
    for name, rule in rules.items():
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name) or rule.get('mode') != 'reference_only':
            raise ValueError('Source rules can only restrict adoption')
    if 'require_ci_success' in profile and type(profile['require_ci_success']) is not bool:
        raise ValueError('Invalid CI policy')


def rank_key(record):
    return (record['status'] != 'candidate', -record.get('research_priority', 0),
            -len(record.get('matched_pillars', [])), -record['score'], record['source'])


def agenda_summary(profiles, routes, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    result = {}
    for profile in profiles:
        records = routes[profile['id']]
        covered = {p['id'] for r in records for p in r['matched_pillars']}
        expired = []
        for item in profile.get('bottlenecks', []):
            age = (now - dt.datetime.fromisoformat(item['observed_at'].replace('Z', '+00:00'))).total_seconds()
            if item['state'] == 'open' and not 0 <= age <= 7 * 86400:
                expired.append(item['url'])
        result[profile['id']] = {
            'sources': len(records), 'candidates': sum(r['status'] == 'candidate' for r in records),
            'pillars_without_source': [p['id'] for p in profile.get('pillars', []) if p['id'] not in covered],
            'agenda_refresh_required': bool(expired), 'stale_bottlenecks': expired,
            'coverage_is_heuristic': True, 'product_improvement_verified': False}
    return result


def enrich(record, snapshot, profile, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    meta = snapshot['metadata']
    entries = [e['path'] for e in snapshot['entries'] if e.get('mode') in ('100644', '100755') and eligible(e['path'])]
    domain_text = ' '.join([snapshot['source'], meta.get('description') or '', *meta.get('topics', [])])
    text = ' '.join([domain_text, *entries])
    domain = profile.get('domain_keywords', [])
    record['domain_match'] = not domain or any(term_matches(k, domain_text) for k in domain)
    matches = []
    for pillar in profile.get('pillars', []):
        hits = sorted({k for k in pillar['keywords'] if term_matches(k, text)})
        if len(hits) < pillar.get('min_matches', 2):
            continue
        paths = []
        for path in entries:
            if any(term_matches(k, path) for k in pillar['keywords']):
                paths.append(path)
                if len(paths) == 8:
                    break
        if paths:
            matches.append({'id': pillar['id'], 'keyword_matches': hits,
                            'suggested_paths': paths[:8], 'goal': pillar['goal'],
                            'acceptance': pillar['acceptance'], 'content_verified': False})
    record['matched_pillars'] = matches
    record['relevance_method'] = 'metadata_and_path_heuristic_not_semantic_verification'
    if not record['domain_match']:
        record['reasons'].append('outside_project_domain')
    if profile.get('pillars') and not matches:
        record['reasons'].append('no_implemented_pillar_evidence')
    checks = record['ci_evidence']
    if profile.get('require_ci_success') and (not checks.get('success') or checks.get('pending') or checks.get('limited')):
        record['reasons'].append('ci_success_evidence_incomplete')
    rule = next((v for k, v in profile.get('source_rules', {}).items() if k.lower() == record['source'].lower()), None)
    record['adoption_state'] = 'reference_only' if rule else 'proposal_requires_review'
    if rule:
        record['reasons'].append('source_restricted_to_reference')
        record['source_restriction'] = rule.get('reason', 'License and compatibility review required')
    links, stale = [], []
    matched_ids = {p['id'] for p in matches}
    for item in profile.get('bottlenecks', []):
        if item['state'] != 'open':
            continue
        observed = dt.datetime.fromisoformat(item['observed_at'].replace('Z', '+00:00'))
        age = (now - observed).total_seconds()
        if not 0 <= age <= 7 * 86400:
            stale.append(item['url'])
            continue
        if matched_ids.intersection(item['pillar_ids']) and record['domain_match']:
            links.append({'url': item['url'], 'priority': item['priority'],
                          'observed_at': item['observed_at'], 'state': 'open_as_observed',
                          'live_state_recheck_required': True})
    record['bottleneck_links'] = links
    record['research_priority'] = max((4 - p['priority'] for p in links), default=0)
    record['agenda_refresh_required'] = bool(stale)
    record['stale_bottlenecks'] = stale
    record['suggested_paths'] = list(dict.fromkeys(p for m in matches for p in m['suggested_paths']))[:20] or record['suggested_paths']
    if record['reasons']:
        record['status'] = 'review'
    record['next_step'] = 'inspect_exact_source_and_license_then_propose_acceptance_test'
    return record

