"""Compare the actual web inference paths, including repeated GPU requests."""
import json
from urllib.request import Request, urlopen
from backend import MODELS

def post(route, **data):
    req = Request('http://127.0.0.1:18765/'+route, json.dumps(data).encode(),
                  {'Content-Type':'application/json'})
    with urlopen(req,timeout=120) as response:
        return json.load(response)

failures = []
for model in MODELS:
    prompts = ['The capital of France is','1 + 1 =','The capital of France is']
    for backend in ('cpu','gpu'):
        config = dict(model=model,backend=backend)
        loaded = post('load',**config)
        assert loaded['backend']==backend
        results = [post('generate',text=p,limit=12,**config) for p in prompts]
        assert results[0]==results[-1]
        if backend=='cpu':
            golden = results
        else:
            for ref,out in zip(golden,results):
                assert ref['model']==out['model']
                print(out['model'],ref['ids'],out['ids'],flush=True)
                if ref['ids']!=out['ids']:
                    failures.append(out['model'])
assert not failures, failures
