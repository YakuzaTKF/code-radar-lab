#!/usr/bin/env python3
"""Public discovery, incremental evidence, context packs and private routing."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse

from radar import GitHub, SourceError, assess, validate
from context_pack import pack, PACK_VERSION
from vault_store import Vault, StorageHTTP
from research import enrich, rank_key, agenda_summary
from research_state import compact_state, read_entries
from discovery import (MECHANISMS, exploration_queries, select_sources, context_plan,
                       opportunities, brief, validate_inputs, stamp)


class BudgetGitHub(GitHub):
    def __init__(self, token='', limit=360):
        super().__init__(token)
        import threading
        self.calls = 0
        self.limit = limit
        self.lock = threading.Lock()

    def get(self, path, params=None):
        with self.lock:
            if self.calls >= self.limit:
                raise SourceError('API request budget exhausted')
            self.calls += 1
        return super().get(path, params)


def ci_evidence(client, name, commit):
    result = client.get('/repos/' + name + '/commits/' + commit + '/check-runs', {'per_page': 30})
    runs = result.get('check_runs', [])
    return {'at_commit': commit, 'reported': len(runs),
            'success': sum(r.get('conclusion') == 'success' for r in runs),
            'failed': sum(r.get('conclusion') in ('failure', 'timed_out', 'cancelled', 'action_required') for r in runs),
            'pending': sum(r.get('status') != 'completed' for r in runs),
            'limited': result.get('total_count', 0) > 30,
            'tests_executed_by_collector': False}


def analyze(client, name, old):
    metadata = client.public_repo(name)
    ref = urllib.parse.quote(metadata['default_branch'], safe='')
    commit = client.get('/repos/' + name + '/commits/' + ref)['sha']
    reused = old.get('commit') == commit and ('entries' in old or 'entries_zlib_base64' in old)
    if reused:
        entries = read_entries(old)
    else:
        tree = client.get('/repos/' + name + '/git/trees/' + commit, {'recursive': '1'})
        if tree.get('truncated'):
            raise SourceError('Incomplete tree')
        entries = [{k: e[k] for k in ('path', 'type', 'mode', 'size') if k in e}
                   for e in tree.get('tree', []) if e.get('type') == 'blob']
        if len(entries) > 16_000:
            raise SourceError('Tree exceeds source budget')
    warnings = []
    try:
        checks = ci_evidence(client, name, commit)
    except SourceError:
        checks = {'available': False, 'tests_executed_by_collector': False}
        warnings.append('check_runs_unavailable')
    meta = {k: metadata.get(k) for k in ('description', 'language', 'topics', 'license', 'pushed_at',
                                       'archived', 'disabled', 'stargazers_count', 'default_branch')}
    snapshot = {'source': name, 'commit': commit, 'metadata': meta, 'entries': entries,
                'ci_evidence': checks, 'warnings': warnings,
                'observed_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    return snapshot, reused


def record(snapshot, profile):
    paths = [e['path'] for e in snapshot['entries']]
    result = {'source': snapshot['source'], 'commit': snapshot['commit'],
              'url': 'https://github.com/' + snapshot['source'],
              'ci_evidence': snapshot['ci_evidence'], **assess(snapshot['metadata'], paths, profile)}
    if snapshot['ci_evidence'].get('failed', 0):
        result['status'] = 'review'
        result['reasons'].append('reported_ci_failure')
    result['reuse_choices'] = ['dependency', 'licensed_adaptation', 'own_implementation']
    return enrich(result, snapshot, profile)


def route(snapshots, profiles):
    routed = {}
    for profile in validate({'profiles': profiles}):
        records = [record(s, profile) for s in snapshots]
        routed[profile['id']] = sorted((r for r in records if
            (r['domain_match'] and (r['matched_pillars'] if profile.get('pillars') else r['keyword_matches']))
            or r['source'] in profile.get('seeds', [])), key=rank_key)
    return routed


def harvest(client, catalog, previous=None, max_repos=40, pack_limit=8, routing_profiles=None, leads=None):
    profiles = validate(catalog)
    leads = leads or []
    validate_inputs(leads, [])
    exploration = catalog.get('exploration', {}).get('enabled', False)
    if type(exploration) is not bool:
        raise ValueError('Invalid exploration configuration')
    private_profiles = validate({'profiles': routing_profiles}) if routing_profiles else []
    previous = previous or {}
    associations, errors, warnings = {}, [], []
    seeds = []
    # Private source names are public references, not consumer identities. Never
    # send private queries, pillar text, issue URLs or target repositories to search.
    for profile in private_profiles:
        for name in profile.get('seeds', []):
            if name not in seeds:
                seeds.append(name)
            associations.setdefault(name, set()).add(profile['id'])
    for profile in profiles:
        for name in profile.get('seeds', []):
            if name not in seeds:
                seeds.append(name)
            associations.setdefault(name, set()).add(profile['id'])
        for query in profile.get('queries', []):
            try:
                response = client.get('/search/repositories', {'q': query + ' is:public archived:false',
                                      'per_page': 5, 'sort': 'updated'})
                if response.get('incomplete_results'):
                    errors.append({'channel': profile['id'], 'error': 'incomplete_search'})
                for repo in response.get('items', []):
                    associations.setdefault(repo['full_name'], set()).add(profile['id'])
            except SourceError as error:
                errors.append({'channel': profile['id'], 'error': str(error)})
    for lead in leads:
        age = (dt.datetime.now(dt.timezone.utc) - stamp(lead['observed_at'])).total_seconds()
        if 0 <= age <= 30 * 86400:
            name = lead['source_repo']
            associations.setdefault(name, set()).add('__exploration')
    exploratory = {n for n, groups in associations.items() if '__exploration' in groups}
    if exploration:
        for mechanism, query in exploration_queries():
            try:
                response = client.get('/search/repositories', {'q': query + ' is:public archived:false',
                                      'per_page': 5, 'sort': 'updated'})
                if response.get('incomplete_results'):
                    errors.append({'channel': 'exploration', 'error': 'incomplete_search'})
                for repo in response.get('items', []):
                    name = repo['full_name']
                    associations.setdefault(name, set()).add('__exploration')
                    exploratory.add(name)
            except SourceError as error:
                errors.append({'channel': 'exploration', 'error': str(error)})
    # Explicit sources first, with a reserved share for unfamiliar mechanisms.

    discovered = sorted(set(associations) - set(seeds),
                        key=lambda n: (previous.get(n, {}).get('observed_at', ''), n))
    names = select_sources(seeds, discovered, exploratory, previous, max_repos) if exploration or exploratory else (seeds + discovered)[:max_repos]
    state = {n: v for n, v in previous.items() if n in associations}
    snapshots, reused_count, changed_count = [], 0, 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(analyze, client, name, previous.get(name, {})): name for name in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                snap, reused = future.result()
                state[name] = snap
                snapshots.append(snap)
                reused_count += int(reused)
                changed_count += int(not reused)
                warnings.extend({'source': name, 'warning': w} for w in snap['warnings'])
            except SourceError as error:
                # Prior snapshot remains in state but is not reported as fresh evidence.
                errors.append({'source': name, 'error': str(error)})
    snapshots.sort(key=lambda s: s['source'])
    channels = route(snapshots, profiles)
    private_routes = route(snapshots, private_profiles) if private_profiles else {}
    by_name = {s['source']: s for s in snapshots}
    ranked = {}
    for records in [*channels.values(), *private_routes.values()]:
        for item in records:
            if item['status'] == 'candidate':
                value = (item.get('research_priority', 0), len(item.get('matched_pillars', [])), item['score'])
                ranked[item['source']] = max(ranked.get(item['source'], (0, 0, 0)), value)
    packs = {}
    for name in context_plan(ranked, snapshots, pack_limit):
        snap = by_name[name]
        existing = previous.get(name, {}).get('context_pack')
        keywords = sorted({k for p in [*profiles, *private_profiles]
                           if p['id'] in associations[name]
                           for k in [*p['keywords'], *(k for pillar in p.get('pillars', []) for k in pillar['keywords'])]})
        if '__exploration' in associations[name]:
            keywords = sorted(set(keywords) | {k for spec in MECHANISMS.values() for k in spec['terms']})
        if (existing and existing.get('commit') == snap['commit']
                and existing.get('format_version') == PACK_VERSION
                and existing.get('selection_keywords') == keywords):
            packs[name] = existing
        else:
            try:
                packs[name] = pack(client, name, snap['commit'], snap['entries'], keywords)
            except SourceError:
                warnings.append({'source': name, 'warning': 'context_pack_unavailable'})
        if name in packs:
            state[name]['context_pack'] = packs[name]
    stats = {'discovered': len(associations), 'analyzed': len(snapshots), 'changed_or_new': changed_count,
             'unchanged_tree_reused': reused_count, 'deferred_by_budget': max(0, len(associations)-len(names)),
             'exploratory_analyzed': sum(s['source'] in exploratory for s in snapshots),
             'packs': len(packs), 'failures': len(errors), 'warnings': len(warnings),
             'complete': not errors, 'api_requests': getattr(client, 'calls', None)}
    report = {'schema_version': 2, 'stats': stats, 'channels': channels, 'context_packs': packs,
              'failures': errors, 'warnings': warnings}
    return report, state, snapshots


def persist(vault, report, state, snapshots, profiles, memory=None, leads=None):
    files = {'data/catalog.json': report, 'data/harvest-state.json': compact_state(state)}
    routes = route(snapshots, profiles)
    files['data/research-agenda.json'] = agenda_summary(profiles, routes)
    ideas = opportunities(profiles, snapshots, routes, memory=memory, leads=leads)
    files['data/research-opportunities.json'] = ideas
    files['data/research-brief.json'] = brief(ideas, report.get('stats', {}))
    for profile_id, records in routes.items():
        files['data/profiles/' + profile_id + '/candidates.json'] = records
    return vault.save(files)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--catalog', default='catalog.json')
    parser.add_argument('--out', required=True)
    parser.add_argument('--max-repos', type=int, default=40, choices=range(1, 61))
    parser.add_argument('--pack-limit', type=int, default=8, choices=range(0, 13))
    parser.add_argument('--require-storage', action='store_true')
    args = parser.parse_args()
    stage = 'configuration'
    try:
        config = json.loads(Path(args.catalog).read_text())
        validate(config)
        repo, token = os.getenv('VAULT_REPOSITORY', ''), os.getenv('VAULT_TOKEN', '')
        if bool(repo) != bool(token):
            raise SourceError('Both private storage secrets must be configured')
        stage = 'private_storage_setup'
        vault = Vault(repo, token) if repo else None
        stage = 'private_storage_read'
        previous = vault.read('data/harvest-state.json', {}) if vault else {}
        profiles = (vault.read('profiles.json') or {}).get('profiles', []) if vault else []
        if vault:
            validate({'profiles': profiles})
        leads = vault.read('data/research-leads.json', []) if vault else []
        memory = vault.read('data/research-decisions.json', []) if vault else []
        validate_inputs(leads, memory)
        stage = 'public_discovery'
        client = BudgetGitHub(os.getenv('GH_TOKEN', ''))
        report, state, snapshots = harvest(client, config, previous, args.max_repos, args.pack_limit,
                                          routing_profiles=profiles, leads=leads)
        folder = Path(args.out)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'catalog.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        storage = 'not_configured'
        if vault:
            stage = 'private_storage_write'
            persist(vault, report, state, snapshots, profiles, memory=memory, leads=leads)
            storage = 'saved_privately'
        # The only normal public log output: aggregate counts, never private identities.
        summary = {**report['stats'], 'storage': storage}
        print(json.dumps(summary, sort_keys=True))
        if summary_path := os.getenv('GITHUB_STEP_SUMMARY'):
            Path(summary_path).write_text('Collector aggregate counts (no source content or private profiles):\n\n```json\n'
                                          + json.dumps(summary, indent=2) + '\n```\n')
        return int(not report['stats']['complete'] or (args.require_storage and not vault))
    except (SourceError, ValueError, OSError, KeyError, TypeError) as error:
        # Only allowlisted codes and stages are public. Never stringify private
        # exceptions, HTTP bodies, request paths, filenames or credentials.
        known = {
            'Storage byte budget exceeded': 'storage_byte_budget',
            'Storage file budget exceeded': 'storage_file_budget',
            'Storage response exceeds limit': 'storage_response_limit',
            'Storage input exceeds format limits': 'storage_input_format',
            'Storage input is invalid': 'storage_input_invalid',
            'Storage must be private': 'storage_visibility',
            'Storage request failed': 'storage_network',
            'Both private storage secrets must be configured': 'storage_secrets_incomplete'
        }
        code = ('storage_http_' + str(error.status)) if isinstance(error, StorageHTTP) else known.get(str(error), 'unclassified')
        print(json.dumps({'stage': stage, 'error': code, 'storage': 'not_saved'}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

