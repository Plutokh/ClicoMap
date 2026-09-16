"""Acquire a bounded set of public scenarios through the published app protocol.

Only public controls/downloads are used; no correspondence or private data.
Input CSV is checked before requesting each output. Existing files are preserved.
"""
from pathlib import Path
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
import argparse,io,json,time,hashlib
from urllib.parse import urljoin
import requests
import numpy as np
import pandas as pd
from websockets.sync.client import connect

ROOT=Path(__file__).resolve().parents[1]
RAW=ROOT/'clicomap/data/raw/lassocmaq_pilot_v1'
MAP=ROOT/'clicomap/data/raw/lassocmaq_public_map_v1'
BASE='http://220.70.0.234:8080/'

class Inputs(HTMLParser):
    def __init__(self):super().__init__();self.items=[]
    def handle_starttag(self,t,a):
        if t=='input':self.items.append(dict(a))

def collect(reduction):
    tag=f'chungnam_industry_r{round(reduction*100):02d}'
    target=RAW/f'{tag}.rds'
    if target.exists():return dict(name=tag,status='existing_preserved')
    trace_path=MAP/f'{tag}_messages.jsonl'
    attempt=1
    while trace_path.exists():
        attempt+=1;trace_path=MAP/f'{tag}_messages_attempt{attempt}.jsonl'
    data={'pollutants':['pm25'],'btn_run:shiny.action':0,'.clientdata_pixelratio':1}
    for name in ['policy_dt','pm_plot','o3_plot','pm_mean','pm_summary','dl_scenario','dl_results']:
        data[f'.clientdata_output_{name}_hidden']=False
        data[f'.clientdata_output_{name}_width']=900
        data[f'.clientdata_output_{name}_height']=700
    sent=[]
    with connect('ws://220.70.0.234:8080/websocket/',origin=BASE.rstrip('/'),
                 open_timeout=20,max_size=100*1024*1024,ping_interval=None,max_queue=None,
                 close_timeout=5) as ws,trace_path.open('w',encoding='utf-8') as trace:
        def send(d,method='update'):
            msg=dict(method=method,data=d);sent.append(msg);ws.send(json.dumps(msg))
        def receive_until(predicate, timeout=120):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                obj=json.loads(ws.recv(timeout=max(1,end-time.monotonic())))
                trace.write(json.dumps(obj,ensure_ascii=False)+'\n');trace.flush()
                errors={k:v for k,v in obj.get('errors',{}).items()
                        if 'shiny.silent.error' not in v.get('type',[])}
                if errors:raise ValueError(errors)
                for k,v in obj.get('values',{}).items():values[k]=v
                if predicate(obj):return obj
            raise TimeoutError('Public server response deadline')
        values={}
        send(data,'init')
        receive_until(lambda o:all(k in values for k in ['policy_dt','dl_scenario','dl_results']))
        dt=values['policy_dt']['x']
        assert "setInputValue('cell_edit'" in dt['callback']
        ajax=urljoin(BASE,dt['options']['ajax']['url'])
        params={'draw':1,'start':0,'length':17,'search[value]':'','search[regex]':'false','escape':'false'}
        for i in range(8):
            for k,v in {'data':str(i),'name':'','searchable':'true','orderable':'false','search[value]':'','search[regex]':'false'}.items():
                params[f'columns[{i}][{k}]']=v
        q=requests.post(ajax,data=params,timeout=30);q.raise_for_status();table=q.json()
        (MAP/f'{tag}_initial_table.json').write_text(json.dumps(table,indent=2),encoding='utf-8')
        row=next(row for row in table['data'] if 'Chungnam' in row[0])
        parser=Inputs();parser.feed(row[2])
        cell=next(i for i in parser.items if 'cell-input' in i.get('class',''))
        edit=dict(row=int(cell['data-row']),col=int(cell['data-col']),val=1-reduction,nonce=time.time())
        send({'cell_edit':edit})
        receive_until(lambda o:'datatable-calls' in o.get('custom',{}))
        # The small public input download is the authoritative acknowledgement.
        input_url=urljoin(BASE,values['dl_scenario'])
        q=requests.get(input_url,timeout=30);q.raise_for_status()
        csv=q.content
        frame=pd.read_csv(io.BytesIO(csv)).set_index('Region')
        expected=pd.DataFrame(1.0,index=frame.index,columns=frame.columns)
        expected.loc['Chungnam','Industry']=1-reduction
        assert frame.shape==(17,7) and frame.index.is_unique
        assert np.allclose(frame.to_numpy(),expected.to_numpy(),rtol=0,atol=1e-12)
        (RAW/f'{tag}.csv').write_bytes(csv)
        send({'btn_run:shiny.action':1})
        def got_map(obj):
            m=obj.get('custom',{}).get('leaflet-calls',{})
            return m.get('id')=='pm_plot' and any(c['method']=='addPolygons' for c in m.get('calls',[]))
        receive_until(got_map,180)
        print(f'{tag}: input verified, map received; downloading full precision output',flush=True)
        url=urljoin(BASE,values['dl_results'])
        r=requests.get(url,stream=True,timeout=(15,240));r.raise_for_status()
        if 'text/html' in r.headers.get('Content-Type',''):raise ValueError('HTML instead of RDS')
        digest=hashlib.sha256();size=0
        with target.with_suffix('.rds.part').open('wb') as f:
            for block in r.iter_content(1024*1024):
                f.write(block);digest.update(block);size+=len(block)
        target.with_suffix('.rds.part').replace(target)
        receipt=dict(name=tag,source_region='Chungnam',sector='Industry',reduction=reduction,
            kind='rds',url=url,retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
            bytes=size,sha256=digest.hexdigest(),content_type=r.headers.get('Content-Type'),
            source_type='public_reduced_form_model_output',original_ctm_output=False,
            input_sha256=hashlib.sha256(csv).hexdigest(),input_cells_verified=119,
            control_event=edit,map_messages_file=str(trace_path.relative_to(ROOT)),
            external_correspondence_sent=False)
        target.with_suffix('.rds.source.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        (MAP/f'{tag}_requests.json').write_text(json.dumps(sent,indent=2),encoding='utf-8')
        print(f'{tag}: saved {size:,} bytes',flush=True)
        return receipt

def main():
    p=argparse.ArgumentParser();p.add_argument('--reductions',nargs='+',type=float,required=True)
    p.add_argument('--workers',type=int,default=1);a=p.parse_args()
    if any(r not in [.05,.15,.2,.25,.3] for r in a.reductions) or not 1<=a.workers<=2:
        raise ValueError('Only the prespecified remaining five scenarios, at most two concurrent')
    RAW.mkdir(parents=True,exist_ok=True);MAP.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for receipt in pool.map(collect,a.reductions):print(json.dumps(receipt),flush=True)

if __name__=='__main__':main()
