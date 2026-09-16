"""Record public Shiny map responses, using Shiny's documented client protocol.

No browser debugging, authentication, private endpoints, or external correspondence.
Only the default public scenario is requested; save responses for offline audit.
"""
from pathlib import Path
from datetime import datetime, timezone
import json, time, hashlib
from websockets.sync.client import connect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'clicomap/data/raw/lassocmaq_public_map_v1'

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    path=OUT/'baseline_messages.jsonl'
    if path.exists():raise FileExistsError(path)
    data={'pollutants':['pm25'],'btn_run:shiny.action':0,
          '.clientdata_url_protocol':'http:', '.clientdata_url_hostname':'220.70.0.234',
          '.clientdata_url_port':'8080','.clientdata_url_pathname':'/',
          '.clientdata_pixelratio':1}
    # These output names are present in the public HTML downloaded previously.
    for name in ['pm_plot','o3_plot']:
        data[f'.clientdata_output_{name}_width']=900
        data[f'.clientdata_output_{name}_height']=700
        data[f'.clientdata_output_{name}_hidden']=False
    requests=[]
    with connect('ws://220.70.0.234:8080/websocket/',origin='http://220.70.0.234:8080',
                 open_timeout=20,max_size=100*1024*1024,close_timeout=5) as ws, path.open('w',encoding='utf-8') as f:
        def send(method,data):
            msg=dict(method=method,data=data);requests.append(msg);ws.send(json.dumps(msg))
        send('init',data)
        started=False; complete=False; deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            try:raw=ws.recv(timeout=45)
            except TimeoutError:
                if complete:break
                print('Waiting for public model response',flush=True);continue
            if isinstance(raw,bytes):raise ValueError('Unexpected binary response')
            obj=json.loads(raw);f.write(json.dumps(obj,ensure_ascii=False)+'\n');f.flush()
            print(json.dumps({'bytes':len(raw),'keys':list(obj),
                'values':list(obj.get('values',{})),'busy':obj.get('busy')},ensure_ascii=False),flush=True)
            if obj.get('busy')=='idle':
                if not started:
                    send('update',{'btn_run:shiny.action':1});started=True
                else:complete=True
            calls=obj.get('custom',{}).get('leaflet-calls',{}).get('calls',[])
            if any(c.get('method')=='addPolygons' for c in calls):
                complete=True
                break
    (OUT/'baseline_requests.json').write_text(json.dumps(requests,indent=2),encoding='utf-8')
    (OUT/'baseline_receipt.json').write_text(json.dumps(dict(
        endpoint='ws://220.70.0.234:8080/websocket/',
        protocol_reference='https://github.com/rstudio/shiny/blob/main/srcts/src/shiny/shinyapp.ts',
        retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
        completed=complete,bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest()),indent=2),encoding='utf-8')

if __name__=='__main__':main()
