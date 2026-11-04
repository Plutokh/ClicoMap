"""Re-score complete registered outer periods without retraining or promotion."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.forecast_review import load,METHODS
from clicomap.reporting.forecast_review import score


def main():
    directory=ROOT/'data/question_audit/2026-11-05';path=directory/'accuracy.json'
    if path.exists():raise FileExistsError('Preserve prior accuracy replays')
    frame,lineage=load();rows=[];separate=[]
    for (period,model),part in frame.groupby(['period','model'],sort=True):
        for subset,mask in [('all',pd.Series(True,index=part.index)),('P80',part.observed.gt(part.training_p80)),
                            ('35',part.observed.gt(35)),('onset35',part.observed.gt(35)&part.previous.le(35))]:
            rows.append(dict(period=period,model=model,label=METHODS[model],subset=subset,**score(part,mask)))
        # Compare district-level error too; an overall mean can hide local failures.
        for region,local in part.groupby('region'):
            separate.append(dict(period=period,model=model,region=region,**score(local,pd.Series(True,index=local.index))))
    daily=[]
    for (date,model),part in frame.loc[frame.observed.gt(35)].groupby(['date','model']):
        daily.append(dict(date=date.date().isoformat(),model=model,**score(part,pd.Series(True,index=part.index))))
    protocol=directory/'protocol.json'
    data=dict(version='question_forecast_accuracy_v1',protocol_sha256=sha256(protocol.read_bytes()).hexdigest(),lineage=lineage,
        predictions_reused=True,parameter_updates=False,model_selection=False,default_model_changed=False,
        geographic_scope='Same25 Seoul districts',models=METHODS,scores=rows,
        interpretation='Retrospective forecast errors on dates outside local fitting/selection/calibration. Prior inspected periods and unknown pretraining/publication timing prevent a blind/live claim. No policy causal effect or health validation.',
        limitations=['2026May-Oct fixed centers are persistence proxies, not archived selected-weather centers',
            'Seoul25 simultaneous high cases are not independent events; show distinct dates and event ledger',
            'Excluded invalid/missing observation pairs remain excluded identically for all methods'])
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    pd.DataFrame(rows).to_csv(directory/'accuracy.csv',index=False,lineterminator='\n')
    pd.DataFrame(separate).to_csv(directory/'regional_accuracy.csv',index=False,lineterminator='\n')
    pd.DataFrame(daily).to_csv(directory/'over35_dates.csv',index=False,lineterminator='\n')
    print(json.dumps(dict(rows=len(rows),regional_rows=len(separate),dates=int(frame.date.nunique()),paired_cases=len(frame)//len(METHODS)),ensure_ascii=False))
    for x in rows:
        if x['subset']=='all':print(x['period'],x['model'],round(x['mae'],3),round(x['coverage'],3),round(x['interval_score'],3))


if __name__=='__main__':main()
