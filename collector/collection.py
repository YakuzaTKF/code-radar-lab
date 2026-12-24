"""Large-source sampling and durable private evidence; never executes sources."""
import base64
import datetime as dt
import hashlib
import json
import re
import zlib

from context_pack import OMIT, eligible
from radar import SourceError, safe_source_path

TREE_VERSION = 3


class SourceSkipped(SourceError):
    """A verified empty source has no code to collect."""


def source_tree(client, name, commit, max_calls=24, max_entries=16_000):
    endpoint = '/repos/' + name + '/git/trees/'
    try:
        result = client.get(endpoint + commit, {'recursive': '1'})
        blobs = result.get('tree', [])
        if not result.get('truncated') and len(blobs) <= max_entries:
            return [{k: e[k] for k in ('path', 'type', 'mode', 'size', 'sha') if k in e}
                    for e in blobs if e.get('type') == 'blob'], True
    except SourceError as error:
        if str(error) != 'API response exceeds limit':
            raise
    # A recursive response may exceed either GitHub's or our response limit.
    # Inspect bounded subtrees, prioritizing implementations; never claim this
    # intentionally sampled view is a complete repository tree.
    pending, entries, calls = [('', commit)], [], 0
    while pending and calls < max_calls and len(entries) < max_entries:
        prefix, sha = pending.pop(0)
        calls += 1
        try:
            tree = client.get(endpoint + sha)
        except SourceError as error:
            if str(error) == 'API response exceeds limit':
                continue
            raise
        for item in tree.get('tree', []):
            path = prefix + item.get('path', '')
            try:
                safe_source_path(path)
            except ValueError:
                continue
            if item.get('type') == 'tree':
                if not any(p in OMIT or p.startswith('.env') for p in path.split('/')):
                    pending.append((path + '/', item['sha']))
            elif item.get('type') == 'blob' and (
                    eligible(path) or path.startswith('.github/workflows/')
                    or ('/' not in path and re.match(r'^(license|notice|copying|readme)(\.|$)', path, re.I))):
                entries.append({**{k: item[k] for k in ('type', 'mode', 'size', 'sha') if k in item}, 'path': path})
                if len(entries) == max_entries:
                    break
        pending.sort(key=lambda pair: (not any(p in ('src', 'lib', 'packages', 'apps', 'tests', '.github')
                                               for p in pair[0].split('/')), pair[0].count('/'), pair[0]))
    return entries, False


def archive_path(snapshot):
    if not re.fullmatch(r'[0-9a-f]{40}', snapshot['commit']):
        raise ValueError('Archive requires exact source commit')
    source_id = hashlib.sha256(snapshot['source'].lower().encode()).hexdigest()[:24]
    return 'data/sources/' + source_id + '/' + snapshot['commit'] + '.json'


def archive_payload(snapshot):
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return {'schema_version': 1, 'encoding': 'zlib+base64', 'uncompressed_bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'snapshot_zlib_base64': base64.b64encode(zlib.compress(raw)).decode('ascii')}


def bounded_cache(state, max_bytes=1_400_000):
    """Keep all discovery timestamps; evict only reproducible cache bytes.

    Full evidence is archived separately before this cache is committed.
    """
    from research_state import compress_contexts
    compact = compress_contexts(state)
    sizes = {n: len(json.dumps(v, ensure_ascii=False).encode()) for n, v in compact.items()}
    total = sum(sizes.values())
    for name in sorted(compact, key=lambda n: (compact[n].get('observed_at', ''), n)):
        if total <= max_bytes:
            break
        item = compact[name]
        if 'entries_zlib_base64' not in item and 'context_zlib_base64' not in item:
            continue
        marker = {k: item[k] for k in ('source', 'commit', 'observed_at', 'archive_path', 'routed_profiles') if k in item}
        compact[name] = marker
        total -= sizes[name] - len(json.dumps(marker, ensure_ascii=False).encode())
    # The discovery working set is bounded independently of permanent archives.
    # Old references remain recoverable through immutable run manifests.
    for name in sorted(compact, key=lambda n: (compact[n].get('observed_at', ''), n)):
        if len(compact) <= 5000:
            break
        if compact[name].get('archive_path') or not compact[name].get('commit'):
            del compact[name]
    if len(json.dumps(compact, ensure_ascii=False).encode()) > 5_000_000:
        raise SourceError('Discovery index exceeds format limit')
    return compact


def write_archives(vault, snapshots, previous):
    """Small atomic batches; a failed batch prevents advancing the main index."""
    batch, size, saved = {}, 0, 0
    for snapshot in snapshots:
        path = archive_path(snapshot)
        snapshot['archive_path'] = path
        old = previous.get(snapshot['source'], {})
        if old.get('commit') == snapshot['commit'] and old.get('archive_path') == path:
            # Later context selection may add evidence at the same commit.
            if old.get('context_pack') == snapshot.get('context_pack'):
                continue
        payload = archive_payload(snapshot)
        cost = len(json.dumps(payload).encode())
        if cost > 4_000_000:
            raise SourceError('Source archive exceeds batch limit')
        if batch and (size + cost > 4_000_000 or len(batch) >= 20):
            vault.save(batch)
            saved += len(batch)
            batch, size = {}, 0
        batch[path], size = payload, size + cost
    if batch:
        vault.save(batch)
        saved += len(batch)
    return saved


def collection_metrics(previous, stats, source_count, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    day = now.date().isoformat()
    result = dict(previous or {})
    days = dict(result.get('days', {}))
    today = dict(days.get(day, {}))
    for key, value in {'runs': 1, 'analyzed': stats['analyzed'],
                       'changed_or_new': stats['changed_or_new'], 'packs': stats['packs'],
                       'new_context_packs': stats.get('new_context_packs', 0),
                       'semantic_accepted': stats.get('semantic_accepted', 0),
                       'semantic_quarantined': stats.get('semantic_quarantined', 0),
                       'new_evidence_identities': stats.get('new_evidence_identities', 0),
                       'newly_answered_tasks': stats.get('newly_answered_tasks', 0),
                       'task_regressions': stats.get('task_regressions', 0),
                       'context_core_requests': stats.get('context_core_requests', 0),
                       'analysis_core_requests': stats.get('analysis_core_requests', 0),
                       'failures': stats['failures'], 'api_requests': stats.get('api_requests') or 0}.items():
        today[key] = today.get(key, 0) + value
    days[day] = today
    result.update(schema_version=1, tracked_sources=source_count, last_run=now.isoformat(),
                  days=dict(sorted(days.items())[-90:]))
    return result


def save_outputs(vault, files):
    """Publish large outputs in bounded batches; advance run/cache last."""
    final = {path: value for path, value in files.items() if path.startswith('data/runs/')
             or path in ('data/harvest-state.json', 'data/collection-metrics.json', 'data/research-brief.json')}
    batches, batch, size = [], {}, 0
    for path, value in files.items():
        if path in final:
            continue
        cost = len(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()) + 1
        if cost > 4_900_000:
            raise SourceError('Storage byte budget exceeded')
        if batch and (size + cost > 4_900_000 or len(batch) >= 30):
            batches.append(batch)
            batch, size = {}, 0
        batch[path], size = value, size + cost
    final_cost = sum(len(json.dumps(v, ensure_ascii=False, separators=(',', ':')).encode())+1 for v in final.values())
    if final_cost > 4_900_000:
        raise SourceError('Storage byte budget exceeded')
    if batch and size + final_cost <= 4_900_000 and len(batch) + len(final) <= 35:
        batch.update(final)
        batches.append(batch)
    else:
        if batch:
            batches.append(batch)
        if final:
            batches.append(final)
    for batch in batches:
        vault.save(batch)
    return len(files)
