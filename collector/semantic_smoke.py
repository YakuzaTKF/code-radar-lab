"""Small bilingual model smoke test; not a production precision benchmark."""
import json
import os
import datetime as dt
import hashlib
from semantic_filter import LocalEncoder, cosine


def library_check(model):
    from research_library import retrieve
    from semantic_filter import POLICY
    text='Persist completed task identifiers and replay unfinished jobs after a worker restart. A durable checkpoint records pending work and prevents duplicate deliveries.'
    index={'schema_version':1,'profile':'example','pillars':['continuity'],
        'generated_at':dt.datetime.now(dt.timezone.utc).isoformat(),'cards':[{
            'id':'a'*20,'profile':'example','pillars':['continuity'],'source':'sample/source','commit':'a'*40,
            'mechanism':'durable-state','policy':POLICY,'status':'screened_hypothesis',
            'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'title':'Durable execution',
            'need':['Continuity'],'acceptance':['No duplicate deliveries'],
            'evidence':[{'path':'src/worker.py','url':'https://github.com/sample/source/blob/'+'a'*40+'/src/worker.py',
                'start_line':1,'end_line':len(text.splitlines()),'text':text,'file_sha256':hashlib.sha256(text.encode()).hexdigest(),
                'excerpt_sha256':hashlib.sha256(text.encode()).hexdigest()}]}]}
    result=retrieve(index,{'profile':'example','pillar':'continuity',
        'question':'Retomar tarefas após interrupções sem duplicar entregas.'},model)
    if result['retrieval_mode']!='bm25_semantic_rrf' or not result['items']:
        raise ValueError('Bilingual library retrieval fixture failed')


def main():
    model = LocalEncoder(os.environ['SEMANTIC_MODEL_DIR'])
    triples = [
      ('Retomar tarefas após interrupções sem duplicar entregas.',
       'Persist completed task identifiers and replay unfinished jobs after a worker restart.',
       'Predict restaurant meal prices from customer reviews.'),
      ('Controlar a fila e cancelar trabalhos para limitar memória e latência.',
       'Bound the in flight job queue, propagate cancellation and apply backpressure to producers.',
       'Design a colorful registration form and a restaurant booking website.'),
      ('Validar duração e qualidade de áudio e vídeo depois da renderização.',
       'Probe encoded video duration, audio loudness and missing frames before delivering the output.',
       'Classify biological genes and forecast crop harvests.')]
    scores = []
    for query, related, unrelated in triples:
        q,a,b = model.encode([query,related,unrelated])
        positive,negative = cosine(q,a),cosine(q,b)
        if positive < .28 or positive < negative+.10:
            raise ValueError('Semantic bilingual fixture separation failed')
        scores.append({'related':round(positive,3),'unrelated':round(negative,3)})
    library_check(model)
    print(json.dumps({'semantic_model_smoke':'passed','bilingual_cases':len(triples),
                      'scores':scores,'library_hybrid_smoke':'passed','production_precision_measured':False}))


if __name__ == '__main__':
    main()

