"""Bounded diagnostics: no exception messages, locals, requests or private paths."""
import datetime as dt
from pathlib import Path
import traceback

from radar import SourceError, SourceHTTP

OWN_FILES = {'harvest.py', 'radar.py', 'context_pack.py', 'collection.py', 'research.py',
             'research_state.py', 'coverage.py', 'semantic_filter.py', 'vault_store.py',
             'knowledge_store.py', 'learning.py', 'department.py', 'diagnostics.py',
             'research_library.py', 'library_cli.py', 'library_eval.py', 'library_maturity.py', 'library_trials.py', 'license_policy.py', 'community.py', 'refresh.py', 'gateway.py', 'dashboard.py', 'pilot.py', 'trial_verifier.py'}


class SourceFormatError(SourceError):
    pass


def failure_record(error, stage):
    kind = type(error).__name__
    if kind not in {'SourceHTTP', 'StorageHTTP', 'SourceError', 'SourceFormatError', 'KnowledgeIntegrityError',
                    'ValueError', 'KeyError', 'TypeError', 'OSError', 'AttributeError'}:
        kind = 'UnexpectedError'
    frames = [{'module': Path(f.filename).name, 'line': f.lineno}
              for f in traceback.extract_tb(error.__traceback__)
              if Path(f.filename).name in OWN_FILES][-8:]
    code = ('source_http_' + str(error.status)) if isinstance(error, SourceHTTP) else {
        'SourceFormatError': 'source_schema_invalid', 'KnowledgeIntegrityError': 'knowledge_integrity_invalid',
        'KeyError': 'missing_field',
        'TypeError': 'invalid_type', 'ValueError': 'invalid_value',
        'AttributeError': 'invalid_attribute', 'OSError': 'io_failure'}.get(kind, 'request_or_internal_failure')
    return {'schema_version': 1, 'stage': stage, 'code': code, 'kind': kind,
            'frames': frames, 'observed_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'exception_values_recorded': False}


def validate_source(metadata, entries, commit):
    """Reject malformed source data before routing; isolate it from healthy sources."""
    import re
    if not isinstance(metadata, dict) or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise SourceFormatError('Invalid source identity')
    topics = metadata.get('topics', [])
    if (not isinstance(topics, list) or not all(isinstance(t, str) for t in topics)
            or any(metadata.get(k) is not None and not isinstance(metadata[k], str)
                   for k in ('description', 'language'))):
        raise SourceFormatError('Invalid source metadata')
    license_info = metadata.get('license')
    if license_info is not None and not isinstance(license_info, dict):
        raise SourceFormatError('Invalid source license')
    try:
        pushed = dt.datetime.fromisoformat(metadata['pushed_at'].replace('Z', '+00:00'))
        if pushed.tzinfo is None:
            raise ValueError()
    except (KeyError, AttributeError, TypeError, ValueError):
        raise SourceFormatError('Invalid source timestamp') from None
    if not isinstance(entries, list) or any(not isinstance(e, dict)
            or not isinstance(e.get('path'), str) or e.get('type') != 'blob'
            or type(e.get('size', 0)) is not int or e.get('size', 0) < 0 for e in entries):
        raise SourceFormatError('Invalid source tree')
