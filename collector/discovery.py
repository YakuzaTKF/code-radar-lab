"""Bounded exploration and private idea briefs. No model or source code execution."""
import datetime as dt
import hashlib
from itertools import combinations
import re
from urllib.parse import urlsplit

from context_pack import eligible
from radar import REPO
from research import term_matches

# Generic public search vocabulary. Private prose never becomes a query.
MECHANISMS = {
    'durable-state': {
        'terms': ['checkpoint', 'session', 'resume', 'persist', 'journal', 'retry', 'idempot', 'delivery'],
        'query': 'durable workflow checkpoint resume',
        'idea': 'Estudar retomada durável e deduplicação de operações.',
        'question': 'Uma interrupção ou repetição pode ser recuperada sem perder ou duplicar trabalho?',
        'experiment': 'Simular interrupção e reentrega numa fixture isolada; medir perda, duplicação e tempo de recuperação.'},
    'bounded-work': {
        'terms': ['queue', 'buffer', 'thread', 'sched', 'batch', 'limit', 'cancel', 'timeout', 'watchdog'],
        'query': 'backpressure bounded queue scheduler',
        'idea': 'Investigar filas limitadas, cancelamento e controle de trabalho em andamento.',
        'question': 'O projeto controla acúmulo, espera e cancelamento sob carga?',
        'experiment': 'Comparar uma carga fixa em ambiente isolado; medir latência p95, memória, cancelamento e vazão, sem elevar limites.'},
    'quality-feedback': {
        'terms': ['detect', 'probe', 'validate', 'quality', 'duration', 'frame', 'audio', 'loudness', 'metric'],
        'query': 'media quality validation pipeline',
        'idea': 'Explorar validação de qualidade com retorno explícito ao fluxo.',
        'question': 'Uma saída tecnicamente válida também satisfaz os critérios de qualidade do projeto?',
        'experiment': 'Montar um conjunto pequeno de casos bons e defeituosos; medir falsos positivos, falhas não detectadas e custo.'},
    'observable-events': {
        'terms': ['telemetry', 'event', 'trace', 'metric', 'measure', 'progress', 'report', 'error'],
        'query': 'event tracing workflow observability',
        'idea': 'Pesquisar eventos correlacionados e evidências para diagnóstico.',
        'question': 'É possível reconstruir a sequência de uma falha sem registrar conteúdo sensível?',
        'experiment': 'Reproduzir uma falha conhecida com eventos sintéticos; verificar correlação, completude e ausência de dados sensíveis.'},
    'explicit-contracts': {
        'terms': ['schema', 'contract', 'validate', 'version', 'field', 'migration', 'tool', 'mcp'],
        'query': 'versioned schema contract validation',
        'idea': 'Investigar contratos explícitos e compatibilidade entre versões.',
        'question': 'Entradas incompatíveis são identificadas antes de provocar uma falha no fluxo?',
        'experiment': 'Validar fixtures válidas, antigas e incompatíveis; verificar rejeição explicável e compatibilidade necessária.'},
    'safe-interaction': {
        'terms': ['permission', 'consent', 'sandbox', 'sanitize', 'credential', 'accessibility', 'keyboard', 'focus', 'aria'],
        'query': 'sandbox permissions accessibility automation',
        'idea': 'Explorar interação com permissões explícitas, isolamento e acessibilidade.',
        'question': 'A interação é recuperável, acessível e limitada à permissão concedida?',
        'experiment': 'Testar negação de permissão, cancelamento e navegação por teclado com dados sintéticos; verificar ausência de efeitos indevidos.'}
}

# Operation-wide mechanisms; only generic public vocabulary is searched.
MECHANISMS.update({
    'incremental-efficiency': {
        'terms': ['cache', 'incremental', 'index', 'query', 'batch', 'memory', 'latency', 'benchmark'],
        'query': 'incremental cache performance benchmark',
        'idea': 'Estudar processamento incremental e redução de trabalho repetido.',
        'question': 'A implementação reduz trabalho repetido preservando consistência e limites de memória?',
        'experiment': 'Comparar baseline e candidato com entradas idênticas; medir latência, memória e invalidação de cache.'},
    'transaction-integrity': {
        'terms': ['transaction', 'ledger', 'reconcile', 'receipt', 'idempot', 'currency', 'settlement', 'audit'],
        'query': 'ledger reconciliation idempotent transaction',
        'idea': 'Pesquisar conciliação e recibos para operações com resultado verificável.',
        'question': 'Repetições e respostas perdidas preservam um resultado único, auditável e conciliável?',
        'experiment': 'Simular duplicação, resposta perdida e reversão com valores sintéticos; comparar recibos e saldo esperado.'},
    'delivery-pipeline': {
        'terms': ['build', 'release', 'artifact', 'deploy', 'rollback', 'dependency', 'workflow', 'provenance'],
        'query': 'release artifact provenance rollback pipeline',
        'idea': 'Investigar entrega reproduzível e recuperação da versão publicada.',
        'question': 'O artefato entregue corresponde à fonte validada e possui recuperação verificável?',
        'experiment': 'Conferir identidade de fonte e artefato em ambiente de teste; simular falha de publicação sem alterar produção.'},
    'content-discovery': {
        'terms': ['search', 'index', 'sitemap', 'canonical', 'crawl', 'rss', 'schema', 'metadata'],
        'query': 'search sitemap canonical content indexing',
        'idea': 'Pesquisar descoberta, busca e metadados consistentes do conteúdo.',
        'question': 'Conteúdo válido pode ser encontrado sem datas artificiais, duplicações ou metadados inconsistentes?',
        'experiment': 'Comparar descoberta e metadados de fixtures publicadas, removidas e duplicadas sem enviar dados privados.'},
    'application-boundaries': {
        'terms': ['permission', 'session', 'sanitize', 'origin', 'consent', 'rate', 'validation', 'credential'],
        'query': 'application origin validation permission session',
        'idea': 'Investigar validação de origem, sessão e permissões na aplicação.',
        'question': 'Entradas e sessões não confiáveis são recusadas antes de produzir um efeito indevido?',
        'experiment': 'Usar fixtures de origem, caminho e permissão inválidos; verificar recusa e ausência de segredos em logs.'},
    'content-lifecycle': {
        'terms': ['draft', 'review', 'publish', 'revision', 'moderation', 'locale', 'accessibility', 'template'],
        'query': 'content revision publishing review localization',
        'idea': 'Pesquisar revisão, publicação e manutenção de conteúdo por versão.',
        'question': 'Revisões, idiomas e estados editoriais mantêm identidade, acessibilidade e possibilidade de recuperação?',
        'experiment': 'Testar edição concorrente, publicação, reversão e tradução com conteúdo sintético e contratos existentes.'}
})


def stamp(value):
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Research observation needs timezone')
    return parsed


def validate_inputs(leads, memory):
    if not isinstance(leads, list) or len(leads) > 30 or not isinstance(memory, list) or len(memory) > 200:
        raise ValueError('Research input budget exceeded')
    for lead in leads:
        if not isinstance(lead, dict):
            raise ValueError('Invalid research lead')
        parts = urlsplit(lead.get('url', ''))
        if (parts.scheme != 'https' or parts.hostname not in ('github.com', 'x.com', 'arxiv.org')
                or parts.username or parts.password or parts.port or parts.query or parts.fragment
                or not parts.path or not REPO.fullmatch(lead.get('source_repo', ''))
                or lead.get('mechanism') not in MECHANISMS):
            raise ValueError('Invalid research lead')
        if not isinstance(lead.get('summary', ''), str) or len(lead.get('summary', '')) > 1000:
            raise ValueError('Invalid lead summary')
        stamp(lead.get('observed_at', ''))
    seen = set()
    for item in memory:
        if not isinstance(item, dict):
            raise ValueError('Invalid research decision')
        key = (item.get('profile'), item.get('source_repo'), item.get('mechanism'), item.get('commit'))
        if (not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', item.get('profile', ''))
                or not REPO.fullmatch(item.get('source_repo', '')) or item.get('mechanism') not in MECHANISMS
                or not re.fullmatch(r'[0-9a-f]{40}', item.get('commit', ''))
                or item.get('decision') not in ('reject', 'watch', 'study', 'trial')
                or not isinstance(item.get('reason'), str) or not 1 <= len(item['reason']) <= 400
                or type(item.get('valid_days', 30)) is not int or not 1 <= item.get('valid_days', 30) <= 90
                or key in seen):
            raise ValueError('Invalid research decision')
        seen.add(key)
        stamp(item.get('observed_at', ''))


def exploration_queries(now=None):
    instant = now or dt.datetime.now(dt.timezone.utc)
    day = instant.date().toordinal() + instant.hour
    keys = list(MECHANISMS)
    # Rotate two mechanisms daily, with no popularity floor or private query.
    return [(key, MECHANISMS[key]['query']) for key in (keys[day % len(keys)], keys[(day + 1) % len(keys)])]


def select_sources(seeds, discovered, exploratory, previous, maximum):
    """Reserve a quarter for exploration; unused slots return to focused research."""
    unique = lambda seq: list(dict.fromkeys(seq))
    focus = unique([*seeds, *discovered])
    explore = sorted(set(exploratory), key=lambda n: (previous.get(n, {}).get('observed_at', ''), n))
    reserve = min(len(explore), max(1, maximum // 4)) if maximum > 1 else 0
    focus_first = focus[:maximum-reserve]
    extra = [n for n in explore if n not in focus_first][:reserve]
    return unique([*focus_first, *extra, *focus, *explore])[:maximum]


def mechanism_matches(snapshot):
    paths = [e['path'] for e in snapshot['entries'] if e.get('mode') in ('100644', '100755') and eligible(e['path'])]
    meta = snapshot['metadata']
    text = ' '.join([meta.get('description') or '', *meta.get('topics', []), *paths])
    matches = []
    for key, spec in MECHANISMS.items():
        hits = [k for k in spec['terms'] if term_matches(k, text)]
        if len(hits) < 2:
            continue
        evidence = []
        for path in paths:
            if any(term_matches(k, path) for k in spec['terms']):
                evidence.append(path)
                if len(evidence) == 4:
                    break
        if evidence:
            matches.append({'id': key, 'terms': hits, 'paths': evidence})
    return matches


def context_plan(ranked, snapshots, maximum, mechanisms=None):
    cached = {s['source'] for s in snapshots if s.get('context_pack', {}).get('commit') == s['commit']}
    normal = sorted(ranked, key=lambda n: (n in cached, *(-v for v in ranked[n]), n))
    alternatives = []
    for s in snapshots:
        checks = s['ci_evidence']
        matches = mechanism_matches(s) if mechanisms is None else mechanisms.get(s['source'], [])
        if (matches and checks.get('success') and not checks.get('failed')
                and not checks.get('pending') and not checks.get('limited')):
            alternatives.append(s['source'])
    reserve = min(2, maximum // 3)
    first = normal[:maximum-reserve]
    extra = [n for n in sorted(alternatives, key=lambda n: (n in cached, n)) if n not in first][:reserve]
    return list(dict.fromkeys([*first, *extra, *normal]))[:maximum]


def opportunities(profiles, snapshots, routes, memory=None, leads=None, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    memory, leads = memory or [], leads or []
    validate_inputs(leads, memory)
    results = {}
    mechanisms = {s['source']: mechanism_matches(s) for s in snapshots}
    for profile in profiles:
        routed = {r['source']: r for r in routes[profile['id']]}
        cards, suppressed = [], 0
        for snap in snapshots:
            current = routed.get(snap['source'])
            for mechanism in mechanisms[snap['source']]:
                spec = MECHANISMS[mechanism['id']]
                targets = [p for p in profile.get('pillars', [])
                           if sum(k in spec['terms'] for k in p['keywords']) >= 2]
                if not targets:
                    continue
                decision = next((d for d in memory if d['profile'] == profile['id']
                    and d['source_repo'].lower() == snap['source'].lower()
                    and d['mechanism'] == mechanism['id'] and d['commit'] == snap['commit']
                    and 0 <= (now-stamp(d['observed_at'])).total_seconds() <= d.get('valid_days',30)*86400), None)
                if decision and decision['decision'] == 'reject':
                    suppressed += 1
                    continue
                pack = snap.get('context_pack', {})
                evidence = [f for f in pack.get('files', []) if f['path'] in mechanism['paths'] and f.get('text')]
                checks = snap['ci_evidence']
                blockers = list(current['reasons']) if current else ['cross_domain_transfer_unverified']
                if not checks.get('success') or checks.get('failed') or checks.get('pending') or checks.get('limited'):
                    blockers.append('ci_evidence_incomplete')
                if not snap.get('tree_evidence_complete', True):
                    blockers.append('incomplete_tree_evidence')
                if not evidence:
                    blockers.append('implementation_excerpt_missing')
                rules = profile.get('source_rules', {})
                if any(n.lower() == snap['source'].lower() for n in rules):
                    blockers.append('reference_only_license_review')
                if not snap['metadata'].get('license') or snap['metadata']['license'].get('spdx_id') in ('NOASSERTION', None):
                    blockers.append('license_unknown')
                links = [l['url'] for l in leads if l['source_repo'].lower() == snap['source'].lower()
                         and l['mechanism'] == mechanism['id']
                         and 0 <= (now-stamp(l['observed_at'])).total_seconds() <= 30*86400]
                card_id = hashlib.sha256((profile['id']+'|'+snap['source'].lower()+'|'+mechanism['id']).encode()).hexdigest()[:20]
                cards.append({'id': card_id, 'source': snap['source'], 'commit': snap['commit'],
                    'mechanism': mechanism['id'], 'track': 'focused' if current and current['domain_match'] else 'exploration',
                    'idea': spec['idea'], 'project_pillars': [p['id'] for p in targets],
                    'why_this_project': [p['goal'] for p in targets], 'question': spec['question'],
                    'source_paths': [f'https://github.com/{snap["source"]}/blob/{snap["commit"]}/{p}' for p in mechanism['paths']],
                    'evidence_level': 'excerpt_available_not_semantically_verified' if evidence else 'metadata_and_paths_only',
                    'origin_leads': links, 'social_claim_verified': False,
                    'experiment': spec['experiment'], 'acceptance': [p['acceptance'] for p in targets],
                    'risks_to_check': ['licença e dependências', 'compatibilidade', 'custo e manutenção', 'recuperação e efeitos colaterais'],
                    'blockers': sorted(set(blockers)), 'decision': decision['decision'] if decision else 'unreviewed',
                    'bottleneck_links': current.get('bottleneck_links', []) if current else [],
                    'review_questions': ['O mecanismo resolve uma necessidade demonstrada?', 'A implementação atual já faz isso?',
                        'Qual evidência contradiz a ideia?', 'Há alternativa menor ou manutenção evitável?',
                        'O benefício do experimento supera custo e risco?'],
                    'benefit_verified': False, 'cost_measured': False,
                    'research_priority': current.get('research_priority', 0) if current else 0,
                    'evidence_review_required': True, 'integration_approved': False,
                    'next_step': 'Revisar o mecanismo no código e decidir se vale um experimento isolado.'})
        # One mechanism per source and one source per mechanism in the shortlist.
        ordered = sorted(cards, key=lambda c: (len(c['blockers']),
                    c['evidence_level'] == 'metadata_and_paths_only', -c['research_priority'], c['source'], c['mechanism']))
        shortlist = [card for _, card in select_diverse([(profile['id'], c) for c in ordered],
                                                        distinct_projects=False)]
        from coverage import fair_order
        # Preserve evidence-quality bands, then share the finite card budget
        # across pillars. A popular pillar cannot consume every saved slot.
        balanced = []
        for count in sorted({len(c['blockers']) for c in ordered}):
            band = [c for c in ordered if len(c['blockers']) == count]
            by_id = {c['id']: c for c in band}
            names = fair_order(list(by_id), {c['id']: c['project_pillars'] for c in band},
                               [p['id'] for p in profile.get('pillars', [])], now.hour)
            balanced.extend(by_id[n] for n in names)
        results[profile['id']] = {'ideas': balanced[:24], 'shortlist': shortlist,
            'suppressed_by_decision': suppressed, 'total_hypotheses': len(cards),
            'semantic_analysis_automated': False, 'product_changes_authorized': False}
    return results


def select_diverse(pool, distinct_projects=True):
    """Best ranked compatible set, reserving exploration without greedy swaps.

    Pools are already ordered by evidence quality. Try complete sets before
    shorter ones; combinations preserve that ranking for equal coverage.
    """
    needs_exploration = any(c['track'] == 'exploration' for _, c in pool)
    maximum = min(3, len({c['source'].lower() for _, c in pool}),
                  len({c['mechanism'] for _, c in pool}),
                  len({p for p, _ in pool}) if distinct_projects else 3)
    for size in range(maximum, 0, -1):
        for group in combinations(pool, size):
            if needs_exploration and not any(c['track'] == 'exploration' for _, c in group):
                continue
            if distinct_projects and len({p for p, _ in group}) != size:
                continue
            if len({c['source'].lower() for _, c in group}) != size:
                continue
            if len({c['mechanism'] for _, c in group}) != size:
                continue
            return list(group)
    return []


def brief(results, stats):
    # Consider the saved alternatives too: a project's local top three can
    # conflict with other projects while a fourth idea gives useful coverage.
    pool = [(identity, card) for identity, value in results.items()
            for card in {c['id']: c for c in [*value.get('ideas', []), *value['shortlist']]}.values()]
    pool.sort(key=lambda pair: (len(pair[1]['blockers']),
        pair[1]['evidence_level'] == 'metadata_and_paths_only', -pair[1]['research_priority'], pair[1]['id']))
    chosen = select_diverse(pool)
    return {'purpose': 'Sugestões e ideias de pesquisa; nenhuma implementação automática.',
            'coverage': stats, 'items': [dict(profile=identity, **{
                k: card[k] for k in ('id','idea','source','track','why_this_project','evidence_level','blockers','experiment','decision')})
                for identity,card in chosen],
            'requires_owner_reading_long_report': False, 'integration_approved': False}

