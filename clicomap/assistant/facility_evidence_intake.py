"""Read literal facility identity, monthly masses, and design inputs."""

from calendar import monthrange
from copy import deepcopy
import re

from .extraction_grounding import ALIASES, NUM, number_value
from .forecast_review_intake import period


ATTACH = r'\s*(?:(?:은|는|이|가|을|를|:|=)\s*)?'
PERIOD = re.compile(r'(?:(?:비교|평가|대상)\s*)?기간'+ATTACH+r'([^.;\n]+)')
MONTH_ONLY = re.compile(r'(?:(?:20\d{2})\s*년\s*)?\d{1,2}\s*월\s*(?:만|로|로\s*(?:바꿔|좁혀)(?:\s*주세요)?)?[.?!]?$')
MONTH = re.compile(r'(?<!\d)(?:(?P<year>20\d{2})\s*(?:년\s*|[-./]))?(?P<month>\d{1,2})(?:\s*월|(?<!\s)(?=[\s:]))'+
                   r'\s*(?P<role>실측|현장\s*관측|추정\s*적용|추정용)')
IDENTITY = re.compile(r'(?P<side>설계|실측|두\s*자료의\s*공통)\s*(?P<item>시설(?:명)?|배출구(?:번호)?)'+
                      ATTACH+r'(?P<value>[^,.;\n·]{1,70}?)(?=\s*(?:[,.;\n·]|$))')
BASIS = re.compile(r'(?:공정\s*[·와과/및]\s*측정\s*기준|공정과\s*측정\s*기준)'+ATTACH+
                   r'(?P<status>같습니다|같아요|동일합니다|동일해요|다릅니다|달라요|서로\s*다릅니다)')
FACTOR = re.compile(r'설계\s*(?:감축|저감)\s*(?:계수|원단위)'+ATTACH+
                    rf'(?P<low>{NUM})\s*(?:(?:~|～|–|부터)\s*(?P<high>{NUM})\s*)?kg\s*/\s*(?:톤|t)(?![A-Za-z])',re.I)
LOAD = re.compile(r'설계\s*(?:적용\s*)?처리량(?:\s*범위)?'+ATTACH+
                  rf'(?P<low>{NUM})\s*(?:(?:~|～|–|부터)\s*(?P<high>{NUM})\s*)?(?:톤|t)\s*/\s*월')
ESTIMATE = re.compile(r'설계\s*(?:기준|값|계수|참고값).{0,27}(?:적용하면|적용해|추정해|채워)|'
                      r'(?:미관측|실측이?\s*없는|나머지)\s*(?:달|월).{0,32}설계.{0,12}(?:적용|추정|채워)')
OBSERVED_ONLY = re.compile(r'실측\s*(?:자료|값)?\s*만\s*(?:사용|보여|계산)|설계\s*(?:추정|대용)(?:은|을)?\s*(?:제외|빼)')
MONTH_FIELDS = {
    'before_kg': (r'(?:교체|시행)?\s*전\s*(?:배출량)?','kg|㎏','전 배출량'),
    'after_kg': (r'(?:교체|시행)?\s*후\s*(?:배출량)?','kg|㎏','후 배출량'),
    'before_tonnes': (r'(?:교체|시행)?\s*전\s*처리량','톤|t','전 처리량'),
    'after_tonnes': (r'(?:교체|시행)?\s*후\s*처리량','톤|t','후 처리량'),
}


def _month(match, window):
    year = match['year']
    if year is None and window and window[0][:4]==window[1][:4]:
        year = window[0][:4]
    if year is None or not 1<=int(match['month'])<=12:
        raise ValueError('실측·추정에 해당하는 연도와 월을 함께 알려주세요.')
    return f'{int(year):04d}-{int(match["month"]):02d}'


def parse(text, state):
    base = deepcopy(state)
    values = {}

    def store(key,value,label,quote):
        if key in values and values[key]['value']!=value:
            raise ValueError(label+'에 다른 값이 두 개 있습니다. 적용할 값 하나를 알려주세요.')
        values[key] = dict(key=key,value=value,label=label,quote=quote.strip())

    match = PERIOD.search(text)
    if match or MONTH_ONLY.fullmatch(text):
        dates,issue = period(match[1].strip(' ,') if match else text,base['window'])
        if issue or not dates:
            raise ValueError(issue or '비교 시작월과 종료월을 연도와 함께 알려주세요.')
        last = int(dates[1][-2:])
        finish = monthrange(int(dates[1][:4]),int(dates[1][5:7]))[1]
        if not dates[0].endswith('-01') or last!=finish:
            raise ValueError('입력 자료가 월별 합계이면 월의 처음부터 마지막 날까지 비교합니다. 비교할 월을 알려주세요.')
        window = [day[:7] for day in dates]
        store('window',window,'비교할 월 범위',match[0] if match else text)
        base['window'] = window

    pollutants = [(name,found[0]) for name,pattern in ALIASES.items()
                  if (found:=re.search(pattern,text,re.I))]
    if not pollutants and (found:=re.search(r'총\s*먼지|TSP',text,re.I)):
        pollutants = [('총먼지',found[0])]
    if len(pollutants)>1:
        raise ValueError('설계 감축계수와 실측 전후 값이 함께 있는 배출물질 하나를 알려주세요.')
    if pollutants:
        name,quote = pollutants[0]
        store('pollutant',name,'대상 배출물질',quote)
        if base['pollutant'] not in (None,name):
            base.update(factor=None,measured={})
        base['pollutant'] = name

    for match in IDENTITY.finditer(text):
        role = match['side'].strip()
        sides = ('design','observed') if '공통' in role else ('design',) if role=='설계' else ('observed',)
        item = '시설' if match['item'].startswith('시설') else '배출구'
        value = match['value'].strip(' :')
        if not value:
            raise ValueError(f'{role} 자료의 {item} 식별자를 알려주세요.')
        for side in sides:
            previous = base['identity'].get(side,{}).get(item)
            if previous not in (None,value):
                if side=='design':
                    base['factor'] = None
                    base['design_load'] = None
                else:
                    base['measured'] = {}
                base['same_basis'] = None
            base['identity'].setdefault(side,{})[item] = value
            store(side+'.'+item,value,('설계' if side=='design' else '실측')+' '+item,match[0])
    if match:=BASIS.search(text):
        same = match['status'][0] in ('같','동')
        store('same_basis',same,'공정·측정 기준 일치',match[0])
        base['same_basis'] = same
    if re.search(r'설계\s*(?:감축|저감)\s*(?:계수|원단위)',text):
        for match in FACTOR.finditer(text):
            low,high = number_value(match['low']),number_value(match['high'] or match['low'])
            store('factor',[low,high],'설계 감축계수(kg/톤)',match[0])
            base['factor'] = [low,high]
        if 'factor' not in values and re.search(r'설계.{0,18}(?:계수|원단위).{0,12}\d',text):
            raise ValueError('설계의 전후 배출량 차이를 처리량으로 나눈 계수(kg/톤)를 알려주세요.')
    for match in LOAD.finditer(text):
        bound = [number_value(match['low']),number_value(match['high'] or match['low'])]
        store('design_load',bound,'설계계수 적용 처리량 범위(톤/월)',match[0])
        base['design_load'] = bound
    if (remove:=OBSERVED_ONLY.search(text)) and ESTIMATE.search(text):
        raise ValueError('실측만 볼지, 미관측 월에 설계 추정도 적용할지 알려주세요.')
    if remove or (use:=ESTIMATE.search(text)):
        base['estimate'] = not bool(remove)
        store('estimate',base['estimate'],'미관측 월의 설계 추정 적용',(remove or use)[0])

    marks = list(MONTH.finditer(text))
    for index,match in enumerate(marks):
        month = _month(match,base['window'])
        end = marks[index+1].start() if index+1<len(marks) else len(text)
        current = text[match.end():end]
        proof = text[match.start():end]
        if match['role'].startswith('추정'):
            for amount in re.finditer(rf'\s*(?:처리량){ATTACH}({NUM})\s*(?:톤|t)(?![A-Za-z]|\s*/)',current,re.I):
                value = number_value(amount[1])
                store(month+'.activity',value,month+' 추정 적용 처리량(톤)',proof)
                base['activity'][month] = value
        else:
            for field,(lead,unit,label) in MONTH_FIELDS.items():
                for amount in re.finditer(rf'(?<![가-힣]){lead}{ATTACH}({NUM})\s*(?:{unit})(?![A-Za-z]|\s*/)',current,re.I):
                    value = number_value(amount[1])
                    base['measured'].setdefault(month,{})[field] = value
                    store(month+'.'+field,value,month+' 실측 '+label,proof)
    return base, list(values.values())
