"""Content-addressed generations. Structural validation is not semantic approval."""
import copy
import datetime as dt
import hashlib
import json
import re

from radar import SourceError, REPO, safe_source_path

POINTER = 'data/knowledge/current.json'
RECOVERY_POINTER = 'data/knowledge/recovery-pointer.json'
PREFIX = 'data/knowledge/snapshots/'
HEX = re.compile(r'[0-9a-f]{64}')
MAX_BYTES = 3_000_000


class KnowledgeIntegrityError(SourceError):
    """Invalid persisted data, distinct from temporary storage unavailability."""



def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def empty_state():
    return {'schema_version': 1, 'nodes': [], 'edges': [], 'decisions': [], 'experiments': [],
            'quality': {'semantic_approval': False, 'method': 'evidence_and_path_heuristics'}}


def validate_state(state):
    if not isinstance(state, dict) or state.get('schema_version') != 1:
        raise KnowledgeIntegrityError('Knowledge schema invalid')
    if len(canonical(state)) > MAX_BYTES:
        raise KnowledgeIntegrityError('Knowledge size limit exceeded')
    nodes, edges = state.get('nodes'), state.get('edges')
    if not isinstance(nodes, list) or len(nodes) > 10000 or not isinstance(edges, list) or len(edges) > 30000:
        raise KnowledgeIntegrityError('Knowledge graph limit exceeded')
    kinds = {'project', 'pillar', 'bottleneck', 'mechanism', 'hypothesis', 'source', 'evidence'}
    ids = set()
    for node in nodes:
        if (not isinstance(node, dict) or node.get('kind') not in kinds or
                not isinstance(node.get('id'), str) or not 1 <= len(node['id']) <= 200 or node['id'] in ids):
            raise KnowledgeIntegrityError('Knowledge node invalid')
        ids.add(node['id'])
        if node['kind'] == 'hypothesis' and (node.get('benefit_verified') is not False
                                           or node.get('integration_approved') is not False):
            raise KnowledgeIntegrityError('Knowledge hypothesis cannot approve adoption')
        if node['kind'] == 'hypothesis':
            if (not isinstance(node.get('profile'), str) or not REPO.fullmatch(node.get('source', ''))
                    or not re.fullmatch(r'[0-9a-f]{40}', node.get('commit', ''))
                    or node.get('decision') not in ('unreviewed', 'reject', 'watch', 'study', 'trial')):
                raise KnowledgeIntegrityError('Knowledge hypothesis provenance invalid')
            from discovery import MECHANISMS
            if node.get('mechanism') not in MECHANISMS:
                raise KnowledgeIntegrityError('Knowledge hypothesis mechanism invalid')
    seen = set()
    for edge in edges:
        if not isinstance(edge, dict):
            raise KnowledgeIntegrityError('Knowledge edge invalid')
        key = (edge.get('from'), edge.get('relation'), edge.get('to'))
        if (key[0] not in ids or key[2] not in ids or key[1] not in
                {'has_pillar', 'has_problem', 'targets', 'uses', 'supported_by', 'at_commit', 'alternative_to'}
                or key in seen):
            raise KnowledgeIntegrityError('Knowledge edge invalid')
        seen.add(key)
    if not isinstance(state.get('experiments'), list) or len(state['experiments']) > 200:
        raise KnowledgeIntegrityError('Knowledge experiments invalid')
    from discovery import validate_inputs
    validate_inputs([], state.get('decisions'))
    if state.get('quality', {}).get('semantic_approval') is not False:
        raise KnowledgeIntegrityError('Semantic approval requires separate reviewed checkpoint')
    return state


def validate_pointer(pointer):
    if (not isinstance(pointer, dict) or pointer.get('schema_version') != 1 or
            not HEX.fullmatch(pointer.get('active', ''))):
        raise KnowledgeIntegrityError('Knowledge pointer invalid')
    for key in ('previous', 'approved'):
        if pointer.get(key) is not None and not HEX.fullmatch(pointer[key]):
            raise KnowledgeIntegrityError('Knowledge pointer invalid')
    if type(pointer.get('learning_paused', False)) is not bool:
        raise KnowledgeIntegrityError('Knowledge pause state invalid')
    return pointer


class KnowledgeStore:
    def __init__(self, vault):
        self.vault = vault

    def snapshot(self, identity, ref=None):
        if not isinstance(identity, str) or not HEX.fullmatch(identity):
            raise KnowledgeIntegrityError('Knowledge snapshot ID invalid')
        value = self.vault.read(PREFIX + identity + '.json', ref=ref)
        if not isinstance(value, dict) or digest(value) != identity or value.get('schema_version') != 1:
            raise KnowledgeIntegrityError('Knowledge snapshot integrity failure')
        validate_state(value.get('state'))
        if not isinstance(value.get('vault_revision'), str) or not re.fullmatch(r'[0-9a-f]{40}', value['vault_revision']):
            raise KnowledgeIntegrityError('Knowledge archive revision invalid')
        if value.get('parent') is not None and not HEX.fullmatch(value['parent']):
            raise KnowledgeIntegrityError('Knowledge snapshot parent invalid')
        return value

    def _pointer(self, head):
        pointer = self.vault.read(POINTER, ref=head)
        try:
            if pointer is not None:
                return validate_pointer(pointer), False
        except (KnowledgeIntegrityError, ValueError, TypeError):
            pass
        mirror = self.vault.read(RECOVERY_POINTER, ref=head)
        if pointer is None and mirror is None:
            return None, False
        return validate_pointer(mirror), True

    def _save_pointer(self, pointer, head):
        self.vault.save({POINTER: pointer, RECOVERY_POINTER: pointer}, expected_head=head)

    def load(self):
        head = self.vault.revision()
        pointer, pointer_recovered = self._pointer(head)
        if pointer is None:
            return empty_state(), None, head, False
        try:
            return copy.deepcopy(self.snapshot(pointer['active'], head)['state']), pointer, head, pointer_recovered
        except (KnowledgeIntegrityError, ValueError, TypeError):
            for key in ('approved', 'previous'):
                if pointer.get(key):
                    try:
                        restored = self.snapshot(pointer[key], head)
                        # Read-time fallback only. Do not learn from a damaged lineage.
                        return copy.deepcopy(restored['state']), pointer, head, True
                    except (KnowledgeIntegrityError, ValueError, TypeError):
                        continue
            raise SourceError('No valid knowledge recovery checkpoint') from None

    def seal(self, state, parent=None, expected_head=None):
        validate_state(state)
        head = expected_head or self.vault.revision()
        value = {'schema_version': 1, 'parent': parent, 'vault_revision': head, 'state': state}
        identity = digest(value)
        path = PREFIX + identity + '.json'
        existing = self.vault.read(path, ref=head)
        if existing is not None:
            if canonical(existing) != canonical(value):
                raise SourceError('Knowledge immutable snapshot conflict')
            return identity, head
        self.vault.save({path: value}, expected_head=head)
        return identity, self.vault.last_saved_revision

    def read_evidence(self, generation, path):
        """Use the archived repository revision, never the mutable branch view."""
        from radar import safe_source_path
        safe_source_path(path)
        if not path.startswith('data/sources/') or not path.endswith('.json'):
            raise SourceError('Knowledge evidence path invalid')
        snapshot = self.snapshot(generation)
        return self.vault.read(path, ref=snapshot['vault_revision'])

    def drill(self, identity=None):
        import base64
        import zlib
        head = self.vault.revision()
        pointer = validate_pointer(self.vault.read(POINTER, ref=head))
        snapshot = self.snapshot(identity or pointer['active'], head)
        sample = next((n for n in snapshot['state']['nodes']
                       if n['kind'] == 'evidence' and n.get('archive_path')), None)
        if sample:
            path = sample['archive_path']
            safe_source_path(path)
            if not path.startswith('data/sources/'):
                raise KnowledgeIntegrityError('Knowledge evidence path invalid')
            payload = self.vault.read(path, ref=snapshot['vault_revision'])
            try:
                if payload['encoding'] != 'zlib+base64' or not 0 < payload['uncompressed_bytes'] <= 8_000_000:
                    raise ValueError()
                decoder = zlib.decompressobj()
                raw = decoder.decompress(base64.b64decode(payload['snapshot_zlib_base64'], validate=True), 8_000_001)
                if (not decoder.eof or decoder.unused_data or len(raw) != payload['uncompressed_bytes']
                        or hashlib.sha256(raw).hexdigest() != payload['sha256']):
                    raise ValueError()
                source = json.loads(raw)
                if source['source'] != sample['source'] or source['commit'] != sample['commit']:
                    raise ValueError()
            except (ValueError, KeyError, TypeError, zlib.error):
                raise KnowledgeIntegrityError('Knowledge evidence integrity failure') from None
        return {'restore_drill':'passed', 'evidence_samples_verified':int(sample is not None),
                'live_pointer_changed':False, 'semantic_quality_verified':False}

    def publish(self, state, expected_active):
        # A fresh read plus CAS catches intervening learning, rollback or approval.
        old, pointer, head, degraded = self.load()
        active = pointer['active'] if pointer else None
        if degraded:
            raise SourceError('Knowledge recovery required before learning')
        if pointer and pointer.get('learning_paused'):
            raise SourceError('Knowledge learning is paused after recovery')
        if active != expected_active:
            raise SourceError('Knowledge active revision conflict')
        if not pointer:
            baseline, head = self.seal(old, expected_head=head)
            pointer = {'schema_version': 1, 'active': baseline, 'previous': None, 'approved': None}
            # Persist a recovery pointer BEFORE the first learning update.
            self._save_pointer(pointer, head)
            head = self.vault.last_saved_revision
        validate_state(state)
        identity, head = self.seal(state, pointer['active'], head)
        # Read back the exact persisted snapshot before activation.
        self.snapshot(identity, head)
        next_pointer = {**pointer, 'active': identity, 'previous': pointer['active'],
                        'structurally_validated_at': dt.datetime.now(dt.timezone.utc).isoformat()}
        self._save_pointer(next_pointer, head)
        return identity

    def restore(self, identity=None, expected_active=None):
        head = self.vault.revision()
        pointer, pointer_recovered = self._pointer(head)
        if not pointer or pointer['active'] != expected_active:
            raise SourceError('Knowledge active revision conflict')
        target = None
        choices = [identity] if identity else ([pointer['active']] if pointer_recovered else []) + [pointer.get('approved'), pointer.get('previous')]
        for candidate in choices:
            if candidate:
                try:
                    self.snapshot(candidate, head)
                    target = candidate
                    break
                except (KnowledgeIntegrityError, ValueError, TypeError):
                    continue
        if target is None:
            raise SourceError('No valid knowledge recovery checkpoint')
        # Never reset a Git branch or delete collected source evidence.
        self._save_pointer({**pointer, 'active': target,
            'previous': pointer['active'] if target != pointer['active'] else pointer.get('previous'),
            'learning_paused': True, 'restored_at': dt.datetime.now(dt.timezone.utc).isoformat()}, head)
        return target

    def resume(self, expected_active):
        _, pointer, head, degraded = self.load()
        if degraded or not pointer or pointer['active'] != expected_active:
            raise SourceError('Knowledge active revision conflict')
        self._save_pointer({**pointer, 'learning_paused': False}, head)

    def approve(self, identity, expected_active):
        head = self.vault.revision()
        pointer = validate_pointer(self.vault.read(POINTER, ref=head))
        if pointer['active'] != expected_active or identity != expected_active:
            raise SourceError('Knowledge active revision conflict')
        self.snapshot(identity, head)
        self._save_pointer({**pointer, 'approved': identity,
            'reviewed_at': dt.datetime.now(dt.timezone.utc).isoformat()}, head)
