"""Create bounded, source-aware context without executing downloaded code."""
import ast
import hashlib
from pathlib import PurePosixPath
import re
from radar import safe_source_path, SourceError, BudgetExhausted

PACK_VERSION = 1
CODE = {'.py', '.rs', '.ts', '.tsx', '.js', '.jsx', '.go', '.cs', '.ps1', '.sh', '.c', '.h', '.cpp'}
OMIT = {'node_modules', 'vendor', 'dist', 'build', 'target', 'assets', 'media', '.git', 'fixtures', '__snapshots__'}
SECRET = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}|\bAKIA[A-Z0-9]{16}\b')


def eligible(path):
    try:
        safe_source_path(path)
    except ValueError:
        return False
    p = PurePosixPath(path)
    return (p.suffix.lower() in CODE and not any(x in OMIT for x in p.parts)
            and not p.name.lower().endswith(('.min.js', '.d.ts', '.generated.ts'))
            and not any(x.startswith('.env') for x in p.parts))


def select(entries, keywords, limit=4):
    """Prioritize relevant implementations, retaining a test when possible."""
    regular = [e['path'] for e in entries if e.get('type') == 'blob'
               and e.get('mode') in ('100644', '100755') and e.get('size', 0) <= 150_000
               and eligible(e['path'])]
    def rank(path):
        low = path.lower()
        matches = sum(k.lower() in low for k in keywords)
        return (-matches, '/test' in '/' + low or '.test.' in low or '.spec.' in low,
                len(PurePosixPath(path).parts), path)
    ranked = sorted(regular, key=rank)
    chosen = ranked[:limit]
    tests = [p for p in ranked if re.search(r'(^|/)(tests?|__tests__)/|[._](test|spec)\.', p)]
    if tests and limit > 1 and not any(p in tests for p in chosen):
        chosen = chosen[:limit-1] + tests[:1]
    return chosen


def symbols(path, text):
    if path.endswith('.py'):
        try:
            tree = ast.parse(text)
            return [{'name': n.name, 'line': n.lineno, 'kind': type(n).__name__}
                    for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))][:60]
        except SyntaxError:
            return []
    pattern = re.compile(r'^\s*(?:export\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(fn|function|class|interface|struct|enum|def)\s+([A-Za-z_][A-Za-z_0-9]*)')
    return [{'name': m.group(2), 'line': number, 'kind': m.group(1)}
            for number, line in enumerate(text.splitlines(), 1) if (m := pattern.match(line))][:60]


def pack(client, name, commit, entries, keywords, max_chars=30_000):
    licenses = [e['path'] for e in entries if '/' not in e['path']
                and e.get('mode') in ('100644', '100755')
                and re.match(r'^(license|copying|notice)(\.|$)', e['path'], re.I)]
    if not licenses:
        raise SourceError('Root license unavailable; source packing blocked')
    chosen = select(entries, keywords)
    documents, skipped, used = [], [], 0
    # A bounded reference pack is for review, not a redistributable licensed bundle.
    # Full notices remain in source; export_bundle provides complete license copies.
    for path in sorted(set(licenses[:3] + chosen)):
        try:
            raw = client.file(name, path, commit)
            if len(raw) > 200_000 or b'\0' in raw:
                skipped.append({'path': path, 'reason': 'binary_or_size_limit'})
                continue
            text = raw.decode('utf-8')
            if SECRET.search(text):
                skipped.append({'path': path, 'reason': 'credential_pattern'})
                continue
            available = min(8_000, max_chars - used)
            if available <= 0:
                skipped.append({'path': path, 'reason': 'context_budget'})
                continue
            excerpt = text[:available]
            used += len(excerpt)
            documents.append({'path': path, 'source_url': f'https://github.com/{name}/blob/{commit}/{path}',
                              'sha256': hashlib.sha256(raw).hexdigest(), 'source_bytes': len(raw),
                              'excerpt_chars': len(excerpt), 'truncated': len(text) > len(excerpt),
                              'symbols': symbols(path, text), 'text': excerpt})
        except BudgetExhausted:
            raise
        except (SourceError, UnicodeDecodeError):
            skipped.append({'path': path, 'reason': 'unavailable_or_non_utf8'})
    return {'source': name, 'commit': commit, 'format_version': PACK_VERSION,
            'selection_keywords': sorted(set(keywords)), 'external_untrusted_reference': True,
            'integration_approved': False, 'license_review_required': True,
            'characters': used, 'estimated_tokens_chars_div_4': (used + 3)//4,
            'token_estimate_is_exact': False, 'files': documents, 'skipped': skipped}

