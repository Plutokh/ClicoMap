"""Literal goal and deadline edits, preserving other declared constraints."""
import re

from .conversation_parse import SPECIES_PATTERNS


class TargetQuestion(ValueError):
    choices=['기한까지 누적 감축 목표', '마감 월 한 달의 감축 목표']


def edit_objective(request,text):
    objective=bool(re.search(r'감축.*최대|최대.*감축|최소\s*(?:비용|지출|지원금)|(?:비용|지출|지원금).*최소|가장\s*적은\s*(?:공공지원금|지원금|비용|예산)',text))
    target=bool(re.search(r'목표|최소|누적|이상',text) and re.search(r'\d\s*(?:kg|톤|t\b)',text,re.I))
    if not (objective or target):return None
    if re.search(r'생애|사회적|건강|편익|B/C|순현재|형평|취약|농도|µg|μg',text,re.I):
        raise ValueError('이 실행계획은 평가창 안의 직접 배출과 재정 지출을 비교합니다. 요청한 생애비용·농도·건강·형평 기준은 별도 근거와 계산으로 구분해야 하므로 기존 목표를 바꾸지 않았습니다.')
    if '%' in text:
        raise ValueError('비율 목표에는 같은 범위의 기준 배출량이 필요합니다. 이번 계획의 최소 감축 목표는 kg·톤과 마감 월로 알려주세요.')
    if re.search(r'지원금|보조금|공공\s*예산',text) and request['cost_scope']!='public_support':
        raise ValueError('현재 단가는 전체 사업비 범위입니다. 지원금 비율·한도 근거를 확인한 공공지원금 계획과 구분해야 합니다.')
    if re.search(r'말고|아니라|제외|취소|하지\s*마',text):
        raise ValueError('최종 적용할 목표 조건을 알려주세요. 기존 목표는 유지했습니다.')
    species=[s for s,pattern in SPECIES_PATTERNS.items() if re.search(r'(?<![A-Za-z])(?:'+pattern+r')(?![A-Za-z0-9])',text,re.I)]
    if not species:raise ValueError('목표 물질을 알려주세요. NOx·SOx·PM2.5 등 연결한 9종을 구분합니다.')
    if re.search(r'\d[^;\n]*원',text):raise ValueError('목표 전환을 먼저 확인하고 예산 금액을 별도 문장으로 변경해 주세요.')
    maximum=bool(re.search(r'감축.*최대|최대.*감축',text))
    minimum=bool(re.search(r'최소\s*(?:비용|지출|지원금)|(?:비용|지출|지원금).*최소|가장\s*적은',text))
    if maximum and minimum:raise ValueError('예산 내 감축 최대화와 목표 달성 최소비용 중 이번 비교의 기준을 알려주세요.')
    if maximum and len(species)!=1:raise ValueError('최대화할 우선 물질 하나를 알려주세요. 다른 물질은 최소 감축 목표로 함께 제약할 수 있습니다.')
    if target:
        from .pathway_edits import month_indices
        cumulative=bool(re.search(r'누적|기한까지',text))
        monthly=bool(re.search(r'마감\s*월\s*한\s*달|월간|당월',text))
        if cumulative==monthly:raise TargetQuestion('목표량은 기한까지의 누적 감축인가요, 마감 월 한 달의 감축인가요?')
        if re.search(r'매월|매년',text):raise ValueError('반복 목표는 각 마감 월을 나눠 입력해 주세요. 연간 합계와 전체 누적을 구분합니다.')
        calendar=re.sub(r'(20\d{2})\s*년\s*말',r'\1년 12월',text)
        indices=[request['months']-1] if re.search(r'계획\s*종료|평가\s*종료|마지막\s*달',text) else month_indices(calendar,request)
        if len(indices)!=1:raise ValueError('목표의 마감 월 하나를 알려주세요.')
        if indices[0]<request['frozen_months']:raise ValueError('확정된 과거 목표를 변경하지 않습니다. 미래 마감 월을 지정해 주세요.')
        found=[]
        for s in species:
            pattern=r'(?:'+SPECIES_PATTERNS[s]+r')\s*(?:을|를|은|는)?\s*(?:누적|월간|당월)?\s*(?:최소\s*)?(?:감축\s*)?(?:목표\s*)?(-?\d+(?:\.\d+)?)\s*(kg|톤|t\b)'
            values=list(re.finditer(pattern,text,re.I))
            if len(values)!=1:raise ValueError(s+' 목표량 하나를 kg 또는 톤 단위로 알려주세요.')
            mass=float(values[0][1])*(1 if values[0][2].lower()=='kg' else 1000)
            if mass<0:raise ValueError('최소 순감축 목표는 0kg 이상입니다. 증가 허용량은 별도 배출원 조건에서 확인해 주세요.')
            found.append(dict(month=indices[0],species=s,minimum_kg=mass,kind='cumulative' if cumulative else 'monthly'))
        if len(re.findall(r'-?\d+(?:\.\d+)?\s*(?:kg|톤|t\b)',text,re.I))!=len(found):
            raise ValueError('목표 질량이 여러 개입니다. 각 물질의 최종 목표량 하나를 알려주세요.')
        for update in found:
            request['targets']=[t for t in request['targets'] if (t['species'],t['month'],t['kind'])!=(update['species'],update['month'],update['kind'])]
            request['targets'].append(update)
    if minimum:
        if not request['targets']:raise ValueError('최소비용 비교에는 목표 물질·감축량·마감 월이 필요합니다.')
        request['mode']='min_cost'
        if '명목' in text:request['discount_rate']=0.
    elif maximum:request['mode']='max_reduction'
    if len(species)==1:request['goal']=species[0]
    return request
