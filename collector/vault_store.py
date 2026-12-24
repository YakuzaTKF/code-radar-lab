"""Atomic JSON persistence to a private GitHub repository; never logs destinations."""
import base64
import json
import re
import time
import urllib.error
import urllib.request
from radar import REPO, NoRedirect, SourceError, MAX_RESPONSE


class Vault:
    def __init__(self, repository, token):
        if not REPO.fullmatch(repository) or not token:
            raise SourceError('Private storage credentials are incomplete')
        self.prefix = '/repos/' + repository
        self.token = token
        self.metadata = self.call('GET', self.prefix)
        if self.metadata.get('private') is not True:
            raise SourceError('Storage must be private')
        self.branch = self.metadata['default_branch']
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', self.branch):
            raise SourceError('Unsupported storage branch')

    def call(self, method, path, body=None):
        # Dedicated storage API. Remote source content never controls this host.
        if not path.startswith(self.prefix + '/') and path != self.prefix:
            raise SourceError('Storage path rejected')
        raw = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request('https://api.github.com' + path, data=raw, method=method,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                     'User-Agent': 'code-radar-lab', 'X-GitHub-Api-Version': '2022-11-28',
                     'Content-Type': 'application/json'})
        for attempt in range(3):
            try:
                with urllib.request.build_opener(NoRedirect).open(request, timeout=30) as response:
                    content = response.read(MAX_RESPONSE + 1)
                if len(content) > MAX_RESPONSE:
                    raise SourceError('Storage response exceeds limit')
                return json.loads(content)
            except urllib.error.HTTPError as error:
                # Retry only reads. Never blindly replay an ambiguous write.
                if method == 'GET' and error.code in (429,500,502,503,504) and attempt < 2:
                    delay = error.headers.get('Retry-After', str(attempt+1)) if error.headers else str(attempt+1)
                    if delay.isdigit() and int(delay) <= 10:
                        time.sleep(int(delay))
                        continue
                raise StorageHTTP(error.code) from None
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                if method == 'GET' and attempt < 2:
                    time.sleep(attempt+1)
                    continue
                raise SourceError('Storage request failed') from None

    def revision(self):
        return self.call('GET', self.prefix + '/git/ref/heads/' + self.branch)['object']['sha']

    def read(self, path, default=None, ref=None):
        from urllib.parse import quote
        self._data_path(path, readable=True)
        try:
            result = self.call('GET', self.prefix + '/contents/' + path + '?ref=' + quote(ref or self.branch, safe=''))
        except StorageHTTP as error:
            if error.status == 404:
                return default
            raise
        if result.get('size', 0) > 5_000_000:
            raise SourceError('Storage input exceeds format limits')
        # GitHub omits inline contents above 1 MB. Read that exact blob rather
        # than treating an otherwise valid incremental snapshot as malformed.
        if result.get('encoding') != 'base64':
            sha = result.get('sha', '')
            if not re.fullmatch(r'[0-9a-f]{40}', sha):
                raise SourceError('Storage input exceeds format limits')
            result = self.call('GET', self.prefix + '/git/blobs/' + sha)
            if result.get('encoding') != 'base64' or result.get('size', 0) > 5_000_000:
                raise SourceError('Storage input exceeds format limits')
        try:
            return json.loads(base64.b64decode(result['content']))
        except (ValueError, KeyError):
            raise SourceError('Storage input is invalid') from None

    @staticmethod
    def _data_path(path, readable=False):
        from radar import safe_source_path
        safe_source_path(path)
        if readable and path == 'profiles.json':
            return
        if not path.startswith('data/') or not path.endswith('.json'):
            raise SourceError('Storage write path rejected')

    def save(self, files, expected_head=None):
        if not files or len(files) > 35:
            raise SourceError('Storage file budget exceeded')
        elements = []
        total = 0
        for path, value in sorted(files.items()):
            self._data_path(path)
            content = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n'
            total += len(content.encode())
            elements.append({'path': path, 'mode': '100644', 'type': 'blob', 'content': content})
        if total > 5_000_000:
            raise SourceError('Storage byte budget exceeded')
        # Build a child of the observed head. A concurrent writer causes a rejected
        # non-fast-forward ref update, rather than overwriting their changes.
        head = self.revision()
        if expected_head is not None and head != expected_head:
            raise SourceError('Storage revision conflict')
        base = self.call('GET', self.prefix + '/git/commits/' + head)['tree']['sha']
        for attempt in range(2):
            tree = self.call('POST', self.prefix + '/git/trees', {'base_tree': base, 'tree': elements})['sha']
            commit = self.call('POST', self.prefix + '/git/commits', {
                'message': 'chore: update private research catalog', 'tree': tree, 'parents': [head]})['sha']
            try:
                self.call('PATCH', self.prefix + '/git/refs/heads/' + self.branch, {'sha': commit, 'force': False})
            except SourceError as error:
                # Reconcile the exact commit even when a ref rejection follows
                # an applied update. Never repeat an ambiguous mutation.
                latest=self.revision()
                if latest==commit:
                    self.last_saved_revision=commit
                    return len(files)
                if (not isinstance(error,StorageHTTP) or error.status!=422 or attempt
                        or expected_head is not None or latest==head):raise
                # A moved head (including a stale read after our prior batch)
                # may be reconciled only when every target path is unchanged.
                fresh=self.call('GET',self.prefix+'/git/commits/'+latest)['tree']['sha']
                before=self.call('GET',self.prefix+'/git/trees/'+base+'?recursive=1')
                after=self.call('GET',self.prefix+'/git/trees/'+fresh+'?recursive=1')
                if (before.get('truncated') or after.get('truncated')
                        or not isinstance(before.get('tree'),list) or not isinstance(after.get('tree'),list)):
                    raise SourceError('Storage revision conflict') from None
                def identities(document):
                    return {r['path']:(r.get('sha'),r.get('mode'),r.get('type')) for r in document.get('tree',[])}
                old_ids,new_ids=identities(before),identities(after)
                if any(old_ids.get(path)!=new_ids.get(path) for path in files):
                    raise SourceError('Storage revision conflict') from None
                head,base=latest,fresh
                continue
            self.last_saved_revision = commit
            return len(files)


class StorageHTTP(SourceError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'Private storage HTTP {status}')

