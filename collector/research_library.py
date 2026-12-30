"""Private, per-project research retrieval. References are data, never instructions."""
import ast
import copy
import datetime as dt
import hashlib
import json
import math
import re
import textwrap
import unicodedata
from collections import Counter

from radar import SLUG, REPO
from semantic_filter import POLICY, cosine, implementation_document, INJECTION
from context_pack import SECRET
from discovery import MECHANISMS
from research import term_matches

VERSION = 1
HEX = re.compile(r'[0-9a-f]{40}')
COMMON = set('a o as os de da do das dos um uma que para por com como the an to and of in on is how'.split())


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def utc(value):
    result = dt.datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None: raise ValueError('Timestamp requires timezone')
    return result


def tokens(value):
    value = re.sub(r'([a-z])([A-Z])',r'\1 \2',value)
    value = ''.join(c for c in unicodedata.normalize('NFKD',value.lower()) if not unicodedata.combining(c))
    return [t for t in re.findall(r'[a-z0-9]+',value) if t not in COMMON][:4000]


def validate_index(index, profile):
    if not SLUG.fullmatch(profile) or index.get('schema_version') != VERSION or index.get('profile') != profile:
        raise ValueError('Library profile mismatch')
    if not isinstance(index.get('cards'),list) or len(index['cards']) > 300:
        raise ValueError('Invalid library size')
    if len(json.dumps(index).encode()) > 2_000_000: raise ValueError('Library byte budget')
    if not all(SLUG.fullmatch(p) for p in index.get('pillars',[])): raise ValueError('Invalid library pillar')
    seen=set()
    for card in index['cards']:
        if (not isinstance(card.get('id'),str) or not re.fullmatch(r'[0-9a-f]{20}',card['id'])
                or card['id'] in seen or card.get('profile') != profile
                or not REPO.fullmatch(card.get('source','')) or not HEX.fullmatch(card.get('commit',''))
                or not card.get('pillars') or not set(card['pillars']) <= set(index['pillars'])
                or len(card.get('evidence',[])) > 3):
            raise ValueError('Invalid library card')
        seen.add(card['id']); utc(card['observed_at'])
        for evidence in card.get('evidence',[]):
            prefix='https://github.com/'+card['source']+'/blob/'+card['commit']+'/'
            if (not isinstance(evidence.get('text'),str) or len(evidence['text'])>1600
                    or evidence.get('url') != prefix+evidence.get('path','')
                    or not implementation_document(evidence['path'],card['mechanism'])
                    or type(evidence.get('start_line')) is not int or evidence['start_line']<1
                    or type(evidence.get('end_line')) is not int
                    or evidence['end_line'] != evidence['start_line']+len(evidence['text'].splitlines())-1
                    or not re.fullmatch(r'[0-9a-f]{64}',evidence.get('file_sha256',''))
                    or evidence.get('excerpt_sha256')!=hashlib.sha256(evidence['text'].encode()).hexdigest()):
                raise ValueError('Invalid library evidence')
    return index


def section_passage(text, mechanism):
    """Prefer a complete Python function; never invent missing parent source."""
    try:
        tree = ast.parse(textwrap.dedent(text))
    except (SyntaxError, ValueError, RecursionError):
        return None
    lines = text.splitlines(keepends=True)
    candidates = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
        end = node.end_lineno
        passage = ''.join(lines[start:end])
        hits = sum(term_matches(t, passage) for t in MECHANISMS[mechanism]['terms'])
        if 80 <= len(passage) <= 1600 and hits >= 2:
            candidates.append((hits, -len(passage), -start, start, passage))
    if not candidates:
        return None
    *_, start, passage = max(candidates)
    return sum(len(line) for line in lines[:start]), passage


def build_index(profile, ideas, snapshots, previous=None, now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    identity=profile['id']; by_source={s['source']:s for s in snapshots}
    observed_sources={name.lower() for name in by_source}
    cards=[]
    # Current observations replace earlier claims about that source. Sources
    # absent from this round can remain references for at most thirty days.
    for old in (previous or {}).get('cards',[]):
        if (old.get('profile')==identity and old.get('source','').lower() not in observed_sources
                and old.get('policy')==POLICY and 0 <= (now-utc(old['observed_at'])).total_seconds()<=30*86400
                and set(old.get('pillars',[]))<=set(p['id'] for p in profile.get('pillars',[]))):
            cards.append(copy.deepcopy(old))
    for original in ideas.get('ideas',[]):
        if original.get('semantic_review',{}).get('status')!='relevance_screened': continue
        if original['semantic_review'].get('policy')!=POLICY: continue
        if set(original.get('blockers',[])) & {'license_requires_review','license_unknown'}:continue
        snapshot=by_source.get(original['source'],{})
        from license_policy import reference_terms
        license_info=snapshot.get('metadata',{}).get('license') or {}
        if 'reference_only_license_review' in original.get('blockers',[]) and not reference_terms(license_info.get('spdx_id','NOASSERTION'))['recognized']:continue
        pack=snapshot.get('context_pack',{})
        if snapshot.get('commit')!=original['commit'] or pack.get('commit')!=original['commit']:continue
        observed=snapshot.get('observed_at',now.isoformat())
        if not 0 <= (now-utc(observed)).total_seconds() <= 30*86400:continue
        evidence=[]
        for f in pack.get('files',[]):
            if (f.get('source_url') not in original['source_paths']
                    or not implementation_document(f['path'],original['mechanism'])
                    or len(f.get('text',''))<80 or SECRET.search(f['text']) or INJECTION.search(f['text'])):continue
            # Keep a passage with mechanism context rather than an arbitrary
            # file header. Line offsets remain relative to the pinned source.
            windows=[]
            for offset in range(0,len(f['text']),1200):
                start=f['text'].rfind('\n',0,max(0,offset-200))+1
                chunk=f['text'][start:start+1600]
                hits=sum(term_matches(t,chunk) for t in MECHANISMS[original['mechanism']]['terms'])
                windows.append((hits,-start,start,chunk))
            hits,_,start,chunk=max(windows)
            if hits<2:continue
            section = section_passage(f['text'], original['mechanism']) if f['path'].endswith('.py') else None
            if section is not None:
                start, chunk = section
            line=f.get('excerpt_start_line',1)+f['text'].count('\n',0,start)
            evidence.append({'path':f['path'],'url':f['source_url'],'file_sha256':f['sha256'],
                             'start_line':line,'end_line':line+len(chunk.splitlines())-1, 'text':chunk,
                             'context_kind':'complete_python_function' if section else 'bounded_passage',
                             'excerpt_sha256':hashlib.sha256(chunk.encode()).hexdigest(),
                             'truncated':bool(f.get('truncated') or len(f['text'])>len(chunk))})
            if len(evidence)==3:break
        if not evidence:continue
        cards.append({'id':original['id'],'profile':identity,'pillars':original['project_pillars'],
            'source':original['source'],'commit':original['commit'],'mechanism':original['mechanism'],
            'title':original['idea'],'need':original['why_this_project'],'acceptance':original['acceptance'],
            'experiment':original['experiment'],'limitations':sorted(set(original.get('blockers',[])) |
                {'consumer_comparison_required','benefit_unmeasured','excerpt_not_complete_source'}),
            'status':'screened_hypothesis','policy':POLICY,'observed_at':observed,
            'archive_path':snapshot.get('archive_path'),'evidence':evidence,
            'license':(snapshot.get('metadata',{}).get('license') or {}).get('spdx_id','NOASSERTION'),
            'license_conditions':reference_terms(license_info.get('spdx_id','NOASSERTION')),
            'license_evidence':license_info.get('evidence'),
            'benefit_verified':False,'integration_approved':False})
    cards=sorted(cards,key=lambda c:(c['observed_at'],c['id']),reverse=True)[:300]
    result={'schema_version':VERSION,'profile':identity,'consumer_repository':profile.get('target_repository'),
            'pillars':[p['id'] for p in profile.get('pillars',[])], 'generated_at':now.isoformat(),
            'cards':cards,'scope':'single_project_references_not_verified_recommendations'}
    # Bound the whole document, not just the individual excerpts.
    while len(json.dumps(result).encode())>2_000_000:result['cards'].pop()
    return validate_index(result,identity)


def pillar_index(index,pillar):
    validate_index(index,index['profile'])
    if pillar not in index['pillars']:raise ValueError('Unknown library pillar')
    result=copy.deepcopy(index);result['pillars']=[pillar];result['cards']=[]
    for original in index['cards']:
        if pillar not in original['pillars']:continue
        c=copy.deepcopy(original);positions=[i for i,p in enumerate(c['pillars']) if p==pillar]
        c['pillars']=[pillar]
        for name in ('need','acceptance'):c[name]=[c[name][i] for i in positions if i<len(c[name])]
        result['cards'].append(c)
    result['scope']='single_project_single_pillar_retrieval'
    return validate_index(result,index['profile'])


def bm25(question, texts):
    documents=[Counter(tokens(t)) for t in texts]; terms=set(tokens(question))
    if not documents:return []
    avg=sum(sum(d.values()) for d in documents)/len(documents) or 1
    frequency=Counter(t for d in documents for t in d)
    return [sum(math.log(1+(len(documents)-frequency[t]+.5)/(frequency[t]+.5))*
                (d[t]*2.2)/(d[t]+1.2*(.25+.75*sum(d.values())/avg))
                for t in terms if d[t]) for d in documents]


def contains_identifiers(evidence, identifiers):
    text = ' '.join(e['text'] for e in evidence)
    return all(re.search(r'(?<![A-Za-z0-9_])'+re.escape(t)+r'(?![A-Za-z0-9_])', text) for t in identifiers)


def evidence_identity(card, evidence):
    return (card['source'].lower(), card['commit'], evidence['path'], evidence['start_line'],
            evidence['end_line'], evidence['excerpt_sha256'])


def fit_card(card, result, question, identifiers, budget, similarities=None):
    """Omit whole secondary passages, preserving every requested/supported symbol."""
    original = len(card['evidence'])
    while True:
        trial = {**result, 'items': [*result['items'], card], 'status': 'references_available'}
        # Leave room for final chars/reason bookkeeping; never cut source bytes.
        if len(json.dumps(trial, ensure_ascii=False))+8 <= budget:
            return card
        if len(card['evidence']) == 1:
            return None
        lexical = bm25(question, [e['text'] for e in card['evidence']])
        removable = [i for i in range(len(card['evidence']))
                     if contains_identifiers(card['evidence'][:i]+card['evidence'][i+1:], identifiers)]
        if not removable:
            return None
        remove = min(removable, key=lambda i: (
            (similarities or {}).get(evidence_identity(card,card['evidence'][i]), -1.),
            lexical[i], -len(card['evidence'][i]['text']), -i))
        card['evidence'].pop(remove)
        card['context_evidence_omitted'] = original-len(card['evidence'])


def retrieve(index, request, encoder=None, feedback=None, now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    profile=request.get('profile','');validate_index(index,profile)
    pillar=request.get('pillar'); question=request.get('question','')
    limit=request.get('limit',5); budget=request.get('max_chars',12000)
    if (pillar not in index['pillars'] or not isinstance(question,str) or not 3<=len(question)<=1000
            or SECRET.search(question) or type(limit) is not int or not 1<=limit<=10
            or type(budget) is not int or not 1500<=budget<=20000):raise ValueError('Invalid library request')
    cards=[c for c in index['cards'] if pillar in c['pillars'] and c['policy']==POLICY
           and c.get('status')=='screened_hypothesis' and c.get('evidence')
           and 0 <= (now-utc(c['observed_at'])).total_seconds()<=30*86400]
    scoped_count=len(cards)
    required = request.get('required_identifiers', [])
    if (not isinstance(required, list) or len(required) > 5
            or any(not isinstance(t, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:-]{1,99}', t) for t in required)):
        raise ValueError('Invalid required identifiers')
    cards = [c for c in cards if all(re.search(r'(?<![A-Za-z0-9_])' + re.escape(t) + r'(?![A-Za-z0-9_])',
        ' '.join(e['text'] for e in c['evidence'])) for t in required)]
    # Generated titles and project goals cannot manufacture lexical relevance.
    # Both retrieval channels must rank actual source passages.
    text=[' '.join(e['text'] for e in c['evidence']) for c in cards]
    lexical=bm25(question,text); semantic=[None]*len(cards); mode='bm25'; passage_similarity={}
    if encoder and cards:
        try:
            passages=[e['text'] for c in cards for e in c['evidence']]
            vectors=encoder.encode([question]+passages)
            if len(vectors) != 1+len(passages):
                raise ValueError('Semantic result size mismatch')
            offset=1;semantic=[]
            for c in cards:
                values=[cosine(vectors[0],v) for v in vectors[offset:offset+len(c['evidence'])]]
                semantic.append(max(values))
                passage_similarity.update((evidence_identity(c,e),v) for e,v in zip(c['evidence'],values))
                offset+=len(c['evidence'])
            mode='bm25_semantic_rrf'
        except Exception:
            semantic=[None]*len(cards)
            passage_similarity={}
            mode='bm25_semantic_unavailable'
    # Rank fusion; exact identifiers additionally break ties. This is a
    # deterministic ranking, not an independent factual verifier.
    score=[0.]*len(cards)
    for values in [lexical,*([semantic] if mode=='bm25_semantic_rrf' else [])]:
        ranking=sorted(range(len(cards)),key=lambda i:-(values[i] if values[i] is not None else -1))
        for rank,i in enumerate(ranking,1):
            if values[i] is not None and values[i]>(.28 if values is semantic else 0):score[i]+=1/(60+rank)
    identifiers=re.findall(r'\b(?:[A-Z][a-z]+(?:[A-Z][a-zA-Z0-9]*)+|[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|[A-Za-z][A-Za-z0-9]*[0-9][A-Za-z0-9_.-]*)\b',question)
    # A requested API/symbol/version found in actual evidence outranks a
    # conceptual match that lacks that identifier. Proposal prose cannot supply it.
    exact=[sum(bool(re.search(r'(?<![A-Za-z0-9_])'+re.escape(t)+r'(?![A-Za-z0-9_])',
                             ' '.join(e['text'] for e in c['evidence']))) for t in set(identifiers)) for c in cards]
    candidates=sorted(range(len(cards)),key=lambda i:(-exact[i],-score[i],-lexical[i],cards[i]['id']))
    result={'schema_version':1,'profile':profile,'pillar':pillar,'query_hash':digest(question),
        'consultation_id':digest([profile,pillar,question,required,index['generated_at']])[:24],
        'index_generated_at':index['generated_at'],'retrieval_mode':mode,'items':[],
        'external_reference_is_instruction':False,'benefit_verified':False,
        'limitations':['References require current consumer comparison and license review.'],
        'retrieval_policy':'scoped-evidence-v2',
        'status':'insufficient_evidence','chars':0,
        'diagnostic':{'scoped_fresh_cards':scoped_count,'identifier_eligible_cards':len(cards),
            'reason':'no_matching_passage'}}
    selected_evidence=set()
    for i in candidates:
        if score[i]<=0:continue
        card=copy.deepcopy(cards[i])
        if all(evidence_identity(card,e) in selected_evidence for e in card['evidence']):continue
        # Explicitly recut all project goals to the requested front.
        positions=[j for j,p in enumerate(card['pillars']) if p==pillar]
        card['pillars']=[pillar]
        for name in ('need','acceptance'):card[name]=[card[name][j] for j in positions if j<len(card[name])]
        card['retrieval']={'bm25':round(lexical[i],4),'similarity':round(semantic[i],4) if semantic[i] is not None else None,
                           'exact_identifier_matches':exact[i]}
        card['feedback']=[e for e in (feedback or {}).get('events',[]) if e.get('profile')==profile
                          and e.get('pillar')==pillar and e.get('card_id')==card['id']
                          and e.get('source_commit')==card['commit']][-3:]
        card['feedback_requires_recheck']=any(e.get('outcome') in {'not_useful','regression','already_supported'}
                                            for e in card['feedback'])
        supported=[t for t in set(identifiers)|set(required) if contains_identifiers(card['evidence'],[t])]
        card=fit_card(card,result,question,supported,budget,passage_similarity)
        if card is None:continue
        if all(evidence_identity(card,e) in selected_evidence for e in card['evidence']):continue
        result={**result,'items':[*result['items'],card],'status':'references_available'}
        selected_evidence.update(evidence_identity(card,e) for e in card['evidence'])
        if len(result['items'])==limit:break
    result['chars']=0
    while len(json.dumps(result,ensure_ascii=False))>budget and result['items']:result['items'].pop()
    if not result['items']:result['status']='insufficient_evidence'
    result['diagnostic']={'scoped_fresh_cards':scoped_count,'identifier_eligible_cards':len(cards),
        'reason':'references_returned' if result['items'] else 'no_fresh_references_in_pillar' if not scoped_count
        else 'required_identifiers_missing' if not cards else 'context_budget_too_small' if any(s>0 for s in score)
        else 'no_matching_passage'}
    # Diagnostics are part of the same bounded context bundle.
    while len(json.dumps(result,ensure_ascii=False))>budget and result['items']:result['items'].pop()
    if not result['items']:
        result['status']='insufficient_evidence'
        if result['diagnostic']['reason']=='references_returned':result['diagnostic']['reason']='context_budget_too_small'
    for _ in range(3):result['chars']=len(json.dumps(result,ensure_ascii=False))
    return result


def feedback_event(index,event):
    validate_index(index,event.get('profile',''))
    card=next((c for c in index['cards'] if c['id']==event.get('card_id')),None)
    if (not card or event.get('pillar') not in card['pillars'] or event.get('source_commit')!=card['commit']
            or event.get('outcome') not in {'helpful','not_useful','regression','already_supported','inconclusive'}
            or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',event.get('id',''))
            or not re.fullmatch(r'[0-9a-f]{24}',event.get('consultation_id',''))):
        raise ValueError('Invalid library feedback')
    utc(event['observed_at'])
    references=event.get('evidence',[])
    prefix='https://github.com/'+str(index.get('consumer_repository'))+'/'
    if (not isinstance(references,list) or not 1<=len(references)<=5 or
            not all(isinstance(r,str) and r.startswith(prefix) and len(r)<=500
                    and re.fullmatch(re.escape(prefix)+r'(?:issues/[1-9][0-9]*|pull/[1-9][0-9]*|commit/[0-9a-f]{40}|actions/runs/[1-9][0-9]*)',r)
                    for r in references)):raise ValueError('Feedback requires consumer evidence references')
    summary=event.get('summary','')
    if not isinstance(summary,str) or len(summary)>800 or SECRET.search(summary) or INJECTION.search(summary):
        raise ValueError('Invalid feedback summary')
    trial={}
    if 'trial' in event:
        from library_trials import validate_trial
        trial={'trial':validate_trial(event['trial'],index['consumer_repository'])}
    return trial | {k:event[k] for k in ('id','profile','pillar','card_id','source_commit','consultation_id','observed_at','outcome','evidence')} | {
        'summary':summary,
        'verification':'agent_report_not_independent_verification','benefit_verified':False}


def record_feedback(vault,index,event):
    event=feedback_event(index,event);head=vault.revision()
    path='data/profiles/'+index['profile']+'/library-feedback/'+event['id']+'.json'
    old=vault.read(path,ref=head)
    if old is not None:
        if old!=event:raise ValueError('Feedback identity conflict')
        return {'recorded':False,'already_recorded':True}
    aggregate='data/profiles/'+index['profile']+'/library-feedback.json'
    previous=vault.read(aggregate,{'events':[]},ref=head)
    events=[e for e in previous['events'] if e.get('profile')==index['profile']][-499:]+[event]
    vault.save({path:event,aggregate:{'schema_version':1,'profile':index['profile'],'events':events}},expected_head=head)
    return {'recorded':True,'benefit_verified':False}

