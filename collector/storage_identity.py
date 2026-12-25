"""Resolve a hidden storage target and verify a single-repository App token."""
import os
import re
import sys

from radar import GitHub, REPO, SourceError
from vault_store import Vault


def resolve_target(target, source):
    if not isinstance(target, str) or not isinstance(source, str):
        raise ValueError('invalid_storage_identity')
    if not REPO.fullmatch(target) or not REPO.fullmatch(source):
        raise ValueError('invalid_storage_identity')
    owner, repository = target.split('/')
    if owner.casefold() != source.split('/')[0].casefold() or target.casefold() == source.casefold():
        raise ValueError('invalid_storage_identity')
    return owner, repository


def verify_installation(document, target):
    if not isinstance(document, dict):
        raise ValueError('invalid_storage_identity')
    rows = document.get('repositories')
    if (type(document.get('total_count')) is not int or document['total_count'] != 1
            or not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict) or rows[0].get('private') is not True
            or not isinstance(rows[0].get('full_name'), str)
            or rows[0]['full_name'].casefold() != target.casefold()):
        raise ValueError('invalid_storage_identity')


def main():
    try:
        target = os.environ.get('VAULT_REPOSITORY', '')
        owner, repository = resolve_target(target, os.environ.get('GITHUB_REPOSITORY', ''))
        if sys.argv[1:] == ['resolve']:
            # GitHub masks the complete secret; also mask its private leaf before
            # it becomes an action input. No shell interpolation of this input.
            print('::add-mask::' + repository)
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
                output.write('owner=' + owner + '\nrepository=' + repository + '\n')
        elif sys.argv[1:] == ['verify']:
            token = os.environ.get('VAULT_TOKEN', '')
            if not token:
                raise ValueError('invalid_storage_identity')
            # This endpoint accepts installation access tokens, not a PAT.
            document = GitHub(token).get('/installation/repositories', {'per_page': 2})
            verify_installation(document, target)
            revision = Vault(target, token).revision()
            if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}', revision):
                raise ValueError('invalid_storage_identity')
            print('Private storage App identity verified; no data changed.')
        else:
            raise ValueError('invalid_storage_identity')
        return 0
    except (SourceError, ValueError, KeyError, TypeError, AttributeError, OSError):
        print('Private storage App identity verification failed; no private details logged.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
