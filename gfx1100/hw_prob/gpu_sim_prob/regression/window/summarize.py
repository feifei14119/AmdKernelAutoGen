from pathlib import Path
import json,sys,collections,statistics as st
p=Path(sys.argv[1])
batches=[json.load(open(p/f'cut{i}'/'mixed_drain.json')) for i in [1,2,3]]
for batch in batches:
 assert batch['artifacts']['exposure.inc']=='bf73dffbb13b7fc47182d08c84a1b8a731bf318a7e4ba15fd88780e81c6fa78c'
def key(row):
 return tuple(row[f] for f in ['pipe','waves','policy','burst','group','cut'])
keys=[key(row) for row in batches[0]['results']]
assert len(keys)==len(set(keys))==432
results=[]
for triple in zip(*(b['results'] for b in batches),strict=True):
 q=key(triple[0])
 assert all(key(row)==q for row in triple)
 costs=[r['slope']['median'] for r in triple]
 noise=[r['by_length']['1']['median'] for r in triple]
 mid=[r['midpoint_residual']['median'] for r in triple]
 results.append(dict(condition=q,slope=costs,zero=noise,residual=mid,median=st.median(costs)))
 if q[0:2]==('matrix',4) and q[2]!='rotating':
  print(*q,costs,noise,mid)
(p/'mixed-check.json').write_text(json.dumps(results,indent=1))
