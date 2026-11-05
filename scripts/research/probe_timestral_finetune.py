"""Local differentiability probe, not PM skill training or model promotion.

Only a fresh in-memory quantile head is updated on eight synthetic examples.
The official checkpoint and deployed model remain unchanged.
"""
from hashlib import sha256
from importlib.metadata import distribution
import json
from pathlib import Path
import time

import numpy as np
import torch
from timestral import TimestralForecaster
from timestral.forecaster import ffill_with_mask

ROOT=Path(__file__).resolve().parents[2]
MODEL=ROOT/'tmp/planning/timestral57/model'
OUTPUT=ROOT/'tmp/planning/timestral_finetune67'
SOURCE_REV='a534bdbd244d64f3d9d743f46c7bf6fc330ed4ff'
WEIGHTS_SHA='dfc83c6220937ce5fc6687b35a4df94cd25e28a2cfe6fb92a23dad6301b2015d'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()


def run():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    if (OUTPUT/'probe.json').exists():raise FileExistsError('Preserve the completed feasibility probe')
    metadata=json.loads(distribution('timestral').read_text('direct_url.json'))
    if metadata['vcs_info']['commit_id']!=SOURCE_REV or digest(MODEL/'model.safetensors')!=WEIGHTS_SHA:
        raise ValueError('Expected pinned original model')
    torch.set_num_threads(6);torch.set_num_interop_threads(1);torch.manual_seed(67)
    engine=TimestralForecaster.from_pretrained(str(MODEL),device='cpu',local_files_only=True)
    model=engine.model
    for name,parameter in model.named_parameters():parameter.requires_grad_(name.startswith('head.'))
    # No real evaluation labels, including2025/2026, are read by this probe.
    rng=np.random.default_rng(67);clock=np.arange(96)
    context=np.array([20+7*np.sin(clock/5+i)+rng.normal(0,1,96) for i in range(8)],dtype=np.float32)
    context[1,41]=np.nan
    inputs=torch.tensor(context);mask=torch.isfinite(inputs);inputs=ffill_with_mask(inputs,mask)
    groups=torch.arange(len(inputs));levels=torch.tensor(model.config.quantile_knots)
    scale=torch.nan_to_num(torch.tensor(context)).std(dim=1).clamp_min(1)
    targets=inputs[:,-1]+torch.tensor([20,20,20,20,0,0,0,0],dtype=torch.float32)
    weights=torch.tensor([3,3,3,3,1,1,1,1],dtype=torch.float32)
    def forward():
        positive=model.predict_block(inputs,mask,groups,horizon_patches=1)[:,0,:]
        negative=model.predict_block(-inputs,mask,groups,horizon_patches=1)[:,0,:]
        return (.5*(positive-negative.flip(-1))).clamp_min(0)
    def loss(prediction):
        error=(targets[:,None]-prediction)/scale[:,None]
        pinball=torch.maximum(levels*error,(levels-1)*error).mean(dim=1)
        return (pinball*weights).sum()/weights.sum()
    with torch.no_grad():
        official=engine.forecast(context,prediction_length=1).quantiles[:,0,0,:]
        before=forward()
    if not torch.allclose(before,official,rtol=1e-5,atol=1e-5):raise ValueError('Training path differs from one-day official inference')
    original={name:parameter.detach().clone() for name,parameter in model.named_parameters()}
    optimizer=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=1e-5,weight_decay=0.)
    steps=[]
    for step in range(3):
        tick=time.perf_counter();optimizer.zero_grad();prediction=forward();objective=loss(prediction);objective.backward()
        grads=[p.grad for p in model.parameters() if p.requires_grad]
        if any(g is None or not torch.isfinite(g).all() for g in grads):raise ValueError('Missing or nonfinite head gradients')
        norm=float(torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad],1.))
        optimizer.step()
        steps.append(dict(step=step,weighted_synthetic_pinball=float(objective.detach()),head_gradient_norm=norm,seconds=time.perf_counter()-tick))
    with torch.no_grad():after=forward();final_loss=float(loss(after))
    changed=[name for name,p in model.named_parameters() if not torch.equal(p,original[name])]
    if not changed or any(not name.startswith('head.') for name in changed):raise ValueError('Unexpected parameter updates')
    if not torch.isfinite(after).all() or (torch.diff(after,dim=-1)<0).any():raise ValueError('Invalid updated quantiles')
    if digest(MODEL/'model.safetensors')!=WEIGHTS_SHA:raise ValueError('Original checkpoint changed')
    receipt=dict(probe_only=True,synthetic_examples=8,real_training_or_evaluation_labels_read=False,steps=steps,
        total_parameters=sum(p.numel() for p in model.parameters()),trainable_parameters=sum(p.numel() for p in model.parameters() if p.requires_grad),
        changed_parameter_names=changed,backbone_unchanged=True,original_checkpoint_unchanged=True,
        official_one_day_path_maximum_difference=float((before-official).abs().max()),final_synthetic_loss=final_loss,
        source_revision=SOURCE_REV,weights_sha256=WEIGHTS_SHA,config_sha256=digest(MODEL/'config.json'),
        device='cpu',torch=str(torch.__version__),cuda_available=torch.cuda.is_available(),
        high_day_skill_improvement_tested=False,coverage_improvement_tested=False,checkpoint_saved=False,
        producer_sha256=digest(Path(__file__)))
    (OUTPUT/'probe.json').write_text(json.dumps(receipt,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps(receipt,indent=2),flush=True)


if __name__=='__main__':run()
