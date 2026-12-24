"""Lossless, bounded tree storage; compatible with earlier snapshots."""
import base64
import json
import zlib

from radar import MAX_RESPONSE, SourceError


def read_entries(snapshot):
    if 'entries' in snapshot:
        return snapshot['entries']
    try:
        packed = base64.b64decode(snapshot['entries_zlib_base64'], validate=True)
        decoder = zlib.decompressobj()
        raw = decoder.decompress(packed, MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE or decoder.unconsumed_tail or not decoder.eof or decoder.unused_data:
            raise ValueError('Incomplete or oversized tree')
        entries = json.loads(raw)
        if not isinstance(entries, list) or len(entries) > 16_000:
            raise ValueError('Invalid tree')
        if not all(isinstance(e, dict) and isinstance(e.get('path'), str) and e.get('type') == 'blob' for e in entries):
            raise ValueError('Invalid tree entry')
        return entries
    except (KeyError, TypeError, ValueError, zlib.error):
        raise SourceError('Invalid compressed tree state') from None


def compact_state(state):
    result = {}
    for name, snapshot in state.items():
        item = dict(snapshot)
        if 'entries' in item:
            raw = json.dumps(item.pop('entries'), ensure_ascii=False, separators=(',', ':')).encode()
            if len(raw) > MAX_RESPONSE:
                raise SourceError('Tree exceeds state format limit')
            item['entries_zlib_base64'] = base64.b64encode(zlib.compress(raw)).decode('ascii')
        result[name] = item
    return result


def compress_contexts(state):
    """Compress disposable context cache without changing archived source evidence."""
    result = compact_state(state)
    for item in result.values():
        if 'context_pack' in item:
            raw = json.dumps(item.pop('context_pack'), ensure_ascii=False, separators=(',', ':')).encode()
            if len(raw) > MAX_RESPONSE:
                raise SourceError('Context exceeds state format limit')
            item['context_zlib_base64'] = base64.b64encode(zlib.compress(raw)).decode('ascii')
    return result


def expand_contexts(state):
    result = {}
    for name, value in state.items():
        item = dict(value)
        if 'context_zlib_base64' in item:
            try:
                decoder = zlib.decompressobj()
                raw = decoder.decompress(base64.b64decode(item.pop('context_zlib_base64'), validate=True), MAX_RESPONSE+1)
                if len(raw) > MAX_RESPONSE or decoder.unconsumed_tail or not decoder.eof or decoder.unused_data:
                    raise ValueError('Invalid context cache')
                context = json.loads(raw)
                if not isinstance(context, dict):
                    raise ValueError('Invalid context cache')
                item['context_pack'] = context
            except (TypeError, ValueError, zlib.error):
                raise SourceError('Invalid compressed context state') from None
        result[name] = item
    return result
