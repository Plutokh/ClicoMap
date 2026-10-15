"""Frozen aggregated registry context; no business names or addresses in the UI."""
import hashlib
import json


def read_context(path):
    if not path.exists():
        return None
    manifest = json.loads(path.with_name('manifest.json').read_text(encoding='utf-8'))
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != manifest['sha256']:
        raise ValueError('정책 대상 자료의 검증 해시가 다릅니다.')
    data = json.loads(blob)
    if data.get('schema_version') != 1 or not isinstance(data.get('regions'), list):
        raise ValueError('정책 대상 자료의 형식이 다릅니다.')
    if not isinstance(data.get('absence_evidence', []), list):
        raise ValueError('정책 대상 부재 근거의 형식이 다릅니다.')
    codes = [r['region'] for r in data['regions']]
    if len(set(codes)) != len(codes):
        raise ValueError('정책 대상 자료의 지역이 중복됩니다.')
    for row in data['regions']:
        if any(type(row.get(k)) is not int or row[k] < 0 for k in
               ('factory_records', 'inside_complex_factory_records', 'complex_records_exact')):
            raise ValueError('정책 대상 자료의 집계 수량이 잘못되었습니다.')
    return data
