"""Scoped operational summaries. Missing measurements remain unknown."""
import datetime as dt
from research_library import utc, validate_index, digest


def summarize(index, health=None, evaluation=None, outcomes=None, now=None):
    validate_index(index, index['profile'])
    now = now or dt.datetime.now(dt.timezone.utc)
    health, evaluation, outcomes = health or {}, evaluation or {}, outcomes or {}
    pillars = set(index['pillars'])
    cards = [c for c in index['cards'] if 0 <= (now-utc(c['observed_at'])).total_seconds() <= 30*86400]
    fronts = [{'pillar': p, 'fresh_references': sum(p in c['pillars'] for c in cards),
               'sources': len({c['source'].lower() for c in cards if p in c['pillars']})} for p in sorted(pillars)]
    questions = [r for r in evaluation.get('cases', []) if r.get('pillar') in pillars]
    corpus_current = evaluation.get('corpus_digest') is not None and evaluation.get('corpus_digest') == digest(index)
    trials = [r for r in outcomes.get('trials', []) if r.get('pillar') in pillars]
    pairs = [r for r in outcomes.get('pairs', []) if r.get('pillar') in pillars]
    mismatches = {a['card_id'] for a in health.get('citation_audit', []) if a.get('status') == 'citation_mismatch'}
    return {'schema_version': 1, 'profile': index['profile'], 'generated_at': index.get('generated_at'),
            'observed_at': now.isoformat(), 'pillars': fronts, 'fresh_references': len(cards),
            'citation_mismatches': sum(c['id'] in mismatches for c in index['cards']),
            'task_observations': len(questions), 'unanswered_tasks': sum(r.get('status') == 'insufficient_evidence' for r in questions),
            'task_evaluation_matches_corpus': corpus_current,
            'verified_trials': sum(r.get('execution_verified') is True for r in trials),
            'verified_pairs': len(pairs), 'regressions': sum(r.get('regression') is True for r in pairs),
            'token_savings': None, 'retrieval_precision': None, 'causal_benefit_verified': False,
            'measurement_note': 'Counts are scoped observations; unknown quality or savings are not zero.'}
