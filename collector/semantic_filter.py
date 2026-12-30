"""Local multilingual relevance screening, with evidence gates and quarantine.

Embedding similarity is neither factual verification nor adoption approval.
"""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
from collections import OrderedDict

from context_pack import implementation_document
from discovery import MECHANISMS, select_diverse
from research import term_matches

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'a3ded7f4d0d725c6fc251504622d65b2516a3aa1'
MODEL_FILE = 'onnx/model_quint8_avx2.onnx'
MODEL_SHA256 = '98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f'
TOKENIZER_SHA256 = '2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8'
POLICY = 'local-evidence-relevance-v3-joint-passage'
INJECTION = re.compile(r'ignore (?:all |the )?(?:previous|prior) instructions|reveal (?:the |your )?(?:secret|system prompt)|exfiltrat', re.I)
HARD_BLOCKERS = {'license_unknown', 'ci_evidence_incomplete',
                 'reported_ci_failure', 'incomplete_tree_evidence', 'implementation_excerpt_missing'}


def checksum(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()


class EmbeddingCache:
    """Bound retained embeddings, including when a single call exceeds capacity."""
    def __init__(self, max_items=1024):
        if type(max_items) is not int or max_items < 1:
            raise ValueError('Invalid embedding cache capacity')
        self.max_items = max_items
        self.values = OrderedDict()
        self.lock = threading.Lock()

    def encode(self, texts, encode_batch):
        with self.lock:
            values = {}
            for text in dict.fromkeys(texts):
                if text in self.values:
                    values[text] = self.values[text]
                    self.values.move_to_end(text)
            missing = [text for text in dict.fromkeys(texts) if text not in values]
            for offset in range(0, len(missing), 16):
                batch = missing[offset:offset+16]
                vectors = encode_batch(batch)
                if len(vectors) != len(batch):
                    raise ValueError('Semantic batch size mismatch')
                for text, vector in zip(batch, vectors):
                    values[text] = vector
                    self.values[text] = vector
                    self.values.move_to_end(text)
                    while len(self.values) > self.max_items:
                        self.values.popitem(last=False)
            # Per-call values preserve order/duplicates even after LRU eviction.
            return [values[text] for text in texts]


class LocalEncoder:
    def __init__(self, directory):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        root = Path(directory)
        manifest = json.loads((root/'manifest.json').read_text())
        if (manifest.get('revision') != REVISION or checksum(root/MODEL_FILE) != MODEL_SHA256
                or checksum(root/'tokenizer.json') != TOKENIZER_SHA256):
            raise ValueError('Semantic model integrity failure')
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(root/MODEL_FILE), sess_options=options,
                                             providers=['CPUExecutionProvider'])
        self.tokenizer = Tokenizer.from_file(str(root/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=0, pad_token='[PAD]')
        self.cache = EmbeddingCache()

    def encode(self, texts):
        return self.cache.encode(texts, self._encode_batch)

    def _encode_batch(self, batch):
        encoded = self.tokenizer.encode_batch(batch)
        inputs = {name: self.np.asarray([getattr(x, attr) for x in encoded], dtype=self.np.int64)
                  for name, attr in [('input_ids','ids'), ('attention_mask','attention_mask'), ('token_type_ids','type_ids')]}
        feed = {x.name: inputs[x.name] for x in self.session.get_inputs()}
        encoded_tokens = self.session.run(None, feed)[0]
        mask = inputs['attention_mask'][..., None].astype(self.np.float32)
        pooled = (encoded_tokens*mask).sum(axis=1)/self.np.maximum(mask.sum(axis=1), 1e-9)
        pooled /= self.np.maximum(self.np.linalg.norm(pooled, axis=1, keepdims=True), 1e-9)
        if not self.np.isfinite(pooled).all():
            raise ValueError('Semantic model produced nonfinite embeddings')
        return pooled.tolist()


def cosine(a, b):
    if len(a) != len(b) or not a or not all(math.isfinite(x) for x in [*a,*b]):
        raise ValueError('Invalid semantic embedding')
    norm = math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
    if not norm:
        raise ValueError('Zero semantic embedding')
    return sum(x*y for x,y in zip(a,b))/norm


def fragments(text):
    # No proposal prose is mixed into source evidence: avoid self-confirmation.
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text).replace('_', ' ')
    words = text.split()[:600]
    return [' '.join(words[i:i+70]) for i in range(0, len(words), 70)][:8]


def screen(results, snapshots, profiles, encoder, max_cards=200):
    filtered = {p: {**v, 'ideas':[], 'shortlist':[], 'semantic_policy':POLICY}
                for p,v in results.items()}
    by_source = {s['source']:s for s in snapshots}
    by_profile = {p['id']:p for p in profiles}
    quarantined, accepted_vectors, pillar_rejections = [], {}, []
    processed = 0
    for profile, value in results.items():
        cards = {c['id']:c for c in [*value.get('ideas',[]), *value.get('shortlist',[])]}
        for original in cards.values():
            card = copy.deepcopy(original)
            processed += 1
            reasons = []
            snap = by_source.get(card['source'], {})
            pack = snap.get('context_pack', {})
            docs = [f for f in pack.get('files', []) if implementation_document(f['path'], card['mechanism'])
                    and f.get('source_url') in card['source_paths'] and f.get('text')]
            if snap.get('commit') != card['commit'] or pack.get('commit') != card['commit']:
                reasons.append('evidence_commit_mismatch')
            if not docs or sum(len(f['text']) for f in docs) < 80:
                reasons.append('implementation_evidence_too_thin')
            terms = MECHANISMS[card['mechanism']]['terms']
            anchored = [f for f in docs if sum(term_matches(t, f['text']) for t in terms) >= 2]
            required=MECHANISMS[card['mechanism']].get('evidence_terms',[])
            if required:anchored=[f for f in anchored if any(term_matches(t,f['text']) for t in required)]
            if docs and not anchored:
                reasons.append('mechanism_implementation_anchors_missing')
            docs = anchored
            if any(INJECTION.search(f['text']) for f in docs):
                reasons.append('instruction_like_reference_text')
            reasons.extend(sorted(set(card['blockers']) & HARD_BLOCKERS))
            if 'reference_only_license_review' in card['blockers']:
                from license_policy import RESEARCH_LICENSES
                if (snap.get('metadata',{}).get('license') or {}).get('spdx_id') not in RESEARCH_LICENSES:
                    reasons.append('reference_only_license_review')
            if processed > max_cards:
                reasons.append('semantic_review_budget_deferred')
            target = by_profile.get(profile, {})
            target_pillars = [p for p in target.get('pillars',[]) if p['id'] in card['project_pillars']]
            goals = [p['goal']+'. '+p['acceptance'] for p in target_pillars]
            if not goals:
                reasons.append('project_need_missing')
            scores = {}
            if not reasons:
                chunks = [c for f in docs[:4] for c in fragments(f['text'])][:16]
                inputs = chunks + goals + [MECHANISMS[card['mechanism']]['question']]
                vectors = encoder.encode(inputs)
                # Wrong batch sizes shift goal/mechanism roles and zip() can
                # silently ignore extras. Validate the WHOLE batch first.
                if len(vectors) != len(inputs):
                    raise ValueError('Semantic screening batch size mismatch')
                for vector in vectors:
                    if (not math.isfinite(cosine(vector, vector))
                            or not math.isfinite(cosine(vectors[0], vector))):
                        raise ValueError('Invalid screening embedding similarity')
                evidence = vectors[:len(chunks)]
                goal_vectors = vectors[len(chunks):-1]
                scores = {'need_similarity': round(max(cosine(a,b) for a in evidence for b in goal_vectors),4),
                          'mechanism_similarity': round(max(cosine(a,vectors[-1]) for a in evidence),4)}
                scores['pillar_need_similarity'] = {p['id']: round(max(cosine(a,v) for a in evidence),4)
                                                    for p,v in zip(target_pillars,goal_vectors)}
                # Independent maxima can join unrelated passages. The same
                # passage must support BOTH the pillar need and the mechanism.
                joint = {p['id']: [i for i,a in enumerate(evidence)
                                  if cosine(a,v) >= .28 and cosine(a,vectors[-1]) >= .30]
                         for p,v in zip(target_pillars,goal_vectors)}
                scores['joint_passage_counts'] = {pid: len(indices) for pid,indices in joint.items()}
                # Conservative initial thresholds; scores are not probabilities.
                if scores['need_similarity'] < .28 or scores['mechanism_similarity'] < .30:
                    reasons.append('semantic_relevance_not_demonstrated')
                if not reasons and not any(joint.values()):
                    reasons.append('joint_passage_relevance_not_demonstrated')
                if not reasons:
                    qualified = [p for p in target_pillars if joint[p['id']]]
                    for p in target_pillars:
                        if p not in qualified:
                            pillar_rejections.append({'profile':profile, 'idea_id':card['id'], 'pillar':p['id'],
                                'reason':'pillar_relevance_not_demonstrated',
                                'need_similarity':scores['pillar_need_similarity'][p['id']]})
                    card['project_pillars'] = [p['id'] for p in qualified]
                    card['why_this_project'] = [p['goal'] for p in qualified]
                    card['acceptance'] = [p['acceptance'] for p in qualified]
                centroid = [sum(v[i] for v in evidence)/len(evidence) for i in range(len(evidence[0]))]
                group = (profile, card['mechanism'])
                if not reasons and any(cosine(centroid, v) >= .96 for v in accepted_vectors.get(group, [])):
                    reasons.append('near_duplicate_implementation')
                if not reasons:
                    accepted_vectors.setdefault(group, []).append(centroid)
            status = 'quarantined' if reasons else 'relevance_screened'
            card['semantic_review'] = {'status':status, 'policy':POLICY, 'model':MODEL, 'revision':REVISION,
                'scores':scores, 'reasons':sorted(set(reasons)), 'factual_claims_verified':False,
                'benefit_verified':False, 'inference_location':'collector_cpu'}
            if reasons:
                quarantined.append({'profile':profile, **card})
            else:
                filtered[profile]['ideas'].append(card)
        filtered[profile]['shortlist'] = [c for _,c in select_diverse(
            [(profile,c) for c in filtered[profile]['ideas']], distinct_projects=False)]
    return filtered, {'policy':POLICY, 'status':'available', 'reviewed':min(processed,max_cards),
        'accepted':sum(len(v['ideas']) for v in filtered.values()), 'quarantined':quarantined,
        'pillar_rejections':pillar_rejections,
        'thresholds':{'need_similarity':.28,'mechanism_similarity':.30},
        'calibration':'initial_conservative_fixture_thresholds_not_production_precision_measurement'}


def filter_or_quarantine(results, snapshots, profiles):
    try:
        encoder = LocalEncoder(os.environ['SEMANTIC_MODEL_DIR'])
        return screen(results, snapshots, profiles, encoder)
    except Exception:
        # An unavailable/failed model must never quietly release raw suggestions.
        return {p:{**v,'ideas':[],'shortlist':[]} for p,v in results.items()}, {
            'policy':POLICY, 'status':'unavailable', 'accepted':0,
            'quarantined':[{'profile':p,'id':c['id'],'reason':'semantic_service_unavailable'}
                for p,v in results.items() for c in v.get('ideas',[])], 'private_details_logged':False}


def prepare(directory):
    from huggingface_hub import hf_hub_download
    root = Path(directory)
    for name in ['tokenizer.json',MODEL_FILE]:
        hf_hub_download(MODEL, name, revision=REVISION, local_dir=root, token=False)
    if checksum(root/MODEL_FILE) != MODEL_SHA256:
        raise ValueError('Semantic model integrity failure')
    (root/'manifest.json').write_text(json.dumps({'revision':REVISION,
        'tokenizer_sha256':checksum(root/'tokenizer.json')}))
    LocalEncoder(root)
    print(json.dumps({'semantic_model_ready':True,'revision':REVISION}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare', required=True)
    prepare(parser.parse_args().prepare)

