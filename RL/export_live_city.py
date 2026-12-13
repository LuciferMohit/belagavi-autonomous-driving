"""Export the latest city actor and check inference parity before use in PIE."""
from pathlib import Path
import sys,json,hashlib,torch
from train_city_feedback import Policy,FEATURES,ACTIONS
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'Plugins/KhadeBazarDrive/Content/Python'))
from belagavi_live import infer
f=root/'RL/checkpoints/belagavi_feedback/latest.pt'
state=torch.load(f,map_location='cpu',weights_only=True)
assert state['features']==FEATURES and state['actions']==ACTIONS
model=Policy()
model.load_state_dict(state['policy'])
weights={k:v.tolist() for k,v in state['policy'].items() if not k.startswith('value')}
torch.manual_seed(42)
x=torch.rand(512,18)*2-1
with torch.no_grad():
 a=model(x)[0].argmax(1)
 side=(model.lateral(x).probs>=.5).long()*2-1
assert [infer(weights,row) for row in x.tolist()]==list(zip(a.tolist(),side.tolist()))
spec=dict(update=state['update'],sha256=hashlib.sha256(f.read_bytes()).hexdigest(),weights=weights,actions=ACTIONS)
(root/'Saved/live_actor.json').write_text(json.dumps(spec,allow_nan=False))
print('Verified 512 decisions, checkpoint',state['update'],spec['sha256'])
