"""Automatic evidence checks and gap targeting; no semantic or product certification."""
import datetime as dt
import hashlib
import re
import time
from context_pack import eligible
from radar import REPO, SLUG
from research_library import validate_index, utc, digest


def validate_targets(document, profiles, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    rows = document.get('targets', [])
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('Invalid target budget')
    scopes = {p['id']: {x['id'] for x in p.get('pillars', [])} for p in profiles}
    valid = []
    for row in rows:
        if (row.get('profile') not in scopes or row.get('pillar') not in scopes[row['profile']]
                or not REPO.fullmatch(row.get('source', '')) or not isinstance(row.get('paths'), list)
                or not 1 <= len(row['paths']) <= 8 or not all(isinstance(p,str) and eligible(p) for p in row['paths'])):
            raise ValueError('Invalid scoped target')
        age = (now - utc(row['observed_at'])).total_seconds()
        if 0 <= age <= 30 * 86400:
            valid.append(row)
    return valid


def targeted_order(names, targets, libraries, previous, now, limit=12, task_evaluations=None):
    """Reserve a bounded lane for empty fronts, without overriding source cooldowns."""
    covered = {(profile, p) for profile, idx in libraries.items() for c in idx.get('cards', [])
        if 0 <= (now-utc(c['observed_at'])).total_seconds() <= 30*86400 for p in c['pillars']}
    unanswered=set()
    for profile,doc in (task_evaluations or {}).items():
        index=libraries.get(profile,{})
        if (doc.get('profile')!=profile or not index or doc.get('corpus_digest')!=digest(index)
                or not isinstance(doc.get('cases'),list) or len(doc['cases'])>20):continue
        unanswered.update((profile,c['pillar']) for c in doc['cases']
            if c.get('pillar') in index.get('pillars',[]) and c.get('status')=='insufficient_evidence')
    preferred = []
    for row in targets:
        name = row['source']
        observed = previous.get(name, {}).get('observed_at')
        existing_paths = {f['path'] for f in previous.get(name, {}).get('context_pack', {}).get('files', [])}
        newer_path_request = (bool(observed) and utc(row['observed_at']) > utc(observed)
                              and not set(row['paths']).issubset(existing_paths))
        if (((row['profile'], row['pillar']) not in covered or (row['profile'],row['pillar']) in unanswered)
                and name in names and name not in preferred
                and (not observed or (now-utc(observed)).total_seconds() >= 3600 or newer_path_request)):
            preferred.append(name)
    preferred = preferred[:min(limit, len(names))]
    return preferred + [n for n in names if n not in preferred]


def library_health(index, snapshots=(), now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    validate_index(index,index['profile'])
    fresh = [c for c in index['cards'] if 0 <= (now-utc(c['observed_at'])).total_seconds() <= 30*86400]
    fronts = []
    for p in index['pillars']:
        cards = [c for c in fresh if p in c['pillars']]
        fronts.append({'pillar':p,'references':len(cards),'distinct_sources':len({c['source'].lower() for c in cards}),
            'status':'evidence_available' if cards else 'evidence_gap'})
    by_key = {(s['source'].lower(),s['commit']):s for s in snapshots}
    audits = []
    for c in fresh:
        snapshot = by_key.get((c['source'].lower(),c['commit']))
        if snapshot is None:
            audits.append({'card_id':c['id'],'status':'retained_archive_not_rechecked_this_run'})
            continue
        files = {f['path']:f for f in snapshot.get('context_pack',{}).get('files',[])}
        checks = []
        for e in c['evidence']:
            f = files.get(e['path'],{})
            text = f.get('text','')
            start = e['start_line']-f.get('excerpt_start_line',1)
            lines = text.splitlines(keepends=True)
            offset = sum(len(line) for line in lines[:start]) if 0 <= start <= len(lines) else -1
            match = (offset >= 0 and text[offset:offset+len(e['text'])] == e['text']
                and f.get('sha256') == e['file_sha256']
                and hashlib.sha256(e['text'].encode()).hexdigest() == e['excerpt_sha256'])
            checks.append(match)
        audits.append({'card_id':c['id'],'status':'citation_matches_archived_excerpt' if checks and all(checks)
            else 'citation_mismatch','evidence_checks':checks})
    rejected={a['card_id'] for a in audits if a['status']=='citation_mismatch'}
    for front in fronts:
        supported=[c for c in fresh if front['pillar'] in c['pillars'] and c['id'] not in rejected]
        front.update(references=len(supported),distinct_sources=len({c['source'].lower() for c in supported}),
            status='evidence_available' if supported else 'evidence_gap')
    return {'schema_version':1,'profile':index['profile'],'observed_at':now.isoformat(),
        'scope':'single_profile_cumulative_fresh_library','pillars':fronts,'citation_audit':audits,
        'checked_cards':sum(a['status']!='retained_archive_not_rechecked_this_run' for a in audits),
        'citation_mismatches':sum(a['status']=='citation_mismatch' for a in audits),
        'method':'independent_code_path_text_line_and_hash_checks_not_independent_human_review',
        'semantic_correctness_verified':False,'product_benefit_verified':False}


def task_questions(index, document, encoder=None, now=None):
    """Observe real-task retrieval; unlabeled questions never become precision scores."""
    from research_library import retrieve, digest
    rows = document.get('questions',[])
    if document.get('profile') != index['profile'] or not isinstance(rows,list) or len(rows)>20:
        raise ValueError('Invalid task-question scope')
    consumer = index.get('consumer_repository','')
    prefix = 'https://github.com/'+consumer+'/'
    out = []
    for row in rows:
        suffix = row.get('task_url','').removeprefix(prefix)
        if not row.get('task_url','').startswith(prefix) or not re.fullmatch(r'(issues/[1-9][0-9]*|pull/[1-9][0-9]*|commit/[a-f0-9]{40})',suffix):
            raise ValueError('Task evidence must belong to the consumer')
        req = {**row['request'],'profile':index['profile']}
        started = time.perf_counter()
        result = retrieve(index,req,encoder,now=now)
        elapsed = round((time.perf_counter()-started)*1000, 3)
        out.append({'id':row['id'],'task_url':row['task_url'],'pillar':req['pillar'],
            'query_hash':digest(req),'status':result['status'],'returned':len(result['items']),
            'card_ids':[c['id'] for c in result['items']],'context_chars':result['chars'],
            'mode':result['retrieval_mode'],'diagnostic':result['diagnostic'],'latency_ms':elapsed,
            'labels_available':False,'semantic_correctness_verified':False})
    return {'schema_version':1,'profile':index['profile'],'corpus_digest':digest(index),'cases':out,
        'case_count':len(out),'questions_derived_from_actual_tasks':True,
        'unanswered_pillars':sorted({c['pillar'] for c in out if c['status']=='insufficient_evidence'}),
        'precision':None,'recall':None,'ai_task_benefit':None,'human_review_required':False,
        'meaning':'Automatic task-grounded retrieval observation; no independent labels or causal benefit.'}
