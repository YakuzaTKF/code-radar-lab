"""Authenticated read-only gateway. Keep storage credentials out of agent processes."""
import argparse
import datetime as dt
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import threading
import time

from radar import SLUG
from research_library import retrieve, pillar_index, utc
from dashboard import summarize

MAX_BODY = 8192


def validate_policy(policy):
    grants = policy.get('grants') if isinstance(policy, dict) else None
    if not isinstance(grants, list) or not 1 <= len(grants) <= 100:
        raise ValueError('Invalid gateway policy')
    seen = set()
    for g in grants:
        if (not isinstance(g, dict) or not re.fullmatch(r'[a-f0-9]{64}', g.get('token_sha256', ''))
                or g['token_sha256'] in seen or not isinstance(g.get('scopes'), dict) or not 1 <= len(g['scopes']) <= 20
                or type(g.get('requests_per_minute', 30)) is not int or not 1 <= g.get('requests_per_minute', 30) <= 60):
            raise ValueError('Invalid grant')
        seen.add(g['token_sha256'])
        utc(g['expires_at'])
        for profile, pillars in g['scopes'].items():
            if (not SLUG.fullmatch(profile) or not isinstance(pillars, list) or not 1 <= len(pillars) <= 24
                    or not all(isinstance(p, str) and SLUG.fullmatch(p) for p in pillars)):
                raise ValueError('Invalid scope')
    return policy


class Gateway:
    def __init__(self, policy, provider, encoder=None, clock=None):
        self.policy = validate_policy(policy)
        self.provider, self.encoder = provider, encoder
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self.windows = {}
        self.lock = threading.Lock()
        self.telemetry = {}
        self.global_window = (0, 0)

    def authenticate(self, authorization):
        if not isinstance(authorization, str) or not authorization.startswith('Bearer '):
            raise PermissionError('Unauthorized')
        token = authorization[7:]
        if not 32 <= len(token) <= 256:
            raise PermissionError('Unauthorized')
        digest = hashlib.sha256(token.encode()).hexdigest()
        grant = next((g for g in self.policy['grants'] if hmac.compare_digest(digest, g['token_sha256'])), None)
        if grant is None or utc(grant['expires_at']) <= self.clock():
            raise PermissionError('Unauthorized')
        return grant

    def dispatch(self, action, authorization, request):
        grant = self.authenticate(authorization)
        with self.lock:
            minute = int(time.monotonic() // 60)
            key = grant['token_sha256']
            old_minute, count = self.windows.get(key, (minute, 0))
            count = count if old_minute == minute else 0
            if count >= grant.get('requests_per_minute', 30):
                raise OverflowError('Rate limit')
            global_minute, global_count = self.global_window
            global_count = global_count if global_minute == minute else 0
            if global_count >= 120:
                raise OverflowError('Service rate limit')
            self.global_window = (minute, global_count+1)
            self.windows[key] = (minute, count+1)
        if action not in ('query', 'status') or not isinstance(request, dict):
            raise ValueError('Invalid request')
        profile, pillar = request.get('profile'), request.get('pillar')
        if profile not in grant['scopes'] or pillar not in grant['scopes'][profile]:
            raise PermissionError('Forbidden')
        allowed = {'profile', 'pillar'} if action == 'status' else {
            'profile', 'pillar', 'question', 'limit', 'max_chars', 'required_identifiers'}
        if set(request)-allowed:
            raise ValueError('Unknown request fields')
        # Authorization precedes every storage read. The caller never chooses a file/ref.
        started = time.monotonic()
        bundle = self.provider(profile, pillar)
        index = pillar_index(bundle['index'], pillar)
        if index['profile'] != profile:
            raise PermissionError('Storage scope mismatch')
        if action == 'status':
            result = summarize(index, bundle.get('health'), bundle.get('evaluation'), bundle.get('outcomes'), self.clock())
            service = bundle.get('service') or {}
            result['service'] = {k: service.get(k) for k in ('status', 'collector_attempt_age_seconds', 'last_private_save_age_seconds')}
            result['service']['alert_count'] = len(service.get('alerts', [])) if isinstance(service.get('alerts'), list) else None
            result['service']['scope'] = 'shared_service_health_no_project_content'
        else:
            request = dict(request)
            for key, default, cap in [('limit', 5, 5), ('max_chars', 12000, 12000)]:
                value = request.get(key, default)
                if type(value) is not int:
                    raise ValueError('Invalid budget')
                request[key] = min(value, cap)
            result = retrieve(index, request, self.encoder, now=self.clock())
        elapsed = round((time.monotonic()-started)*1000, 3)
        with self.lock:
            metrics = self.telemetry.setdefault((grant['token_sha256'], profile, pillar), {'requests': 0, 'latencies_ms': [], 'abstentions': 0})
            metrics['requests'] += 1
            metrics['latencies_ms'] = [*metrics['latencies_ms'], elapsed][-100:]
            metrics['abstentions'] += int(result.get('status') == 'insufficient_evidence')
            if action == 'status':
                values = sorted(metrics['latencies_ms'])
                result['gateway'] = {'scope': 'credential_project_pillar_since_process_start',
                    'requests': metrics['requests'], 'abstentions': metrics['abstentions'],
                    'p95_ms_last_100': values[max(0, math.ceil(.95*len(values))-1)],
                    'requests_per_minute_limit': grant.get('requests_per_minute', 30),
                    'billing_cost': None}
        result['library_revision'] = bundle.get('revision')
        if action == 'query':
            budget = request['max_chars']
            while len(json.dumps(result, ensure_ascii=False)) > budget and result['items']:
                result['items'].pop()
            if not result['items']:
                result['status'] = 'insufficient_evidence'
            for _ in range(3):
                result['chars'] = len(json.dumps(result, ensure_ascii=False))
        return result


class VaultProvider:
    def __init__(self, vault):
        self.vault = vault

    def __call__(self, profile, pillar):
        if not SLUG.fullmatch(profile) or not SLUG.fullmatch(pillar):
            raise ValueError('Invalid scope')
        ref = self.vault.revision()
        prefix = 'data/profiles/'+profile+'/'
        return {'revision': ref, 'index': self.vault.read(prefix+'library/'+pillar+'.json', ref=ref),
                'health': self.vault.read(prefix+'library-health.json', {}, ref=ref),
                'evaluation': self.vault.read(prefix+'library-task-evaluation.json', {}, ref=ref),
                'outcomes': self.vault.read(prefix+'library-verified-trials.json', {}, ref=ref),
                'service': self.vault.read('data/monitor-status.json', {}, ref=ref)}


def handler(gateway):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'CodeRadar'
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass  # Do not log tokens, questions, scopes or exception values.

        def respond(self, status, data, content_type='application/json'):
            raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(raw)
            self.close_connection = True

        def do_GET(self):
            files = {'/': ('dashboard.html', 'text/html; charset=utf-8'),
                     '/dashboard.js': ('dashboard.js', 'text/javascript; charset=utf-8')}
            if self.path in files:
                name, mime = files[self.path]
                self.respond(200, (Path(__file__).parent/'web'/name).read_bytes(), mime)
            else:
                self.respond(404, {'status': 'not_found'})

        def do_POST(self):
            try:
                gateway.authenticate(self.headers.get('Authorization'))
                if self.path not in ('/v1/query', '/v1/status'):
                    return self.respond(404, {'status': 'not_found'})
                if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type') != 'application/json':
                    return self.respond(400, {'status': 'invalid_request'})
                lengths = self.headers.get_all('Content-Length', [])
                if len(lengths) != 1 or not lengths[0].isdigit() or not 1 <= int(lengths[0]) <= MAX_BODY:
                    return self.respond(413, {'status': 'request_too_large'})
                request = json.loads(self.rfile.read(int(lengths[0])))
                result = gateway.dispatch(self.path.rsplit('/', 1)[1], self.headers.get('Authorization'), request)
                self.respond(200, result)
            except PermissionError:
                self.respond(403, {'status': 'access_denied'})
            except OverflowError:
                self.respond(429, {'status': 'rate_limited'})
            except (ValueError, KeyError, TypeError):
                self.respond(400, {'status': 'invalid_request'})
            except Exception:
                self.respond(503, {'status': 'library_unavailable'})
    return Handler


class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 8
    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--policy', required=True, help='Private operator-controlled JSON policy')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    from vault_store import Vault
    policy = json.loads(Path(args.policy).read_text())
    vault = Vault(os.environ['VAULT_REPOSITORY'], os.environ['VAULT_TOKEN'])
    encoder = None
    if os.environ.get('SEMANTIC_MODEL_DIR'):
        from semantic_filter import LocalEncoder
        encoder = LocalEncoder(os.environ['SEMANTIC_MODEL_DIR'])
    gateway = Gateway(policy, VaultProvider(vault), encoder)
    # Only a same-host private TLS proxy should expose this process to agents.
    BoundedServer(('127.0.0.1', args.port), handler(gateway)).serve_forever()


if __name__ == '__main__':
    main()
