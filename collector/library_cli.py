"""Query/feedback CLI. No query content is written to public logs or telemetry."""
import argparse
import json
import os
from pathlib import Path
import sys

from radar import SourceError
from research_library import retrieve, record_feedback
from semantic_filter import LocalEncoder
from vault_store import Vault


def read_json(path):
    with Path(path).open('rb') as stream:raw=stream.read(2_000_001)
    if len(raw)>2_000_000:raise ValueError('Input budget exceeded')
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('Expected JSON object')
    return value


def main():
    parser=argparse.ArgumentParser(description='Private research library; never run queries in public CI.')
    parser.add_argument('action',choices=['query','feedback'])
    parser.add_argument('--request',required=True,help='Local private JSON request; avoids query in process arguments')
    parser.add_argument('--index',help='Previously authorized local per-profile library JSON')
    parser.add_argument('--feedback-events',help='Authorized local per-profile feedback JSON, for offline query')
    parser.add_argument('--lexical-only',action='store_true')
    parser.add_argument('--reranker-dir',help='Opt-in verified local reranker directory; never downloads')
    args=parser.parse_args()
    try:
        request=read_json(args.request);profile=request.get('profile','')
        from radar import SLUG
        if not SLUG.fullmatch(profile):raise ValueError('Invalid profile')
        vault=None;revision=None;feedback={}
        if args.index:
            index=read_json(args.index)
            feedback=read_json(args.feedback_events) if args.feedback_events else {}
        else:
            vault=Vault(os.environ['VAULT_REPOSITORY'],os.environ['VAULT_TOKEN'])
            revision=vault.revision()
            pillar=request.get('pillar','')
            if not SLUG.fullmatch(pillar):raise ValueError('Invalid pillar')
            index=vault.read('data/profiles/'+profile+'/library/'+pillar+'.json',ref=revision)
            feedback=vault.read('data/profiles/'+profile+'/library-feedback.json',{},ref=revision)
        if args.action=='feedback':
            if not vault:raise ValueError('Feedback requires configured private storage')
            result=record_feedback(vault,index,request)
        else:
            encoder=None
            if not args.lexical_only:
                try:encoder=LocalEncoder(os.environ['SEMANTIC_MODEL_DIR'])
                except Exception:pass
            reranker=None
            if args.reranker_dir and not args.lexical_only:
                try:
                    from library_reranker import LocalReranker
                    reranker=LocalReranker(args.reranker_dir)
                except Exception:
                    pass
            result=retrieve(index,request,encoder,feedback,reranker=reranker)
            if args.reranker_dir and reranker is None:
                result['reranking']='unavailable_fallback'
            result['library_revision']=revision
            budget=request.get('max_chars',12000)
            while len(json.dumps(result,ensure_ascii=False))>budget and result['items']:result['items'].pop()
            if not result['items']:result['status']='insufficient_evidence'
            for _ in range(3):result['chars']=len(json.dumps(result,ensure_ascii=False))
        print(json.dumps(result,ensure_ascii=False));return 0
    except (SourceError,ValueError,KeyError,TypeError,OSError):
        print(json.dumps({'status':'library_unavailable','private_details_logged':False}),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
