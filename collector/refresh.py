"""Rebind exact unchanged blobs; never infer missing bytes or semantic approval."""
import copy
import hashlib
import json
import re
from pathlib import PurePosixPath

from context_pack import select, PACK_VERSION
from research_state import read_entries


def dependencies(entries, keywords, preferred, max_files):
    selected = select(entries, keywords, limit=max_files, preferred_paths=preferred)
    notices = [e['path'] for e in entries if '/' not in e['path'] and
               re.match(r'^(license|copying|notice)(\.|$)', e['path'], re.I)]
    manifests = [e['path'] for e in entries if PurePosixPath(e['path']).name.lower() in {
        'package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'cargo.toml',
        'cargo.lock', 'pyproject.toml', 'requirements.txt', 'go.mod', 'go.sum', 'pom.xml'}]
    paths = set(selected + notices + manifests)
    rows = sorted((e['path'], e.get('sha'), e.get('mode')) for e in entries if e['path'] in paths)
    if not rows or not all(isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha)
                           and mode in ('100644', '100755') for _, sha, mode in rows):
        return None
    return rows


def reuse_context(pack, previous, current, keywords, preferred, max_files):
    if (not pack or pack.get('format_version') != PACK_VERSION or
            pack.get('commit') != previous.get('commit') or current['commit'] == previous.get('commit') or
            pack.get('selection_keywords') != keywords or pack.get('preferred_paths', []) != preferred or
            not previous.get('tree_evidence_complete') or not current.get('tree_evidence_complete') or
            previous.get('metadata', {}).get('license') != current.get('metadata', {}).get('license')):
        return None
    before = dependencies(read_entries(previous), keywords, preferred, max_files)
    after = dependencies(current['entries'], keywords, preferred, max_files)
    if before is None or before != after:
        return None
    blobs = {e['path']: e.get('sha') for e in current['entries']}
    old_blobs = {e['path']: e.get('sha') for e in read_entries(previous)}
    for document in pack.get('files', []):
        path = document['path']
        if not blobs.get(path) or blobs[path] != old_blobs.get(path):
            return None
        if document.get('source_url') != 'https://github.com/'+current['source']+'/blob/'+previous['commit']+'/'+path:
            return None
    result = copy.deepcopy(pack)
    result['commit'] = current['commit']
    result['reused_from_commit'] = previous['commit']
    result['dependency_digest'] = hashlib.sha256(json.dumps(after).encode()).hexdigest()
    for document in result.get('files', []):
        document['source_url'] = 'https://github.com/'+current['source']+'/blob/'+current['commit']+'/'+document['path']
    return result
