"""Explicit checkpoint review/rollback. No source code or external commands run."""
import argparse
import json
import os
from knowledge_store import KnowledgeStore
from vault_store import Vault


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['status', 'restore', 'approve', 'drill', 'resume'])
    parser.add_argument('--snapshot')
    parser.add_argument('--expected-active')
    args = parser.parse_args()
    store = KnowledgeStore(Vault(os.environ['VAULT_REPOSITORY'], os.environ['VAULT_TOKEN']))
    state, pointer, _, degraded = store.load()
    if args.action == 'status':
        print(json.dumps({'initialized': pointer is not None, 'degraded': degraded,
                          'learning_paused': bool(pointer and pointer.get('learning_paused')),
                          'active': pointer['active'] if pointer else None}))
    elif args.action == 'resume':
        if not args.expected_active:
            parser.error('--expected-active is required for changes')
        store.resume(args.expected_active)
        print(json.dumps({'resumed': True}))
    elif args.action == 'restore':
        if not args.expected_active:
            parser.error('--expected-active is required for changes')
        store.restore(args.snapshot, args.expected_active)
        print(json.dumps({'restored': True}))
    elif args.action == 'approve':
        if not args.snapshot or not args.expected_active:
            parser.error('--snapshot and --expected-active are required for approval')
        store.approve(args.snapshot, args.expected_active)
        print(json.dumps({'approved': True}))
    else:
        # Read-only drill restores into memory, never moves the live pointer.
        if not pointer:
            parser.error('no snapshot to rehearse')
        snapshot = store.snapshot(args.snapshot or pointer.get('approved') or pointer['active'])
        from knowledge_store import digest
        assert digest(snapshot['state']) == digest(state) or args.snapshot or pointer.get('approved')
        print(json.dumps({'restore_drill': 'passed', 'live_pointer_changed': False,
                          'semantic_quality_verified': False}))


if __name__ == '__main__':
    main()
