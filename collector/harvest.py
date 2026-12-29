#!/usr/bin/env python3
"""Public discovery, incremental evidence, context packs and private routing."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
from itertools import groupby
import os
from pathlib import Path
import re
import sys
import time
import urllib.parse

from radar import GitHub, SourceError, SourceHTTP, BudgetExhausted, assess, validate, request_json
from context_pack import pack, PACK_VERSION
from vault_store import Vault, StorageHTTP
from research import enrich, rank_key, agenda_summary
from research_state import compact_state, read_entries
from collection import (TREE_VERSION, SourceSkipped, source_tree, bounded_cache,
                        write_archives, collection_metrics, save_outputs)
from discovery import (MECHANISMS, exploration_queries, select_sources, context_plan,
                       opportunities, brief, validate_inputs, stamp, mechanism_matches)
from coverage import fair_order, evidence_paths, coverage_summary, comparison_queue, partition_outputs
from diagnostics import failure_record, validate_source
from department import measurements
from evolution import gap_weight
from research_library import build_index, pillar_index
from library_trials import paired_trials
from community import collect_hacker_news, active_leads
from refresh import reuse_context
from license_policy import validate_license_evidence, resolve_license
from library_maturity import validate_targets, targeted_order, library_health, task_questions
from production import (unanswered_scopes, uncovered_scopes, retry_lane, priority_paths, reinvestigation_paths,
                        reinvestigation_queue, productivity, task_reference_paths)
from research_state import expand_contexts


class BudgetGitHub(GitHub):
    def __init__(self, token='', limit=360):
        super().__init__(token)
        import threading
        self.calls = 0
        self.core_calls = 0
        self.search_calls = 0
        self.limit = limit
        self.phase = 'discovery'
        self.phase_calls = {'analysis': 0, 'context': 0, 'discovery': 0}
        self.context_reserve = 0
        self.lock = threading.Lock()

    def reserve(self, path):
        import time
        with self.lock:
            if self.limit <= 0:
                raise BudgetExhausted('API request budget exhausted')
            if path.startswith('/search/'):
                if getattr(self, 'search_remaining', 1) <= 0:
                    raise BudgetExhausted('Search request budget exhausted')
                if hasattr(self, 'search_remaining'):
                    self.search_remaining -= 1
                delay = max(0, getattr(self, 'next_search', 0) - time.monotonic())
                if delay:
                    time.sleep(delay)
                self.next_search = time.monotonic() + 2.1
                self.search_calls += 1
            else:
                if self.core_calls >= self.limit:
                    raise BudgetExhausted('API request budget exhausted')
                if (self.phase == 'analysis' and self.context_reserve
                        and self.core_calls >= self.limit-max(0, self.context_reserve-self.phase_calls['context'])):
                    raise BudgetExhausted('Context request reserve reached')
                self.core_calls += 1
                self.phase_calls[self.phase] += 1
            self.calls += 1

    def get(self, path, params=None):
        # Count physical HTTP attempts, including retries, not logical requests.
        return request_json('api.github.com', path, self.token, params, before_request=self.reserve)

    def fit_available_quota(self):
        resources = self.get('/rate_limit').get('resources', {})
        remaining = resources.get('core', {}).get('remaining', 0)
        # /rate_limit is free in the primary bucket; search has its own bucket.
        self.core_calls = 0
        self.limit = min(self.limit, max(0, remaining))
        self.search_remaining = resources.get('search', {}).get('remaining', 0)
        self.phase_calls = {'analysis': 0, 'context': 0, 'discovery': 0}

    def reserve_context_budget(self, enabled=True):
        # A floor for source bytes, shared with the hard hourly/request ceiling.
        self.context_reserve = int(max(0, self.limit-self.core_calls)*.45) if enabled else 0

    def analysis_capacity(self):
        with self.lock:
            reserved = max(0, self.context_reserve-self.phase_calls['context'])
            return max(0, self.limit-reserved-self.core_calls)

    def reclaim_unused_context_budget(self):
        """After all available contexts were tried, keep one pack's floor for the next wave."""
        with self.lock:
            unused = max(0, self.context_reserve-self.phase_calls['context'])
            keep = min(11, max(0, self.limit-self.core_calls))
            reclaimed = max(0, unused-keep)
            self.context_reserve -= reclaimed
            return reclaimed


def repository_search(client, query, size, page):
    params = {'q': query + ' is:public archived:false', 'per_page': size, 'sort': 'updated', 'page': 1}
    first = client.get('/search/repositories', params)
    count = min(1000, first.get('total_count', len(first.get('items', []))))
    pages = max(1, (count + size - 1) // size)
    selected = (page - 1) % pages + 1
    if selected == 1:
        return first
    extra = client.get('/search/repositories', {**params, 'page': selected})
    return {**first, 'items': [*first.get('items', []), *extra.get('items', [])],
            'incomplete_results': bool(first.get('incomplete_results') or extra.get('incomplete_results'))}


def ci_evidence(client, name, commit):
    by_id={};total=0
    for page in range(1,4):
        result=client.get('/repos/'+name+'/commits/'+commit+'/check-runs',{'per_page':100,'page':page})
        batch=result.get('check_runs',[])
        total=max(total,result.get('total_count',len(batch)))
        for i,row in enumerate(batch):by_id[row.get('id',(page,i))]=row
        if len(by_id)>=total or not batch:break
    runs=list(by_id.values())
    return {'at_commit': commit, 'reported': len(runs),
            'success': sum(r.get('conclusion') == 'success' for r in runs),
            'failed': sum(r.get('conclusion') in ('failure', 'timed_out', 'cancelled', 'action_required') for r in runs),
            'pending': sum(r.get('status') != 'completed' for r in runs),
            'limited': total > len(runs),
            'tests_executed_by_collector': False}


def analyze(client, name, old):
    try:
        metadata = client.public_repo(name)
    except SourceHTTP as error:
        if error.status == 404:
            raise SourceSkipped('source_not_found') from None
        if error.status in (301, 308):
            raise SourceSkipped('source_moved_requires_review') from None
        if error.status == 403 and error.repository_blocked:
            raise SourceSkipped('source_access_blocked_requires_review') from None
        raise
    ref = urllib.parse.quote(metadata['default_branch'], safe='')
    try:
        commit = client.get('/repos/' + name + '/commits/' + ref)['sha']
    except SourceHTTP as error:
        if error.status == 409 and metadata.get('size') == 0:
            raise SourceSkipped('empty_repository') from None
        raise
    reused = (old.get('commit') == commit and ('entries' in old or 'entries_zlib_base64' in old)
              and old.get('tree_version', TREE_VERSION) == TREE_VERSION)
    metadata=resolve_license(client,name,commit,metadata,getattr(client,'license_evidence',[]))
    if reused:
        entries = read_entries(old)
        tree_complete = old.get('tree_evidence_complete', True)
    else:
        entries, tree_complete = source_tree(client, name, commit)
    validate_source(metadata, entries, commit)
    warnings = [] if tree_complete else ['tree_sampled_with_limits']
    try:
        checks = ci_evidence(client, name, commit)
    except BudgetExhausted:
        raise
    except SourceError:
        checks = {'available': False, 'tests_executed_by_collector': False}
        warnings.append('check_runs_unavailable')
    meta = {k: metadata.get(k) for k in ('description', 'language', 'topics', 'license', 'pushed_at',
                                       'archived', 'disabled', 'stargazers_count', 'default_branch')}
    snapshot = {'source': name, 'commit': commit, 'metadata': meta, 'entries': entries,
                'ci_evidence': checks, 'warnings': warnings, 'tree_version': TREE_VERSION,
                'tree_evidence_complete': tree_complete,
                'observed_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    if reused and old.get('context_pack'):
        snapshot['context_pack'] = old['context_pack']
    return snapshot, reused


def record(snapshot, profile):
    paths = [e['path'] for e in snapshot['entries']]
    result = {'source': snapshot['source'], 'commit': snapshot['commit'],
              'url': 'https://github.com/' + snapshot['source'],
              'ci_evidence': snapshot['ci_evidence'], **assess(snapshot['metadata'], paths, profile)}
    if not snapshot.get('tree_evidence_complete', True):
        result['status'] = 'review'
        result['reasons'].append('incomplete_tree_evidence')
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


def harvest(client, catalog, previous=None, max_repos=40, pack_limit=8, routing_profiles=None, leads=None, search_size=5, search_page=1, knowledge=None, prior_coverage=None, evolution=None, coverage_targets=None, previous_libraries=None, license_document=None, task_evaluations=None, community_previous=None, reinvestigation=None):
    started = time.monotonic()
    client.license_evidence=validate_license_evidence(license_document or {})
    profiles = validate(catalog)
    leads = active_leads(leads or [])
    validate_inputs(leads, [])
    community = collect_hacker_news(catalog, previous=community_previous)
    community['leads'] = community['leads'][:30-len(leads)]
    leads = [*leads, *community['leads']]
    validate_inputs(leads, [])
    exploration = catalog.get('exploration', {}).get('enabled', False)
    if type(exploration) is not bool:
        raise ValueError('Invalid exploration configuration')
    private_profiles = validate({'profiles': routing_profiles}) if routing_profiles else []
    previous = expand_contexts(previous or {})
    unanswered = (unanswered_scopes(previous_libraries, task_evaluations)
                  | uncovered_scopes(previous_libraries, private_profiles))
    targets=validate_targets(coverage_targets or {}, private_profiles)
    associations, errors, warnings = {}, [], []
    if community['status'] in ('partial', 'unavailable'):
        warnings.append({'channel': 'hacker_news', 'warning': 'community_source_' + community['status']})
    retry_rows = retry_lane(reinvestigation, previous, dt.datetime.now(dt.timezone.utc))
    retries = {row['source']: row for row in retry_rows}
    seeds = list(retries)
    for row in retry_rows:
        associations.setdefault(row['source'], set()).add(row['profile'])
    # Private source names are public references, not consumer identities. Never
    # send private queries, pillar text, issue URLs or target repositories to search.
    for profile in private_profiles:
        for name in profile.get('seeds', []):
            if name not in seeds:
                seeds.append(name)
            associations.setdefault(name, set()).add(profile['id'])
    for target in targets:
        name=target['source']
        if name not in seeds:seeds.append(name)
        associations.setdefault(name,set()).add(target['profile'])
    search_offset = dt.datetime.now(dt.timezone.utc).hour % len(profiles)
    search_profiles = profiles[search_offset:] + profiles[:search_offset]
    for profile in search_profiles:
        for name in profile.get('seeds', []):
            if name not in seeds:
                seeds.append(name)
            associations.setdefault(name, set()).add(profile['id'])
        for query in profile.get('queries', []):
            try:
                response = repository_search(client, query, search_size, search_page)
                if response.get('incomplete_results'):
                    errors.append({'channel': profile['id'], 'error': 'incomplete_search'})
                for repo in response.get('items', []):
                    associations.setdefault(repo['full_name'], set()).add(profile['id'])
            except BudgetExhausted:
                warnings.append({'channel': profile['id'], 'warning': 'search_quota_deferred'})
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
                response = repository_search(client, query, search_size, search_page)
                if response.get('incomplete_results'):
                    errors.append({'channel': 'exploration', 'error': 'incomplete_search'})
                for repo in response.get('items', []):
                    name = repo['full_name']
                    associations.setdefault(name, set()).add('__exploration')
                    exploratory.add(name)
            except BudgetExhausted:
                warnings.append({'channel': 'exploration', 'warning': 'search_quota_deferred'})
            except SourceError as error:
                errors.append({'channel': 'exploration', 'error': str(error)})
    # Preserve prior discoveries and rotate refresh work through the backlog.
    now = dt.datetime.now(dt.timezone.utc)
    cooling = {name for name, old in previous.items() if old.get('requires_source_review')
               or (old.get('retry_after') and stamp(old['retry_after']) > now)}
    for name in previous:
        associations.setdefault(name, set())
    seeds = [n for n in seeds if n not in cooling and (not previous.get(n, {}).get('observed_at')
             or (now-stamp(previous[n]['observed_at'])).total_seconds() >= 3600)]
    for name in cooling:
        associations.pop(name, None)
    exploratory -= cooling

    discovered = sorted(set(associations) - set(seeds),
                        key=lambda n: (previous.get(n, {}).get('observed_at', ''), n))
    from learning import adaptive_order
    ordered = adaptive_order(seeds + discovered, previous, associations, knowledge or {})
    memberships = {n: set(associations.get(n, ())) | set(previous.get(n, {}).get('routed_profiles', []))
                   for n in ordered}
    # Keep unseen work ahead of recent revisits and preserve the age buckets
    # established by adaptive_order. Balance only within equal freshness bands.
    def freshness(name):
        observed = previous.get(name, {}).get('observed_at')
        return (bool(observed), int(max(0, (now-stamp(observed)).total_seconds()) // 3600) if observed else 0)
    ordered = [name for _, band in groupby(ordered, key=freshness)
               for name in fair_order(list(band), memberships,
                                      [p['id'] for p in [*private_profiles, *profiles]], now.hour)]
    ordered=targeted_order(ordered,targets,previous_libraries or {},previous,now,task_evaluations=task_evaluations)
    names = select_sources([], ordered, exploratory, previous, max_repos) if exploration or exploratory else ordered[:max_repos]
    names=targeted_order(names,targets,previous_libraries or {},previous,now,task_evaluations=task_evaluations)
    retry_names = [n for n in retries if n in names]
    names = retry_names + [n for n in names if n not in retries]
    state = dict(previous)
    for name in associations:
        state.setdefault(name, {'source': name, 'discovered_at': now.isoformat(), 'observed_at': ''})
    snapshots, reused_count, changed_count, skipped_count = [], 0, 0, 0
    attempted, quota_deferred = set(), set()
    packs, new_pack_count = {}, 0
    same_commit_reuses, rebound_count = 0, 0
    attempted_packs = set()
    context_failures, reclaimed_requests = 0, 0
    ranked, mechanism_cache, context_memberships, preferred_by_source = {}, {}, {}, {}
    task_sources = set()

    def remaining():
        return client.limit - getattr(client, 'core_calls', client.calls) if type(getattr(client, 'calls', None)) is int and hasattr(client, 'limit') else float('inf')

    if isinstance(client, BudgetGitHub):
        client.reserve_context_budget(enabled=pack_limit > 0)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for offset in range(0, len(names), 6):
            if remaining() < 4:
                break
            # The preceding wave tried every eligible pending pack. Do not
            # strand unused reserved calls when all remaining packs failed.
            if isinstance(client, BudgetGitHub) and client.analysis_capacity() < 4:
                reclaimed_requests += client.reclaim_unused_context_budget()
                if client.analysis_capacity() < 4:
                    break
            wave = names[offset:offset+6]
            if isinstance(client, BudgetGitHub):
                client.phase = 'analysis'
            attempted.update(wave)
            futures = {pool.submit(analyze, client, name, previous.get(name, {})): name for name in wave}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    snap, reused = future.result()
                    state[name] = snap
                    snapshots.append(snap)
                    reused_count += int(reused)
                    changed_count += int(not reused)
                    warnings.extend({'source': name, 'warning': w} for w in snap['warnings'])
                except SourceSkipped as error:
                    reason = str(error)
                    skipped_count += int(reason == 'empty_repository')
                    # Keep prior evidence/cache and its observation time. A
                    # source availability check is not a new evidence sample.
                    old = previous.get(name, {})
                    state[name] = {**old, 'source': name, 'observed_at': old.get('observed_at') or now.isoformat(),
                                   'availability_observed_at': now.isoformat(),
                                   'retry_after': (now + dt.timedelta(days=7)).isoformat(),
                                   'requires_source_review': reason.endswith('_requires_review'),
                                   'skip_reason': reason}
                    if reason != 'empty_repository':
                        warnings.append({'source': name, 'warning': reason})
                except BudgetExhausted:
                    quota_deferred.add(name)
                except SourceError as error:
                    errors.append({'source': name, 'error': failure_record(error, 'source_analysis')})
                except (ValueError, KeyError, TypeError, AttributeError) as error:
                    errors.append({'source': name, 'error': failure_record(error, 'source_analysis')})
            # Interleave context with discovery so a large backlog cannot spend
            # all available quota before any useful source excerpts are read.
            snapshots.sort(key=lambda s: s['source'])
            fresh = [s for s in snapshots if s['source'] in wave]
            channels = route(fresh, profiles)
            private_routes = route(fresh, private_profiles) if private_profiles else {}
            for profile_id, records in private_routes.items():
                for item in records:
                    context_memberships.setdefault(item['source'], set()).add(profile_id)
            for snap in fresh:
                snap['routed_profiles'] = sorted(context_memberships.get(snap['source'], ()))
            by_name = {s['source']: s for s in snapshots}
            for snap in fresh:
                mechanism_cache[snap['source']] = mechanism_matches(snap)
                related = [r for records in private_routes.values() for r in records
                           if r['source'] == snap['source']]
                hints=[path for t in targets if t['source']==snap['source'] for path in t['paths']]
                scoped = {pid: [r for r in rows if r['source']==snap['source']]
                          for pid, rows in private_routes.items()}
                urgent = priority_paths(scoped, unanswered)
                retained = task_reference_paths(previous_libraries, task_evaluations, snap['source'], snap['commit'])
                if retained or urgent:
                    task_sources.add(snap['source'])
                retry = retries.get(snap['source'])
                retry_paths = reinvestigation_paths(retry, snap, previous.get(snap['source'], {})) if retry else []
                preferred_by_source[snap['source']] = list(dict.fromkeys(
                    retained+hints+urgent+retry_paths+evidence_paths(related, mechanism_cache[snap['source']])))[:24]
            for profile_id, records in [*channels.items(), *private_routes.items()]:
                for item in records:
                    if item['status'] == 'candidate':
                        gap_ids = {p['id'] for p in (prior_coverage or {}).get(profile_id, {}).get('pillars', [])
                                   if not p.get('screened_ideas')}
                        task_gaps = sum((profile_id, p['id']) in unanswered for p in item.get('matched_pillars', []))
                        gap_count = 10*task_gaps + sum(1+gap_weight(evolution or {}, profile_id, p['id'])
                                        for p in item.get('matched_pillars', []) if p['id'] in gap_ids)
                        value = (task_gaps, item.get('research_priority', 0), gap_count, len(item.get('matched_pillars', [])), item['score'])
                        ranked[item['source']] = max(ranked.get(item['source'], (0, 0, 0, 0, 0)), value)
            if isinstance(client, BudgetGitHub):
                client.phase = 'context'
            plan = context_plan(ranked, snapshots, len(snapshots), mechanisms=mechanism_cache)
            plan = fair_order(plan, context_memberships, [p['id'] for p in private_profiles], now.hour)
            plan.sort(key=lambda name: name not in task_sources)
            for name in plan:
                if name in packs or name in attempted_packs or len(packs) >= pack_limit:
                    continue
                snap = by_name[name]
                existing = previous.get(name, {}).get('context_pack')
                relevant = set(associations[name]) | context_memberships.get(name, set())
                keywords = sorted({k for p in [*profiles, *private_profiles]
                                   if p['id'] in relevant
                                   for k in [*p['keywords'], *(k for pillar in p.get('pillars', []) for k in pillar['keywords'])]})
                if '__exploration' in associations[name]:
                    keywords = sorted(set(keywords) | {k for spec in MECHANISMS.values() for k in spec['terms']})
                preferred = preferred_by_source.get(name, [])
                max_files = 8 if preferred else 4
                rebound = reuse_context(existing, previous.get(name, {}), snap, keywords, preferred, max_files)
                if rebound is not None:
                    packs[name] = rebound
                    rebound_count += 1
                    state[name]['context_pack'] = rebound
                    continue
                if (existing and existing.get('commit') == snap['commit']
                        and existing.get('format_version') == PACK_VERSION
                        and existing.get('selection_keywords') == keywords
                        and existing.get('preferred_paths', []) == preferred):
                    packs[name] = existing
                    same_commit_reuses += 1
                else:
                    if remaining() < max_files + 3:
                        break
                    attempted_packs.add(name)
                    try:
                        packs[name] = pack(client, name, snap['commit'], snap['entries'], keywords,
                                           max_chars=48_000 if preferred else 30_000,
                                           preferred_paths=preferred, max_files=max_files)
                        new_pack_count += 1
                    except BudgetExhausted:
                        break
                    except SourceError:
                        context_failures += 1
                        warnings.append({'source': name, 'warning': 'context_pack_unavailable'})
                    except (ValueError, KeyError, TypeError, AttributeError) as error:
                        errors.append({'source': name, 'error': failure_record(error, 'context_pack')})
                if name in packs:
                    state[name]['context_pack'] = packs[name]
                    if name in retries and packs[name].get('commit') == retries[name]['commit']:
                        snap['reinvestigation_key'] = retries[name]['key']
    snapshots.sort(key=lambda s: s['source'])
    channels = route(snapshots, profiles)
    stats = {'discovered': len(associations), 'accumulated_sources': len(state),
             'skipped_empty': skipped_count, 'cooldown_sources': len(cooling), 'analyzed': len(snapshots), 'changed_or_new': changed_count,
             'unchanged_tree_reused': reused_count, 'deferred_by_budget': max(0, len(associations)-len(attempted)) + len(quota_deferred),
             'exploratory_analyzed': sum(s['source'] in exploratory for s in snapshots),
             'packs': len(packs), 'new_context_packs': new_pack_count, 'sampled_sources': sum(not s.get('tree_evidence_complete', True) for s in snapshots),
             'failures': len(errors), 'warnings': len(warnings),
             'effective_api_budget': getattr(client, 'limit', None),
             'core_api_requests': getattr(client, 'core_calls', None),
             'search_api_requests': getattr(client, 'search_calls', None),
             'api_budget_remaining': int(remaining()) if remaining() != float('inf') else None,
             'unavailable_sources': sum(s.get('skip_reason', '').startswith('source_') for s in state.values()),
             'complete': not errors, 'api_requests': client.calls if type(getattr(client, 'calls', None)) is int else None}
    stats.update({'hacker_news_status': community['status'], 'hacker_news_requests': community['requests'],
                  'hacker_news_leads': len(community['leads']), 'hacker_news_cache_hits': community.get('cache_hits', 0),
                  'context_packs_rebound': rebound_count,
             'context_packs_same_commit_reused': same_commit_reuses,
             'cache_tree_entries_available': sum('entries' in p or 'entries_zlib_base64' in p for p in previous.values()),
             'cache_tree_entries_evicted': sum(bool(p.get('commit')) and 'entries' not in p and 'entries_zlib_base64' not in p for p in previous.values()),
             'cache_contexts_available': sum('context_pack' in p for p in previous.values()),
             'reinvestigation_sources_packed': sum(n in packs for n in retries),
             'analysis_core_requests': getattr(client, 'phase_calls', {}).get('analysis', 0),
             'context_core_requests': getattr(client, 'phase_calls', {}).get('context', 0),
             'context_reserved_requests': getattr(client, 'context_reserve', 0),
             'context_reservation_reclaimed_requests': reclaimed_requests,
             'context_pack_attempts': len(attempted_packs),
             'context_pack_failures': context_failures,
             'collection_elapsed_seconds': round(time.monotonic()-started, 3)})
    stats['context_selection_policy'] = 'reserved_context_task_gaps_reinvestigation_v3'
    report = {'schema_version': 2, 'stats': stats, 'channels': channels, 'context_packs': packs,
              'failures': errors, 'warnings': warnings, 'community': community}
    return report, state, snapshots


def persist(vault, report, state, snapshots, profiles, memory=None, leads=None,
            previous=None, metrics=None, archive=False, knowledge_context=None, consumer_baselines=None, previous_libraries=None, task_documents=None, library_feedback=None, coverage_targets=None, reinvestigation=None, previous_task_evaluations=None, previous_productivity=None):
    previous = expand_contexts(previous or {})
    if archive:
        report['stats']['archives_written'] = write_archives(vault, snapshots, previous or {})
    files = {'data/catalog.json': report, 'data/harvest-state.json': bounded_cache(state)}
    leads = [*active_leads(leads or []), *report.get('community', {}).get('leads', [])][:30]
    if report.get('community', {}).get('status') in ('available', 'partial'):
        files['data/hacker-news-signals.json'] = report['community']
    routes = route(snapshots, profiles)
    files['data/research-agenda.json'] = agenda_summary(profiles, routes)
    priorities={identity:{q['request']['pillar'] for q in doc.get('questions',[])}
                for identity,doc in (task_documents or {}).items()}
    for identity, pillar in uncovered_scopes(previous_libraries, profiles):
        priorities.setdefault(identity, set()).add(pillar)
    targets=validate_targets(coverage_targets or {},profiles)
    preferred_sources={p['id']:{t['source'] for t in targets if t['profile']==p['id']
                       and t['pillar'] in priorities.get(p['id'],())} for p in profiles}
    ideas = opportunities(profiles, snapshots, routes, memory=memory, leads=leads,
                          priority_pillars=priorities,priority_sources=preferred_sources)
    semantic_ok = True
    review = None
    if knowledge_context is not None:
        from semantic_filter import filter_or_quarantine
        files['data/research-opportunities-raw.json'] = ideas
        ideas, review = filter_or_quarantine(ideas, snapshots, profiles)
        files['data/semantic-review.json'] = review
        semantic_ok = review['status'] == 'available'
        report['stats']['semantic_filter_available'] = semantic_ok
        report['stats']['semantic_accepted'] = review['accepted']
        report['stats']['semantic_quarantined'] = len(review['quarantined'])
    files['data/research-reinvestigation.json'] = reinvestigation_queue(
        review, reinvestigation, profiles, snapshots, accepted_ideas=ideas)
    files['data/research-opportunities.json'] = ideas
    files['data/research-coverage.json'] = coverage_summary(profiles, routes, ideas, review)
    files['data/research-comparison-queue.json'] = comparison_queue(profiles, ideas, consumer_baselines or {})
    files.update(measurements(report['stats'], files['data/research-coverage.json'], ideas, review,
                              files['data/research-comparison-queue.json']))
    files.update(partition_outputs(profiles, routes, ideas, review,
                                   files['data/research-comparison-queue.json'], snapshots))
    # Pin the prior library once, preserving references absent from this round.
    library_count=0
    task_encoder=None
    if any(d.get('questions') for d in (task_documents or {}).values()):
        try:
            from semantic_filter import LocalEncoder
            task_encoder=LocalEncoder(os.environ['SEMANTIC_MODEL_DIR'])
        except Exception:
            pass
    citation_rejections=0
    for profile in profiles:
        path='data/profiles/'+profile['id']+'/library-index.json'
        old=(previous_libraries or {}).get(profile['id'],{})
        index=build_index(profile,ideas.get(profile['id'],{}),snapshots,old)
        health=library_health(index,snapshots)
        rejected={a['card_id'] for a in health['citation_audit'] if a['status']=='citation_mismatch'}
        index['cards']=[c for c in index['cards'] if c['id'] not in rejected]
        citation_rejections+=len(rejected)
        files[path]=index
        files['data/profiles/'+profile['id']+'/library-health.json']=health
        files['data/profiles/'+profile['id']+'/library-task-outcomes.json']=paired_trials(index,(library_feedback or {}).get(profile['id'],{}))
        document=(task_documents or {}).get(profile['id'])
        if document is not None:
            files['data/profiles/'+profile['id']+'/library-task-evaluation.json']=task_questions(index,document,task_encoder)
        for pillar in index['pillars']:
            files['data/profiles/'+profile['id']+'/library/'+pillar+'.json']=pillar_index(index,pillar)
        library_count+=len(index['cards'])
    libraries = {p['id']: files['data/profiles/'+p['id']+'/library-index.json'] for p in profiles}
    evaluations = {p['id']: files['data/profiles/'+p['id']+'/library-task-evaluation.json'] for p in profiles
                   if 'data/profiles/'+p['id']+'/library-task-evaluation.json' in files}
    files['data/research-productivity.json'] = productivity(libraries, evaluations,
        previous_task_evaluations or {}, previous_productivity, report['stats'])
    for key in ('new_evidence_identities', 'tasks_with_references', 'task_count', 'newly_answered_tasks', 'task_regressions'):
        report['stats'][key] = files['data/research-productivity.json'][key]
    report['stats']['library_cards']=library_count
    report['stats']['library_citation_rejections']=citation_rejections
    files['data/research-brief.json'] = brief(ideas, report.get('stats', {}))
    if archive:
        files['data/collection-metrics.json'] = collection_metrics(metrics, report['stats'], len(state))
        now = dt.datetime.now(dt.timezone.utc)
        run_id = os.getenv('GITHUB_RUN_ID', now.strftime('%H%M%S%f'))
        attempt = os.getenv('GITHUB_RUN_ATTEMPT', '1')
        if not run_id.isdigit() or not attempt.isdigit():
            raise ValueError('Invalid collection run identifier')
        files['data/runs/' + now.strftime('%Y-%m-%d/') + run_id + '-' + attempt + '.json'] = {
            'observed_at': now.isoformat(), 'stats': report['stats'],
            'discovered_sources': sorted(state),
            'sources': [{'source': snap['source'], 'commit': snap['commit'],
                         'archive_path': snap['archive_path']} for snap in snapshots],
            'failures': report.get('failures', []), 'warnings': report.get('warnings', []),
            'brief': files['data/research-brief.json']}

    for profile_id, records in routes.items():
        files['data/profiles/' + profile_id + '/candidates.json'] = records
    if archive:
        # Source archives contain complete collected excerpts. Avoid repeating
        # the same texts in a growing catalog that must fit one JSON blob.
        catalog = {k: v for k, v in report.items() if k != 'context_packs'}
        catalog['schema_version'] = 3
        catalog['context_pack_references'] = {name: state[name]['archive_path']
                                              for name in report.get('context_packs', {})}
        files['data/catalog.json'] = catalog
        count = save_outputs(vault, files)
        if knowledge_context is not None:
            from knowledge_store import KnowledgeStore
            from learning import build_knowledge
            old_graph, expected_active, *options = knowledge_context
            paused = bool(options and options[0])
            report['stats']['knowledge_learning_paused'] = paused
            if not paused and semantic_ok:
                candidate = build_knowledge(old_graph, profiles, ideas, snapshots, memory or [])
                KnowledgeStore(vault).publish(candidate, expected_active)
                report['stats']['knowledge_generation_saved'] = True
                report['stats']['knowledge_hypotheses'] = candidate['coverage']['hypotheses']
        return count
    return vault.save(files)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--catalog', default=str(Path(__file__).resolve().parents[1] / 'config' / 'catalog.json'))
    parser.add_argument('--out', required=True)
    parser.add_argument('--max-repos', type=int, default=500, choices=range(1, 501))
    parser.add_argument('--pack-limit', type=int, default=96, choices=range(0, 97))
    parser.add_argument('--api-budget', type=int, default=1000, choices=range(1, 1001))
    parser.add_argument('--search-size', type=int, default=100, choices=range(1, 101))
    parser.add_argument('--require-storage', action='store_true')
    args = parser.parse_args()
    stage = 'configuration'
    vault = None
    recovered = False
    diagnostic = None
    def heartbeat(status):
        if vault:
            vault.save({'data/collector-heartbeat.json': {'schema_version': 1, 'status': status,
                'observed_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                'run_id': os.getenv('GITHUB_RUN_ID', ''), 'stage': stage,
                'recovery_performed': recovered, 'failure': diagnostic}})
    try:
        config = json.loads(Path(args.catalog).read_text())
        validate(config)
        repo, token = os.getenv('VAULT_REPOSITORY', ''), os.getenv('VAULT_TOKEN', '')
        if bool(repo) != bool(token):
            raise SourceError('Both private storage secrets must be configured')
        stage = 'private_storage_setup'
        vault = Vault(repo, token) if repo else None
        heartbeat('running')
        stage = 'private_storage_read'
        previous = expand_contexts(vault.read('data/harvest-state.json', {}) if vault else {})
        previous_productivity = vault.read('data/research-productivity.json', {}) if vault else {}
        retry_history = vault.read('data/research-reinvestigation.json', {}) if vault else {}
        previous_review = vault.read('data/semantic-review.json', {}) if vault else {}
        community_previous = vault.read('data/hacker-news-signals.json', {}) if vault else {}
        profiles = (vault.read('profiles.json') or {}).get('profiles', []) if vault else []
        consumer_baselines = vault.read('data/research-consumer-baselines.json', {}) if vault else {}
        prior_coverage = vault.read('data/research-coverage.json', {}) if vault else {}
        evolution = vault.read('data/research-evolution.json', {}) if vault else {}
        if vault:
            validate({'profiles': profiles})
        library_ref=vault.revision() if vault else None
        previous_libraries={p['id']:vault.read('data/profiles/'+p['id']+'/library-index.json',{},ref=library_ref)
                            for p in profiles} if vault else {}
        task_evaluations={p['id']:vault.read('data/profiles/'+p['id']+'/library-task-evaluation.json',{},ref=library_ref)
                          for p in profiles} if vault else {}
        reinvestigation = reinvestigation_queue(previous_review, retry_history, profiles)
        library_feedback={p['id']:vault.read('data/profiles/'+p['id']+'/library-feedback.json',{},ref=library_ref) for p in profiles} if vault else {}
        license_document=vault.read('data/research-license-evidence.json',{}) if vault else {}
        coverage_targets=vault.read('data/research-targets.json',{}) if vault else {}
        task_documents={p['id']:vault.read('data/profiles/'+p['id']+'/library-task-questions.json',{'profile':p['id'],'questions':[]},ref=library_ref) for p in profiles} if vault else {}
        leads = active_leads(vault.read('data/research-leads.json', []) if vault else [])
        memory = vault.read('data/research-decisions.json', []) if vault else []
        validate_inputs(leads, memory)
        knowledge_context = None
        graph = {}
        if vault:
            from knowledge_store import KnowledgeStore
            store = KnowledgeStore(vault)
            graph, pointer, _, degraded = store.load()
            if degraded:
                store.restore(expected_active=pointer['active'])
                recovered = True
                graph, pointer, _, degraded = store.load()
            paused = bool(pointer and pointer.get('learning_paused'))
            if paused:
                memory = graph['decisions']
            knowledge_context = (graph, pointer['active'] if pointer else None, paused)
        stage = 'public_discovery'
        client = BudgetGitHub(os.getenv('GH_TOKEN', ''), limit=args.api_budget)
        client.fit_available_quota()
        if client.limit - client.core_calls < 4:
            heartbeat('waiting_for_quota')
            print(json.dumps({'status': 'waiting_for_quota', 'storage': 'unchanged',
                              'core_quota_remaining': client.limit-client.core_calls}))
            return int(args.require_storage and not vault)
        search_page = dt.datetime.now(dt.timezone.utc).hour % 5 + 1
        report, state, snapshots = harvest(client, config, previous, args.max_repos, args.pack_limit,
                                          routing_profiles=profiles, leads=leads, search_size=args.search_size, search_page=search_page,
                                          knowledge=graph, prior_coverage=prior_coverage, evolution=evolution,
                                          coverage_targets=coverage_targets,previous_libraries=previous_libraries,license_document=license_document,task_evaluations=task_evaluations,community_previous=community_previous,reinvestigation=reinvestigation)
        folder = Path(args.out)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'catalog.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        storage = 'not_configured'
        if vault:
            stage = 'private_storage_write'
            metrics = vault.read('data/collection-metrics.json', {})
            persist(vault, report, state, snapshots, profiles, memory=memory, leads=leads,
                    previous=previous, metrics=metrics, archive=True, knowledge_context=knowledge_context,
                    consumer_baselines=consumer_baselines, previous_libraries=previous_libraries,task_documents=task_documents,library_feedback=library_feedback,coverage_targets=coverage_targets, reinvestigation=reinvestigation,
                    previous_task_evaluations=task_evaluations,previous_productivity=previous_productivity)
            storage = 'saved_privately'
            heartbeat('saved' if report['stats']['complete'] and report['stats'].get('semantic_filter_available', True) else 'failed')
        # The only normal public log output: aggregate counts, never private identities.
        summary = {**report['stats'], 'storage': storage}
        print(json.dumps(summary, sort_keys=True))
        if summary_path := os.getenv('GITHUB_STEP_SUMMARY'):
            Path(summary_path).write_text('Collector aggregate counts (no source content or private profiles):\n\n```json\n'
                                          + json.dumps(summary, indent=2) + '\n```\n')
        return int(not report['stats']['complete'] or not report['stats'].get('semantic_filter_available', True)
                   or (args.require_storage and not vault))
    except (SourceError, ValueError, OSError, KeyError, TypeError, AttributeError) as error:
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
        diagnostic = failure_record(error, stage)
        if code == 'unclassified':
            code = diagnostic['code']
        try:
            heartbeat('failed')
            run = os.getenv('GITHUB_RUN_ID', '')
            if vault and run.isdigit():
                vault.save({'data/failures/' + run + '.json': diagnostic})
        except (SourceError, ValueError, OSError, KeyError, TypeError):
            pass
        print(json.dumps({'stage': stage, 'error': code, 'diagnostic': diagnostic, 'storage': 'not_saved'}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())



