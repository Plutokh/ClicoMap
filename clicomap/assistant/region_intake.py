"""Resolve municipality aliases while retaining whole-city scope ambiguity."""
import re
from .novice_language import InputIssue


def normalized(value):
    return re.sub(r'\s+','',value.replace('특별시','').replace('광역시','').replace('특별자치시',''))


def _mentioned(alias,text):
    return bool(re.search(r'(?<![가-힣])'+re.escape(alias)+r'(?=에서|에|의|를|을|는|은|이|가|전체|[\s,·/?.!]|$)',text))


def resolve(text,regions):
    # “광주시” alone can denote a metropolitan municipality or Gyeonggi's city.
    if _mentioned('광주시',text) and not re.search(r'경기(?:도)?\s*광주|광주광역시',text):
        return None,InputIssue('광주광역시와 경기도 광주시 중 어느 지역인가요? 동명 지역을 임의로 선택하지 않습니다.','region')
    compact=normalized(text)
    names=[r for r in regions if normalized(r['name']) in compact]
    if not names:
        for r in regions:
            parts=r['name'].split()
            if len(parts)<3:continue
            city=parts[-2];district=parts[-1]
            aliases={city+' '+district,city.removesuffix('시')+' '+district}
            if any(_mentioned(a,text) or _mentioned(a.replace(' ',''),text) for a in aliases):names.append(r)
    if not names:
        names=[r for r in regions if _mentioned(r['name'].split()[-1],text)]
    if len(names)==1:return names[0]['code'],None
    if len(names)>1:
        return None,InputIssue('대상 지역이 여러 곳으로 해석됩니다. 시도와 시군구를 함께 알려주세요.','region')
    cities={}
    for r in regions:
        p=r['name'].split()
        if len(p)>=3:cities.setdefault(p[-2],[]).append(r['name'])
    for city,children in cities.items():
        if len(children)>1 and (_mentioned(city,text) or _mentioned(city.removesuffix('시'),text)):
            return None,InputIssue(city+' 전체는 여러 구를 합쳐야 합니다. 현재 대화 계산은 시군구 한 곳 단위이며 시 전체 집계는 아직 연결되지 않았습니다. 임의의 한 구로 대체하지 않겠습니다. 구별 검토를 원하면 대상 구를 알려주세요.','region')
    return None,None
