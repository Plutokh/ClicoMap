"""Acquire reviewed public originals using certificate validation, preserving existing data."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
MANIFEST=ROOT/'data/cooking/2026-10-24/source_manifest.json'


def _download(url,directory):
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ClicoMap research/1.0'}),timeout=40) as response:
            return response.read(),response.url,'urllib default certificate validation'
    except urllib.error.URLError as exc:
        if os.name!='nt' or not isinstance(exc.reason,ssl.SSLCertVerificationError):raise
        # Windows system trust can validate chains missing from the Python runtime's trust store.
        # No certificate validation flags, trust-store edits or alternate source are used.
        with tempfile.TemporaryDirectory(prefix='cooking-download-',dir=directory) as td:
            path=Path(td)/'original.pdf'
            env=dict(os.environ,CLICOMAP_RESEARCH_URL=url,CLICOMAP_RESEARCH_OUT=str(path))
            subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                'Invoke-WebRequest -Uri $env:CLICOMAP_RESEARCH_URL -OutFile $env:CLICOMAP_RESEARCH_OUT -TimeoutSec 40 -ErrorAction Stop'],
                env=env,check=True,capture_output=True,timeout=50)
            return path.read_bytes(),url,'PowerShell Invoke-WebRequest, default OS certificate validation'


def main():
    for source in json.loads(MANIFEST.read_text('utf-8'))['sources']:
        path=ROOT/source['path']
        if path.exists():
            if sha256(path.read_bytes()).hexdigest()!=source['sha256']:raise ValueError('Existing original differs; preserve: '+source['id'])
            print('재사용: '+source['id']);continue
        path.parent.mkdir(parents=True,exist_ok=True)
        body,url,client=_download(source['url'],path.parent)
        if sha256(body).hexdigest()!=source['sha256']:raise ValueError('Live content differs; new review required: '+source['id'])
        path.write_bytes(body)
        receipt_path=Path(str(path)+'.source.json')
        if not receipt_path.exists():
            receipt_path.write_text(json.dumps(dict(source,final_url=url,retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
                retrieval_client=client),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('보존: '+source['id'])


if __name__=='__main__':main()
