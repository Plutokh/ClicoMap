"""Verify the immutable release receipts without API calls or new optimization."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/cohort_scope/2026-11-05'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def review():
    from clicomap.planning.documents import fingerprint
    from clicomap.planning.pathway_service import assess
    from scripts.research.audit_question_flows import independent_costs
    from scripts.research.audit_cohort_scope import independent_response
    release=read(DIRECTORY/'release.json')
    if release['protocol_sha256']!=digest(DIRECTORY/'protocol.json'):raise ValueError('Registered questions changed')
    if (release['flows'],release['passed_flows'],release['turns'],release['passed_turns'],release['numeric_results'])!=(8,8,39,39,24):
        raise ValueError('Release audit incomplete')
    for relative,expected in release['code_sha256'].items():
        if digest(ROOT/relative)!=expected:
            normalized=read(DIRECTORY/'source-normalization.json')['files'].get(relative)
            if not normalized:raise ValueError('Release implementation changed: '+relative)
            original=DIRECTORY/normalized['original_snapshot']
            if (normalized['conversion']!='CRLF_to_LF_only' or digest(original)!=expected or normalized['release_sha256']!=expected
                or digest(ROOT/relative)!=normalized['current_sha256'] or original.read_bytes().replace(b'\r\n',b'\n')!=(ROOT/relative).read_bytes()):
                raise ValueError('Release source normalization is not byte-exact: '+relative)
    maximum=0.
    for case in release['cases']:
        if not case['passed']:raise ValueError('A conversation still needs repair')
        for turn in case['turns']:
            if turn['errors']:raise ValueError('Failed conversation turn')
            if 'document' not in turn:continue
            document=turn['document'];plain=dict(document);seal=plain.pop('seal')
            if fingerprint(plain)!=seal:raise ValueError('A document seal differs')
            independent_costs(dict(kind='pathway',document=document))
            maximum=max(maximum,independent_response(document))
    old=read(DIRECTORY/'legacy-before.json')
    for document in old['documents']:
        if assess(document['request'])!=document:raise ValueError('A pre-edit financial/physical ledger changed')
    return dict(flows=8,utterances=39,numeric_results=24,legacy_versions=4,maximum_independent_effect_error=maximum,
                actual_llm_api_calls=0,field_policy_causality_validated=False)


def seal():
    checked=review();target=DIRECTORY/'artifacts.json'
    if target.exists():raise FileExistsError('Preserve prior seal')
    paths=[p for p in DIRECTORY.rglob('*') if p.is_file()]
    code=[Path(__file__),ROOT/'scripts/research/audit_cohort_scope.py',ROOT/'docs/COHORT_RESPONSE_SCOPE_2026-11-05.md',
          *ROOT.glob('tests/test_cohort*.py')]
    value=dict(version='cohort_scope_release_artifacts_v1',verification=checked,
               files={p.relative_to(DIRECTORY).as_posix():digest(p) for p in paths},
               supporting_code={p.relative_to(ROOT).as_posix():digest(p) for p in code})
    with target.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print('Cohort response release sealed',checked)


def check():
    manifest=read(DIRECTORY/'artifacts.json')
    for base,entries in ((DIRECTORY,manifest['files']),(ROOT,manifest['supporting_code'])):
        for relative,expected in entries.items():
            if digest(base/relative)!=expected:raise ValueError('Frozen release artifact changed: '+relative)
    checked=review()
    if checked!=manifest['verification']:raise ValueError('Independent release scores changed')
    print('Cohort response release PASS',checked)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['seal','check']);a=parser.parse_args();globals()[a.stage]()
