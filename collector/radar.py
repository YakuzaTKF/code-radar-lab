#!/usr/bin/env python3
"""Bounded public-source discovery. Python standard library only."""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REPO = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
SLUG = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')
MAX_RESPONSE = 8_000_000


class SourceError(Exception):
    pass


class BudgetExhausted(SourceError):
    pass


class SourceHTTP(SourceError):
    def __init__(self, host, status):
        self.status = status
        super().__init__(f'{host}: HTTP {status}')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(host, path, token='', params=None, before_request=None):
    if host not in ('api.github.com', 'api.x.com') or not path.startswith('/'):
        raise ValueError('Unapproved API destination')
    url = 'https://' + host + path
    if params:
        url += '?' + urllib.parse.urlencode(params)
    headers = {'User-Agent': 'code-radar-lab', 'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if host == 'api.github.com':
        headers['X-GitHub-Api-Version'] = '2022-11-28'
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        if before_request:
            before_request(path)
        try:
            with opener.open(urllib.request.Request(url, headers=headers), timeout=30) as response:
                data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise SourceError('API response exceeds limit')
            return json.loads(data)
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503, 504) and attempt < 2:
                delay = error.headers.get('Retry-After', '2')
                if delay.isdigit() and int(delay) <= 10:
                    time.sleep(int(delay))
                    continue
            # Do not echo response bodies, queries or credentials to CI logs.
            raise SourceHTTP(host, error.code) from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt < 2:
                time.sleep(attempt+1)
                continue
            raise SourceError(f'{host}: network or invalid response') from None
    raise SourceError('Retry budget exhausted')


class GitHub:
    def __init__(self, token=''):
        self.token = token

    def get(self, path, params=None):
        return request_json('api.github.com', path, self.token, params)

    def public_repo(self, name):
        if not REPO.fullmatch(name):
            raise ValueError('Invalid repository name')
        repo = self.get('/repos/' + name)
        if repo.get('private') is not False or repo.get('visibility') != 'public':
            raise SourceError('Only public source repositories may be collected')
        return repo

    def file(self, name, path, commit):
        result = self.get('/repos/' + name + '/contents/' + urllib.parse.quote(path, safe='/'), {'ref': commit})
        if result.get('encoding') != 'base64' or result.get('size', 0) > 200_000:
            raise SourceError('Unsupported source file')
        return base64.b64decode(result['content'], validate=False)


def validate(config):
    profiles = config.get('profiles', [])
    ids = [p.get('id', '') for p in profiles]
    if not profiles or len(profiles) > 20 or len(set(ids)) != len(ids) or not all(SLUG.fullmatch(s) for s in ids):
        raise ValueError('Use 1-20 unique profile IDs containing lowercase letters, numbers, _ or -')
    for p in profiles:
        from research import validate_research
        validate_research(p)
        if len(p.get('queries', [])) > 3 or len(p.get('seeds', [])) > 10:
            raise ValueError('Profile query/seed budget exceeded')
        if not all(REPO.fullmatch(s) for s in p.get('seeds', [])):
            raise ValueError('Invalid seed repository')
        if not p.get('keywords'):
            raise ValueError('Every profile needs relevance keywords')
    return profiles


def assess(repo, paths, profile, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    text = ' '.join([repo.get('description') or '', repo.get('language') or '', *repo.get('topics', []), *paths]).lower()
    hits = sorted({k for k in profile['keywords'] if k.lower() in text})
    license_id = (repo.get('license') or {}).get('spdx_id', 'NOASSERTION')
    ci = any(p.startswith('.github/workflows/') for p in paths)
    tests = any(re.search(r'(^|/)(tests?|__tests__)(/|\.)|(_test|\.test|\.spec)\.', p, re.I) for p in paths)
    license_files = [p for p in paths if '/' not in p and re.match(r'^(license|copying)(\.|$)', p, re.I)]
    pushed = dt.datetime.fromisoformat(repo['pushed_at'].replace('Z', '+00:00'))
    recent = (now - pushed).days <= 365
    reasons = []
    if repo.get('archived') or repo.get('disabled'):
        reasons.append('inactive_repository')
    from license_policy import RESEARCH_LICENSES
    if license_id not in profile.get('allowed_licenses', RESEARCH_LICENSES):
        reasons.append('license_requires_review')
    if not license_files:
        reasons.append('missing_root_license')
    if not hits:
        reasons.append('no_relevance_match')
    if not ci:
        reasons.append('no_ci_evidence')
    if not tests:
        reasons.append('no_test_path_evidence')
    if not recent:
        reasons.append('stale_source')
    score = min(len(hits), 5) * 10 + 15 * ci + 15 * tests + 10 * recent + 10 * bool(license_files)
    source_extensions = {'.py', '.rs', '.ts', '.tsx', '.js', '.jsx', '.go', '.c', '.cpp', '.h', '.cs', '.ps1', '.sh', '.md'}
    candidates = sorted((p for p in paths
                         if PurePosixPath(p).suffix.lower() in source_extensions
                         and PurePosixPath(p).name.lower() not in ('agents.md', 'claude.md')
                         and not any(part in ('node_modules', 'vendor', 'dist', 'build', 'media', 'assets') for part in PurePosixPath(p).parts)
                         and any(k.lower() in p.lower() for k in profile['keywords'])),
                        key=lambda p: (PurePosixPath(p).suffix.lower() == '.md', p))[:20]
    return {'status': 'candidate' if not reasons else 'review', 'score': score,
            'reasons': reasons, 'keyword_matches': hits, 'license': license_id,
            'license_files': license_files, 'ci_paths_present': ci, 'test_paths_present': tests,
            'tests_executed': False, 'suggested_paths': candidates,
            'integration_approved': False}


def snapshot(client, name):
    repo = client.public_repo(name)
    commit = client.get('/repos/' + name + '/commits/' + urllib.parse.quote(repo['default_branch'], safe=''))['sha']
    tree = client.get('/repos/' + name + '/git/trees/' + commit, {'recursive': '1'})
    if tree.get('truncated'):
        raise SourceError('Incomplete tree; source requires separate review')
    paths = [x['path'] for x in tree.get('tree', []) if x['type'] == 'blob']
    return repo, commit, paths


def collect(config, out, client):
    profiles = validate(config)
    out.mkdir(parents=True, exist_ok=True)
    cache, failures, total = {}, [], 0
    for profile in profiles:
        names = set(profile.get('seeds', []))
        for query in profile.get('queries', []):
            try:
                result = client.get('/search/repositories', {'q': query + ' is:public archived:false', 'per_page': 5, 'sort': 'updated'})
                names.update(r['full_name'] for r in result.get('items', []))
                if result.get('incomplete_results'):
                    failures.append({'profile': profile['id'], 'error': 'incomplete_search'})
            except SourceError as error:
                failures.append({'profile': profile['id'], 'error': str(error)})
        records = []
        seeds = sorted(set(profile.get('seeds', [])))
        selected = seeds + sorted(names - set(seeds))
        for name in selected[:15]:
            try:
                if name not in cache:
                    cache[name] = snapshot(client, name)
                repo, commit, paths = cache[name]
                record = {'source': name, 'url': 'https://github.com/' + name,
                          'commit': commit, 'profile': profile['id'],
                          'collected_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                          **assess(repo, paths, profile)}
                records.append(record)
            except SourceError as error:
                failures.append({'profile': profile['id'], 'source': name, 'error': str(error)})
        records.sort(key=lambda r: (r['status'] != 'candidate', -r['score'], r['source']))
        folder = out / profile['id']
        folder.mkdir(exist_ok=True)
        (folder / 'candidates.json').write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n')
        total += len(records)
    manifest = {'schema_version': 1, 'records': total, 'failures': failures, 'complete': not failures}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def safe_source_path(path):
    p = PurePosixPath(path)
    if not path or p.is_absolute() or '..' in p.parts or '\\' in path or '.git' in p.parts:
        raise ValueError('Unsafe source path')
    return p


def export_bundle(client, name, commit, paths, destination):
    """Explicit selection only; no checkout, archive extraction or execution."""
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('An exact commit SHA is required')
    client.public_repo(name)
    tree = client.get('/repos/' + name + '/git/trees/' + commit, {'recursive': '1'})
    if tree.get('truncated'):
        raise SourceError('Incomplete source tree')
    entries = {x['path']: x for x in tree.get('tree', [])}
    licenses = [p for p in entries if '/' not in p and re.match(r'^(license|notice|copying)(\.|$)', p, re.I)]
    if not licenses:
        raise SourceError('No root license file; export blocked')
    selected = sorted(set(paths + licenses))
    if not paths or len(selected) > 30:
        raise ValueError('Select 1-30 files including license notices')
    files = []
    total = 0
    for path in selected:
        safe_source_path(path)
        entry = entries.get(path, {})
        if entry.get('mode') not in ('100644', '100755') or entry.get('type') != 'blob':
            raise SourceError('Only regular source files can be exported')
        content = client.file(name, path, commit)
        total += len(content)
        if total > 2_000_000:
            raise SourceError('Export exceeds byte budget')
        files.append((path, content))
    # Fresh destination prevents overwriting a prior selection or following existing symlinks.
    destination.mkdir(parents=True, exist_ok=False)
    provenance = []
    for path, content in files:
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        provenance.append({'path': path, 'sha256': hashlib.sha256(content).hexdigest()})
    (destination / 'PROVENANCE.json').write_text(json.dumps({'source': name, 'commit': commit,
        'files': provenance, 'review_required': True}, indent=2) + '\n')


def collect_x(config, out):
    token = os.getenv('X_BEARER_TOKEN', '')
    settings = config.get('x', {})
    if not settings.get('enabled'):
        return
    if not token:
        raise SourceError('X enabled but X_BEARER_TOKEN is absent')
    # Do not make paid API requests accidentally in a public workflow.
    if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('RADAR_PRIVATE_RUN') != 'true':
        raise SourceError('X collection requires private execution')
    queries = settings.get('queries', [])
    if len(queries) > 3:
        raise ValueError('X query budget exceeded')
    posts = {}
    for query in queries:
        result = request_json('api.x.com', '/2/tweets/search/recent', token, {
            'query': query, 'max_results': 10, 'tweet.fields': 'created_at,conversation_id,entities'})
        if result.get('errors'):
            raise SourceError('X returned a partial response')
        for post in result.get('data', []):
            posts[post['id']] = {'id': post['id'], 'url': 'https://x.com/i/status/' + post['id'],
                                 'conversation_id': post.get('conversation_id'),
                                 'created_at': post.get('created_at'),
                                 'links': [u.get('expanded_url') for u in post.get('entities', {}).get('urls', [])]}
    # Store IDs and reference links, not a redistributable copy of post text/profiles.
    (out / 'x-signals.json').write_text(json.dumps({'signals': list(posts.values()),
        'window': 'recent_7_days', 'pagination_truncated_by_budget': True}, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    scan = sub.add_parser('collect')
    scan.add_argument('--config', required=True)
    scan.add_argument('--out', required=True)
    export = sub.add_parser('export')
    export.add_argument('--repo', required=True)
    export.add_argument('--commit', required=True)
    export.add_argument('--path', action='append', required=True)
    export.add_argument('--out', required=True)
    args = parser.parse_args()
    client = GitHub(os.getenv('GH_TOKEN', ''))
    try:
        if args.command == 'export':
            export_bundle(client, args.repo, args.commit, args.path, Path(args.out))
        else:
            if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('RADAR_PRIVATE_RUN') != 'true':
                raise SourceError('Collection must run in a private workflow')
            config = json.loads(Path(args.config).read_text())
            result = collect(config, Path(args.out), client)
            collect_x(config, Path(args.out))
            print(f"Collected {result['records']} records; failures: {len(result['failures'])}")
            if not result['complete']:
                return 1
    except (SourceError, ValueError) as error:
        print(f'Collection stopped: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())


