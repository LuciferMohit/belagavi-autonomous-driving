from pathlib import Path
import json,torch,collections
from train_city_feedback import Policy
root=Path(__file__).resolve().parents[1]
f=max((root/'Saved').glob('BelagaviLive_*.jsonl'),key=lambda f:f.stat().st_mtime)
records=list(map(json.loads,f.read_text().splitlines()))
rows=[r for r in records if 'obs' in r]
state=torch.load(root/'RL/checkpoints/belagavi_feedback/latest.pt',map_location='cpu',weights_only=True)
m=Policy()
m.load_state_dict(state['policy'])
x=torch.tensor([r['obs'] for r in rows])
a=m(x)[0].argmax(1).tolist()
print(f.name,len(rows),collections.Counter(r['action'] for r in rows),'peak',max(r['kmh'] for r in rows))
print('mismatches',sum(state['actions'][i].replace('_',' ').title()!=r['action'].split(' +')[0] for i,r in zip(a,rows)))
print('queue stopped',sum(r['kmh']<.1 and 'Behind' in r['reason'] for r in rows))
for r in rows:
 if abs(r['progress']-254.32)<2:print('hole',r['progress'],r['shift'],r['obs'][11]*3,r['kmh'])
print(str(records[-1])[:440])
