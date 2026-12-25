"""Evidence-linked hypotheses, explicit decisions and bounded adaptive scheduling."""
import datetime as dt
import copy
import hashlib

from discovery import MECHANISMS, stamp, validate_inputs
from knowledge_store import MAX_BYTES, canonical, empty_state, validate_state


def key(kind, *parts):
    return kind + ':' + hashlib.sha256('|'.join(parts).encode()).hexdigest()[:32]


def build_knowledge(previous, profiles, ideas, snapshots, decisions, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    validate_inputs([], decisions)
    state = empty_state()
    nodes, edges = {}, set()
    archived = {s['source']: s.get('archive_path') for s in snapshots}
    def node(kind, identity, **data):
        nodes[identity] = {'id': identity, 'kind': kind, 'last_seen': now.isoformat(), **data}
        return identity
    def edge(a, relation, b):
        edges.add((a, relation, b))
    for profile in profiles:
        project = node('project', key('project', profile['id']), profile=profile['id'])
        pillars = {}
        for pillar in profile.get('pillars', []):
            pillars[pillar['id']] = node('pillar', key('pillar', profile['id'], pillar['id']),
                                        goal=pillar['goal'], acceptance=pillar['acceptance'])
            edge(project, 'has_pillar', pillars[pillar['id']])
        for problem in profile.get('bottlenecks', []):
            problem_id = node('bottleneck', key('bottleneck', problem['url']), **problem)
            edge(project, 'has_problem', problem_id)
        result = ideas.get(profile['id'], {})
        cards = {c['id']: c for c in [*result.get('ideas', []), *result.get('shortlist', [])]}
        for card in cards.values():
            source = node('source', key('source', card['source'].lower()), source=card['source'])
            mechanism = node('mechanism', key('mechanism', card['mechanism']), mechanism=card['mechanism'])
            hypothesis = node('hypothesis', key('hypothesis', profile['id'], card['id']),
                profile=profile['id'], card_id=card['id'], source=card['source'], commit=card['commit'],
                mechanism=card['mechanism'], idea=card['idea'], blockers=card['blockers'],
                decision=card['decision'], benefit_verified=False, integration_approved=False,
                semantic_review=card.get('semantic_review', {'status':'quarantined','reasons':['semantic_review_missing']}),
                critical_review=critical_review(card, list(cards.values())))
            edge(hypothesis, 'targets', project)
            edge(hypothesis, 'uses', mechanism)
            for pillar_id in card['project_pillars']:
                if pillar_id in pillars:
                    edge(hypothesis, 'targets', pillars[pillar_id])
            for url in card['source_paths']:
                evidence = node('evidence', key('evidence', url), url=url, source=card['source'], commit=card['commit'],
                                archive_path=archived.get(card['source']), evidence_level=card['evidence_level'])
                edge(hypothesis, 'supported_by', evidence)
                edge(evidence, 'at_commit', source)
    fresh_nodes = set(nodes)
    # Preserve older hypotheses while bounding the working graph. Historical
    # generations remain independently restorable; no snapshot is deleted.
    for old in sorted(previous.get('nodes', []), key=lambda n: n.get('last_seen', ''), reverse=True):
        if len(nodes) >= 8000:
            break
        if old['id'] not in nodes:
            nodes[old['id']] = copy.deepcopy(old)
    for old in previous.get('edges', []):
        triple = (old['from'], old['relation'], old['to'])
        if triple[0] in nodes and triple[2] in nodes:
            edges.add(triple)
    for item in nodes.values():
        if item['kind'] == 'hypothesis':
            item.setdefault('semantic_review', {'status':'quarantined','reasons':['legacy_hypothesis_requires_review']})
            decision = next((d for d in decisions if d['profile'] == item['profile']
                and d['source_repo'].lower() == item['source'].lower()
                and d['mechanism'] == item['mechanism'] and d['commit'] == item['commit']
                and 0 <= (now-stamp(d['observed_at'])).total_seconds() <= d.get('valid_days',30)*86400), None)
            item['decision'] = decision['decision'] if decision else 'unreviewed'
    state['nodes'] = sorted(nodes.values(), key=lambda n: n['id'])
    state['edges'] = [dict(zip(('from', 'relation', 'to'), triple)) for triple in sorted(edges)]
    state['decisions'] = decisions
    state['experiments'] = experiment_queue(ideas)
    state['coverage'] = {'profiles': len(profiles), 'source_commits_observed': len(snapshots),
        'hypotheses': sum(n['kind'] == 'hypothesis' for n in nodes.values()),
        'decision_counts': {choice: sum(d['decision'] == choice for d in decisions)
                            for choice in ('reject', 'watch', 'study', 'trial')},
        'collected_at': now.isoformat()}
    return bound_working_graph(state, fresh_nodes)


def bound_working_graph(state, fresh_nodes):
    """Fit complete outgoing evidence bundles; immutable generations stay intact."""
    nodes = {n['id']: n for n in state['nodes']}
    outgoing = {identity: [] for identity in nodes}
    for edge in state['edges']:
        outgoing[edge['from']].append((edge['from'], edge['relation'], edge['to']))
    # Reserve metadata at its maximum counts before adding arrays. Counts only
    # decrease, so replacing these values cannot exceed the byte reservation.
    state['retention'] = {'method': 'bounded_evidence_bundles', 'byte_limit': MAX_BYTES,
                          'omitted_nodes': len(nodes), 'omitted_edges': len(state['edges'])}
    base = {**state, 'nodes': [], 'edges': []}
    size = len(canonical(base))
    selected_nodes, selected_edges = set(), set()
    node_sizes = {identity: len(canonical(node)) for identity, node in nodes.items()}
    edge_sizes = {edge: len(canonical(dict(zip(('from', 'relation', 'to'), edge))))
                  for edges in outgoing.values() for edge in edges}

    def include(identity):
        nonlocal size
        pending, additions, links = [identity], set(), set()
        while pending:
            current = pending.pop()
            if current in additions or current in selected_nodes:
                continue
            additions.add(current)
            for edge in outgoing[current]:
                links.add(edge)
                pending.append(edge[2])
        links -= selected_edges
        cost = sum(node_sizes[n] for n in additions) + sum(edge_sizes[e] for e in links)
        cost += max(0, len(selected_nodes) + len(additions) - 1) - max(0, len(selected_nodes) - 1)
        cost += max(0, len(selected_edges) + len(links) - 1) - max(0, len(selected_edges) - 1)
        if (size + cost > MAX_BYTES or len(selected_nodes) + len(additions) > 8000
                or len(selected_edges) + len(links) > 30000):
            return
        size += cost
        selected_nodes.update(additions)
        selected_edges.update(links)

    # Current project context first, then fresh hypotheses in profile rounds,
    # then recent historical hypotheses. A rejected bundle contributes nothing.
    for identity in sorted(fresh_nodes):
        if nodes[identity]['kind'] in {'project', 'pillar', 'bottleneck'}:
            include(identity)
    groups = {}
    for identity in sorted(fresh_nodes):
        if nodes[identity]['kind'] == 'hypothesis':
            groups.setdefault(nodes[identity]['profile'], []).append(identity)
    for index in range(max(map(len, groups.values()), default=0)):
        for profile in sorted(groups):
            if index < len(groups[profile]):
                include(groups[profile][index])
    for identity in sorted(nodes, key=lambda n: (n in fresh_nodes,
                           nodes[n].get('last_seen', ''), n), reverse=True):
        include(identity)
    state['nodes'] = [nodes[n] for n in sorted(selected_nodes)]
    state['edges'] = [dict(zip(('from', 'relation', 'to'), e)) for e in sorted(selected_edges)]
    state['retention']['omitted_nodes'] -= len(selected_nodes)
    state['retention']['omitted_edges'] -= len(selected_edges)
    state['coverage']['hypotheses'] = sum(n['kind'] == 'hypothesis' for n in state['nodes'])
    return validate_state(state)


def critical_review(card, alternatives):
    return {'method': 'deterministic_evidence_gate_not_semantic_peer_review',
        'unresolved': sorted(set(card['blockers']) | {'benefit_unmeasured', 'maintenance_cost_unmeasured',
            'consumer_already_supports_mechanism_unknown', 'counterevidence_search_required'}),
        'alternative_sources': sorted({c['source'] for c in alternatives
            if c['mechanism'] == card['mechanism'] and c['source'] != card['source']})[:3],
        'smaller_alternative': 'Compare current behavior and a minimal change before adopting a dependency.',
        'ready_for_adoption': False}


def experiment_queue(ideas):
    queue = []
    for profile, result in sorted(ideas.items()):
        for card in result.get('shortlist', []):
            queue.append({'id': card['id'], 'profile': profile, 'source': card['source'], 'commit': card['commit'],
                'mechanism': card['mechanism'], 'protocol': card['experiment'], 'acceptance': card['acceptance'],
                'status': 'protocol_prepared_requires_source_review', 'executed': False,
                'baseline_required': True, 'network': 'disabled_in_trial_design',
                'resource_ceiling_required': True, 'source_code_execution_authorized': False,
                'benefit_verified': False})
    return queue[:200]


def adaptive_order(names, previous, associations, knowledge, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    order = {name: index for index, name in enumerate(names)}
    observations = {n['source'].lower() for n in knowledge.get('nodes', []) if n['kind'] == 'source'}
    coverage = {}
    for node in knowledge.get('nodes', []):
        if node['kind'] == 'hypothesis':
            coverage[node['profile']] = coverage.get(node['profile'], 0) + 1
    decisions = knowledge.get('decisions', [])
    validate_inputs([], decisions)
    def priority(name):
        old = previous.get(name, {})
        unseen = not old.get('observed_at')
        age = max(0, (now-stamp(old['observed_at'])).total_seconds()) if not unseen else float('inf')
        feedback = [d for d in decisions if d['source_repo'].lower() == name.lower()
                    and 0 <= (now-stamp(d['observed_at'])).total_seconds() <= d.get('valid_days',30)*86400]
        # Rejections apply to the exact observed source commit only. Unknown or
        # changed commits must remain eligible to avoid suppressing discoveries.
        positive = any(d['decision'] in ('study', 'trial') for d in feedback)
        scarce = min((coverage.get(p, 0) for p in associations.get(name, [])), default=0)
        # Age buckets precede feedback so thousands of low-coverage sources
        # cannot indefinitely starve a source that already has a hypothesis.
        age_bucket = int(age // 3600) if not unseen else 0
        return (not unseen, age < 3600, -age_bucket, not positive, scarce,
                name.lower() in observations, order[name])
    return sorted(dict.fromkeys(names), key=priority)
