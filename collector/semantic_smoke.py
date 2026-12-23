"""Small bilingual model smoke test; not a production precision benchmark."""
import json
import os
from semantic_filter import LocalEncoder, cosine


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
    print(json.dumps({'semantic_model_smoke':'passed','bilingual_cases':len(triples),
                      'scores':scores,'production_precision_measured':False}))


if __name__ == '__main__':
    main()
