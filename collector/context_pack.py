"""Create bounded, source-aware context without executing downloaded code."""
import ast
import hashlib
from pathlib import PurePosixPath
import re
from radar import safe_source_path, SourceError, BudgetExhausted

PACK_VERSION = 6
CODE = {'.py', '.rs', '.ts', '.tsx', '.js', '.mjs', '.cjs', '.jsx', '.go', '.cs', '.ps1', '.sh', '.c', '.h', '.cpp', '.sql', '.tf', '.yaml', '.yml'}
OMIT = {'node_modules', 'vendor', 'dist', 'build', 'target', 'assets', 'media', '.git', 'fixtures', '__snapshots__'}
SECRET = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}|\bAKIA[A-Z0-9]{16}\b')
TEST_PATH = re.compile(r'(^|/)(tests?|testing|__tests__|t/(?:unit|integration))/|[._](tests?|specs?)\.', re.I)


def eligible(path):
    try:
        safe_source_path(path)
    except ValueError:
        return False
    p = PurePosixPath(path)
    return (p.suffix.lower() in CODE and not any(x in OMIT for x in p.parts)
            and not p.name.lower().endswith(('.min.js', '.min.mjs', '.min.cjs', '.d.ts', '.generated.ts'))
            and not any(x.startswith('.env') for x in p.parts))


def select(entries, keywords, limit=4, preferred_paths=()):
    """Prioritize relevant implementations, retaining a test when possible."""
    regular = [e['path'] for e in entries if e.get('type') == 'blob'
               and e.get('mode') in ('100644', '100755') and e.get('size', 0) <= 150_000
               and eligible(e['path'])]
    def rank(path):
        low = path.lower()
        matches = sum(k.lower() in low for k in keywords)
        return (not implementation_document(path, 'implementation'), -matches, bool(TEST_PATH.search(path)),
                len(PurePosixPath(path).parts), path)
    preferred = {p: i for i, p in enumerate(preferred_paths[:24])}
    ranked = sorted(regular, key=lambda p: (p not in preferred, preferred.get(p, 25), rank(p)))
    chosen = ranked[:limit]
    implementation_stems = {PurePosixPath(p).stem.lower() for p in chosen if not TEST_PATH.search(p)}
    def test_rank(path):
        stem = re.sub(r'(^test_|_test$|[._](test|spec)$)', '', PurePosixPath(path).stem.lower())
        return (stem not in implementation_stems, -sum(s in path.lower() for s in implementation_stems), rank(path))
    tests = sorted((p for p in ranked if TEST_PATH.search(p)), key=test_rank)
    if tests and limit > 1 and not any(p in tests for p in chosen):
        chosen = chosen[:limit-1] + tests[:1]
    return chosen


def local_imports(path, text, entries):
    """Resolve only existing local Python modules; never fetch or execute dependencies."""
    if not path.endswith('.py'):
        return []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name.replace('.', '/') for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = PurePosixPath(path).parent
            for _ in range(max(0, node.level-1)):
                root = root.parent
            module = node.module.replace('.', '/')
            modules.append(str(root/module) if node.level else module)
    available = {e['path'] for e in entries if e.get('type') == 'blob'
                 and e.get('mode') in ('100644', '100755') and e.get('size', 0) <= 150_000
                 and eligible(e['path'])}
    candidates = [p for m in modules for p in (m+'.py', m+'/__init__.py', 'src/'+m+'.py')]
    return list(dict.fromkeys(p for p in candidates if p in available and p != path))[:2]


def implementation_document(path, mechanism):
    if not eligible(path) or TEST_PATH.search(path):
        return False
    parts = PurePosixPath(path).parts
    if any(p in {'eval', 'fixtures', 'regression', 'benchmarks', 'ISSUE_TEMPLATE'} for p in parts):
        return False
    if PurePosixPath(path).suffix.lower() in {'.yaml', '.yml'}:
        return mechanism == 'delivery-pipeline' and path.startswith('.github/workflows/')
    return True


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


def python_window(text, keywords, budget):
    """Choose existing complete function bytes, retaining original line offsets."""
    try:tree=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError):return None
    lines=text.splitlines(keepends=True);offsets=[0]
    for line in lines:offsets.append(offsets[-1]+len(line))
    candidates=[]
    for node in ast.walk(tree):
        if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
        start=min([node.lineno,*(d.lineno for d in node.decorator_list)])-1
        passage=text[offsets[start]:offsets[node.end_lineno]]
        if not 80<=len(passage)<=budget:continue
        low=passage.lower();hits=sum(k.lower() in low for k in keywords)
        if hits>=2:candidates.append((hits,-len(passage),-start,offsets[start],passage))
    if not candidates:return None
    *_,start,passage=max(candidates)
    return start,passage


def pack(client, name, commit, entries, keywords, max_chars=30_000, preferred_paths=(), max_files=4):
    if not 1 <= max_files <= 8 or not 1 <= max_chars <= 48_000:
        raise ValueError('Invalid context budget')
    licenses = [e['path'] for e in entries if '/' not in e['path']
                and e.get('mode') in ('100644', '100755')
                and re.match(r'^(license|copying|notice)(\.|$)', e['path'], re.I)]
    if not licenses:
        raise SourceError('Root license unavailable; source packing blocked')
    selected = select(entries, keywords, limit=max_files, preferred_paths=preferred_paths)
    chosen = list(selected)
    # Reserve two bounded slots for local dependencies in deeper packs.
    dependency_slots = 2 if max_files == 8 else 0
    if dependency_slots:
        tests = [p for p in chosen if TEST_PATH.search(p)]
        chosen = [p for p in chosen if p not in tests][:max_files-dependency_slots-len(tests[:1])] + tests[:1]
    documents, skipped, used = [], [], 0
    # A bounded reference pack is for review, not a redistributable licensed bundle.
    # Full notices remain in source; export_bundle provides complete license copies.
    queue = list(dict.fromkeys(sorted(licenses[:3]) + chosen))
    dependency_count = 0
    for position, path in enumerate(queue):
        try:
            raw = client.file(name, path, commit)
            if len(raw) > 200_000 or b'\0' in raw:
                skipped.append({'path': path, 'reason': 'binary_or_size_limit'})
                continue
            text = raw.decode('utf-8')
            if SECRET.search(text):
                skipped.append({'path': path, 'reason': 'credential_pattern'})
                continue
            if eligible(path) and dependency_count < dependency_slots:
                for imported in local_imports(path, text, entries):
                    if (imported not in queue and dependency_count < dependency_slots
                            and sum(eligible(p) for p in queue) < max_files):
                        queue.append(imported)
                        dependency_count += 1
            if position == len(queue)-1:
                capacity = max_files-sum(eligible(p) for p in queue)
                queue.extend([p for p in selected if p not in queue][:max(0, capacity)])
            remaining_files = max(1, len(queue)-position)
            available = min(8_000, max_chars-used, max(1, (max_chars-used)//remaining_files))
            if available <= 0:
                skipped.append({'path': path, 'reason': 'context_budget'})
                continue
            start = 0
            section=python_window(text,keywords,available) if path.endswith('.py') and len(text)>available else None
            if section is not None:
                start,excerpt=section
            elif eligible(path) and len(text) > available:
                # Read a bounded window around relevant implementation identifiers,
                # including some preceding context, rather than only file headers.
                low = text.lower()
                hits = [low.find(k.lower()) for k in keywords[:40] if k.lower() in low]
                if hits:
                    start = max(0, min(hits) - min(1000, available // 4))
                    start = text.rfind('\n', 0, start) + 1
                excerpt=text[start:start+available]
            else:excerpt=text[:available]
            used += len(excerpt)
            documents.append({'path': path, 'source_url': f'https://github.com/{name}/blob/{commit}/{path}',
                              'sha256': hashlib.sha256(raw).hexdigest(), 'source_bytes': len(raw),
                              'excerpt_chars': len(excerpt), 'truncated': len(text) > len(excerpt),
                              'excerpt_start_line': text.count('\n', 0, start) + 1,
                              'symbols': symbols(path, text), 'text': excerpt})
        except BudgetExhausted:
            raise
        except (SourceError, UnicodeDecodeError):
            skipped.append({'path': path, 'reason': 'unavailable_or_non_utf8'})
    return {'source': name, 'commit': commit, 'format_version': PACK_VERSION,
            'selection_keywords': sorted(set(keywords)), 'external_untrusted_reference': True,
            'preferred_paths': list(dict.fromkeys(preferred_paths))[:24],
            'integration_approved': False, 'license_review_required': True,
            'characters': used, 'estimated_tokens_chars_div_4': (used + 3)//4,
            'token_estimate_is_exact': False, 'files': documents, 'skipped': skipped}


