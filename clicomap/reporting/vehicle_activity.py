"""Readable 2025 activity provenance; never call a sample mean a road fleet observation."""
from html import escape


def fragment(result):
    parts=[]
    for c in result['cohorts']:
        p=c.get('activity_reference_provenance')
        if not p:continue
        i=p['inputs'];r=p['material']['rows'][0]
        parts.append('<h2>2025년 주행거리 측정치 요약의 조건부 전용</h2><p>'+escape(c['activity_basis'])+'</p><p>'+
            escape(f"기준 VKT={i['count']}대 × {r['value']}km/대/일 × {i['evaluation_days']}일 = {c['reference_total_vkt_km']}차량·km. 평가 시작 {i['evaluation_start']}.")+
            '</p><p>이는 별도 대수·기간을 적용한 조건부 계산입니다. 원문 연간 총량이나 같은 차량군의 현장 관측이 아닙니다. 계 행은 상세 행과 중복되며 평균을 합산하지 않습니다.</p><p>'+
            escape(f"원문 {r['source_file']} · SEQ {r['source_row']} · SHA256 {r['source_sha256']}")+'</p>')
    return ''.join(parts)
