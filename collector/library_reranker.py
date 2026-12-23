"""Pinned, local CPU cross-encoder. Initialization never downloads artifacts."""
import argparse
import json
from pathlib import Path
from semantic_filter import checksum

MODEL = 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1'
REVISION = '1427fd652930e4ba29e8149678df786c240d8825'
FILES = {
    'onnx/model_quint8_avx2.onnx': '6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b',
    'tokenizer.json': '62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626',
}


class LocalReranker:
    def __init__(self, directory):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        root = Path(directory)
        if any(checksum(root/name) != expected for name, expected in FILES.items()):
            raise ValueError('Reranker integrity failure')
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(root/'onnx/model_quint8_avx2.onnx'),
            sess_options=options, providers=['CPUExecutionProvider'])
        self.tokenizer = Tokenizer.from_file(str(root/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=1, pad_token='<pad>')

    def score(self, question, passages):
        if len(passages) > 20 or len(question) > 1000:
            raise ValueError('Reranker input budget')
        scores = []
        for start in range(0, len(passages), 4):
            batch = passages[start:start+4]
            encoded = self.tokenizer.encode_batch([(question, p[:4800]) for p in batch])
            arrays = {name: self.np.asarray([getattr(e, attr) for e in encoded], dtype=self.np.int64)
                for name, attr in [('input_ids', 'ids'), ('attention_mask', 'attention_mask'), ('token_type_ids', 'type_ids')]}
            output = self.session.run(None, {i.name: arrays[i.name] for i in self.session.get_inputs()})[0]
            logits = self.np.asarray(output).reshape(-1)
            if len(logits) != len(batch) or not self.np.isfinite(logits).all():
                raise ValueError('Invalid reranker output')
            scores.extend(float(v) for v in logits)
        return scores  # Logits are ranking signals, not calibrated probabilities.


def prepare(directory):
    from huggingface_hub import hf_hub_download
    for name in FILES:
        hf_hub_download(MODEL, name, revision=REVISION, local_dir=directory, token=False)
    LocalReranker(directory)
    print(json.dumps({'reranker_ready': True, 'revision': REVISION, 'license': 'Apache-2.0'}))


def smoke(directory):
    model = LocalReranker(directory)
    cases = [
        ('Como retomar tarefas sem duplicar entregas?', 'Persist completed job identifiers and replay unfinished tasks after restart.', 'Predict restaurant prices from reviews.'),
        ('Como verificar áudio e vídeo após renderização?', 'Probe encoded video duration and audio loudness before delivery.', 'Persist customer shopping cart records.'),
    ]
    for question, positive, negative in cases:
        scores = model.score(question, [positive, negative])
        if scores[0] <= scores[1]:
            raise ValueError('Bilingual reranker smoke failed')
    print(json.dumps({'reranker_smoke': 'passed', 'cases': len(cases), 'production_quality_verified': False}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--prepare')
    parser.add_argument('--smoke')
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare)
    if args.smoke:
        smoke(args.smoke)
