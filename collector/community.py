"""Bounded, anonymous Hacker News discovery. Social signals are only leads."""
import datetime as dt
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from radar import NoRedirect, REPO, SourceError

HOST = 'https://hacker-news.firebaseio.com'
MAX_ITEMS = 30
MAX_BYTES = 1_000_000


def public_json(path):
    # Fixed API origin and paths; no credentials, private queries or redirects.
    if not re.fullmatch(r'/v0/(?:showstories|item/[1-9][0-9]*)\.json', path):
        raise ValueError('Invalid community API path')
    request = urllib.request.Request(HOST + path, headers={
        'User-Agent': 'code-radar-lab', 'Accept': 'application/json'})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=5) as response:
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise SourceError('Community response exceeds limit')
        return json.loads(raw)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise SourceError('Community source unavailable') from None


def repository_link(value):
    if not isinstance(value, str) or len(value) > 500:
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme != 'https' or parts.hostname != 'github.com'
                or parts.username or parts.password or parts.port or parts.query or parts.fragment):
            return None
        name = parts.path.strip('/')
        if not REPO.fullmatch(name) or any(p in ('.', '..') for p in name.split('/')):
            return None
        if name.endswith('.git'):
            name = name[:-4]
        return name
    except ValueError:
        return None


def active_leads(leads):
    """Use supported origins without rewriting the private intake."""
    if not isinstance(leads, list) or len(leads) > 30:
        raise ValueError('Research input budget exceeded')
    active = []
    for lead in leads:
        if isinstance(lead, dict):
            try:
                if urlsplit(lead.get('url', '')).hostname not in (
                        'github.com', 'news.ycombinator.com', 'arxiv.org'):
                    continue
            except (ValueError, TypeError):
                pass
        active.append(lead)
    return active


def collect_hacker_news(catalog, now=None, fetch=None, previous=None):
    from discovery import MECHANISMS
    from research import term_matches
    settings = catalog.get('hacker_news', {})
    if not isinstance(settings, dict) or type(settings.get('enabled', False)) is not bool:
        raise ValueError('Invalid Hacker News configuration')
    result = {'provider': 'hacker_news', 'status': 'disabled', 'requests': 0,
              'inspected': 0, 'signals': [], 'leads': [],
              'coverage': 'rotating_show_hn_sample_with_direct_repository_links',
              'cache_hits': 0, 'cache': {'schema_version': 1, 'cursor': 0, 'items': []},
              'social_claim_verified': False}
    if not settings.get('enabled', False):
        return result
    fetch = fetch or public_json
    now = now or dt.datetime.now(dt.timezone.utc)
    seen = set()
    prior = previous.get('cache', {}) if isinstance(previous, dict) else {}
    if not isinstance(prior, dict) or not isinstance(prior.get('items', []), list):
        prior = {}
    ids = []
    cached = {}
    for row in prior.get('items', [])[:300]:
        try:
            age = now.timestamp() - dt.datetime.fromisoformat(row['fetched_at']).timestamp()
            if type(row['id']) is int and row['id'] > 0 and 0 <= age <= 7*86400:
                cached[row['id']] = row
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    result['status'] = 'available'
    try:
        result['requests'] += 1
        items = fetch('/v0/showstories.json')
        if not isinstance(items, list):
            raise SourceError('Invalid community feed')
        ids = list(dict.fromkeys(i for i in items[:500] if type(i) is int and i > 0))
        cursor = prior.get('cursor', 0)
        cursor = cursor if type(cursor) is int and cursor >= 0 else 0
        start = cursor % max(1, len(ids))
        rotated = ids[start:] + ids[:start]
        unseen = [i for i in rotated if i not in cached]
        due = [i for i in rotated if i in cached and
               now.timestamp() - dt.datetime.fromisoformat(cached[i]['fetched_at']).timestamp() >= 6*3600]
        selected = (unseen + due)[:MAX_ITEMS]
        result['cache_hits'] = len([i for i in ids if i in cached and i not in selected])
        result['cache']['cursor'] = (start + MAX_ITEMS) % max(1, len(ids))
        for identity in selected:
            if type(identity) is not int or identity <= 0 or identity in seen:
                continue
            seen.add(identity)
            result['requests'] += 1
            item = fetch('/v0/item/' + str(identity) + '.json')
            result['inspected'] += 1
            cached[identity] = {'id': identity, 'fetched_at': now.isoformat()}
            if not isinstance(item, dict) or item.get('id') != identity:
                continue
            if item.get('type') != 'story' or item.get('deleted') or item.get('dead'):
                continue
            created = item.get('time')
            if type(created) is not int or not 0 <= now.timestamp() - created <= 7 * 86400:
                continue
            source = repository_link(item.get('url'))
            title = item.get('title')
            if not source or not isinstance(title, str) or len(title) > 500:
                continue
            text = title + ' ' + source
            mechanisms = [(sum(term_matches(t, text) for t in value['terms']), key)
                          for key, value in MECHANISMS.items()]
            score, mechanism = max(mechanisms)
            if score < 2:
                continue
            url = 'https://news.ycombinator.com/item?id=' + str(identity)
            observed = now.isoformat()
            # No post/comment text, authors, HTML or external articles are stored/fetched.
            result['signals'].append({'id': identity, 'url': url, 'source_repo': source,
                                      'created_at': dt.datetime.fromtimestamp(created, dt.timezone.utc).isoformat()})
            result['leads'].append({'url': url, 'source_repo': source, 'mechanism': mechanism,
                                    'summary': 'Community reference; implementation evidence required.',
                                    'observed_at': observed})
            cached[identity].update(signal=result['signals'][-1], lead=result['leads'][-1])
    except SourceError:
        result['status'] = 'partial' if result['inspected'] else 'unavailable'
    result['signals'], result['leads'] = [], []
    for identity, row in sorted(cached.items(), key=lambda pair: pair[1]['fetched_at'], reverse=True):
        if len(result['cache']['items']) >= 300:
            break
        result['cache']['items'].append(row)
        signal, lead = row.get('signal'), row.get('lead')
        if not isinstance(signal, dict) or not isinstance(lead, dict) or identity not in ids:
            continue
        try:
            created = dt.datetime.fromisoformat(signal['created_at']).timestamp()
            if not 0 <= now.timestamp() - created <= 7*86400 or repository_link('https://github.com/'+lead['source_repo']) is None:
                continue
            from discovery import validate_inputs
            validate_inputs([lead], [])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if len(result['leads']) < MAX_ITEMS:
            result['signals'].append(signal)
            result['leads'].append(lead)
    return result
