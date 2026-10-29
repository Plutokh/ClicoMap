"""Decision-useful data gaps; no fabricated scores or missing-to-zero defaults."""
from clicomap.scenarios.emission_inventory import SPECIES


def cost_components(doc):
    u=doc['unit_response'];support=u['resolved']['support'];boiler=doc['source_snapshot']['catalog']['boiler']['support']
    return [dict(실행정책=u['actions'][0]['name'],항목=label,대당_원=support[key],구분=basis,출처=support['source_id']) for label,key,basis in [
        ('표의 장치 금액','equipment_krw','공개 지원표 금액 · 해당 현장 실제 견적 아님'),
        ('공공 장치 지원','grant_krw','계획 예산에 반영 · 국비/지방비 미분리'),
        ('표의 자부담','private_krw','민간 부담 · 공공지원 예산 합계에 미포함'),
        ('묶음 유지관리 예약','maintenance_reserve_krw','공공지원 예산에 한 번 반영 · 전체 운영비 아님')]]+[
        dict(실행정책=u['actions'][1]['name'],항목='보일러 공공 지원',대당_원=boiler['grant_krw'],구분=boiler['basis'],출처=boiler['source_id']),
        dict(실행정책='두 실행 경로',항목='미확보 비용',대당_원='견적·정산 자료 필요',구분='가구 자부담·전체 운영비·행정·추가 검사비 등은 표시된 공공지원 예산 밖',출처='현재 현장 자료 미확보')]


def diagnostics(doc):
    r=doc['request'];u=doc['unit_response'];resolved=u['resolved']
    gaps=[dict(우선순위='집행 전 필수',확인항목='지원 적합 차량·가구와 시공 상한',
        현재근거='예산 잠재물량 가정' if r['bus_capacity'] is None or r['boiler_capacity'] is None else '사용자 물량 · 검증 전',
        필요한자료='차량별 배출등급·엔진배기량·출력·기장착/폐차 여부, 가구 지원자격·연료·보일러·신청 및 시공 일정',
        결과영향='가능 대수와 단일/복합 우선안이 바뀜'),
      dict(우선순위='집행 전 필수',확인항목='최신 공고·견적·재원 분담',현재근거='차량2026 서울/수도권 참고표·보일러2025 강남 설계 지원단가',
        필요한자료='현재 지역 공고·제품 적합성, 국비/시도비/구비·자부담, 설치·검사·행정·실제 유지비 견적',
        결과영향='현재 공공지원예약액을 실제 구비·총사업비로 바꿀 때 물량·순위 재산정'),
      dict(우선순위='효과 보강',확인항목='차량 실제 활동과 장치 성능',현재근거=resolved['daily_basis']+' · 고정속도 경우·인증기준',
        필요한자료='대상 차량별 운행거리·속도분포·연식·구내/구외 운행, 선정 제품 도로 측정·고장/유지 이력',
        결과영향='비선형 속도함수·열화·16만km 적용에 따라 감축량과 지역 귀속이 변함'),
      dict(우선순위='효과 보강',확인항목='동일 열서비스와 보일러 전후 성능',현재근거='신제품 실험군 평균·연료량과 기존 효율 가정',
        필요한자료='같은 주택의 기상보정 연료사용·유효열량·기기 효율·난방부하·가동률·응축성 PM',
        결과영향='NOx·CO 감축과 여과성 PM 증가의 크기·방향 재검증'),
      dict(우선순위='통합평가 연결',확인항목='미평가 물질·2차 생성·농도·노출·건강',현재근거='직접 배출 일부만 연결; 과거 농도는 독립 맥락 자료',
        필요한자료='SOx·VOC·NH3 slip·BC 등 질량계수, 공동 배출 반응/기상·농도 검증, 노출인구·기저발생률·건강가치',
        결과영향='직접 NOx 최댓값이 대기 PM2.5·건강편익 최댓값이라는 결론을 내릴 수 없음')]
    if 'inventory_fuel_facts' in doc.get('source_snapshot',{}):
        gaps[-1]['현재근거']='보일러SOx·VOC·NH3는 별도 동의한 공통 연료계수의 대용 시나리오 추가; 차량의 해당 물질·BC/TSP·2차 생성·농도는 별도'
    return gaps


def components(doc):
    names={a['id']:a['name'] for a in doc['unit_response']['actions']};rows=[]
    for p in doc['candidates']:
        if p['kind']=='baseline':continue
        for s in SPECIES:
            e=p['component_evidence'][s];vals=list(e['known_by_case_kg'].values())
            known=bool(e['known_actions']);complete=not e['unknown_actions']
            rows.append(dict(대안=p['name'],물질=s,완결성='전체 조건부 산정' if complete else '일부만 산정' if known else '질량 효과 근거 필요',
                알려진구성_최소_kg=min(vals) if known else None,알려진구성_최대_kg=max(vals) if known else None,
                산정한정책=' / '.join(names[k] for k in e['known_actions']) or '없음',
                추가필요정책=' / '.join(names[k] for k in e['unknown_actions']) or '없음'))
    return rows
