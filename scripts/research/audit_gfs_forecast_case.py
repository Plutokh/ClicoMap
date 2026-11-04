"""Seal a completed raw-forecast audit; keep raw sources and prior plan unchanged."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.research_validation.gfs_case_evidence import audit

DIRECTORY=ROOT/'data/gfs_forecast_case/2026-11-04'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()


def main():
    if (DIRECTORY/'collection.json').exists():raise FileExistsError('Preserve reviewed case; use the reader to verify it')
    install=ROOT/'tmp/planning/gfs72/decoder-install.json';report=json.loads(install.read_text(encoding='utf-8'))
    dependencies=dict(pip=report['pip_version'],install_report_sha256=digest(install),packages=[dict(name=p['metadata']['name'],version=p['metadata']['version'],url=p['download_info']['url'],hashes=p['download_info']['archive_info']['hashes']) for p in report['install']])
    (DIRECTORY/'definitions/decoder-wheels.json').write_bytes((json.dumps(dependencies,ensure_ascii=False,indent=2)+'\n').encode())
    result=audit(DIRECTORY)
    receipt=dict(version='gfs_archived_forecast_case_v1',audit=result,files={p.relative_to(DIRECTORY).as_posix():digest(p) for p in DIRECTORY.rglob('*') if p.is_file()},
        producer_sha256=digest(Path(__file__)),auditor_sha256=digest(ROOT/'clicomap/research_validation/gfs_case_evidence.py'),binary_header_parser_sha256=digest(ROOT/'clicomap/research_validation/gfs_binary_headers.py'))
    (DIRECTORY/'collection.json').write_bytes((json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()
