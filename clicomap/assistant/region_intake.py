"""Resolve municipality aliases while retaining whole-city scope ambiguity."""
import re
from .novice_language import InputIssue


_PROVINCES = (
    ('서울', '서울(?:특별시|시)?'), ('부산', '부산(?:광역시|시)?'), ('대구', '대구(?:광역시|시)?'),
    ('인천', '인천(?:광역시|시)?'), ('광주', '광주(?:광역시)?'), ('대전', '대전(?:광역시|시)?'),
    ('울산', '울산(?:광역시|시)?'), ('세종', '세종(?:특별자치시|시)?'), ('경기', '경기(?:도)?'),
    ('강원', '강원(?:특별자치도|도)?'), ('충청북', '충청북도|충북'), ('충청남', '충청남도|충남'),
    ('전라북', '전라북도|전북(?:특별자치도)?'), ('전라남', '전라남도|전남'),
    ('경상북', '경상북도|경북'), ('경상남', '경상남도|경남'), ('제주', '제주(?:특별자치도|도)?'),
)
_REPLY_END = r'입니다|이에요|예요|이요|이고요|에서요|요'
_REPLY_LEAD = (r'\s*(?:(?:그럼|그러면|그렇다면|이번에는)(?:\s+|[,，]\s*))?'
               r'(?:(?:(?:대상|평가|검토)\s*)?지역\s*(?:은|는|이|을|:)?\s*)?')
_REPLY_ACTION = r'(?:바꿔|변경해|수정해|정해|선택해|검토해|해)(?:\s*(?:줘요?|주세요|줄래요))?'
_REPLY_TAIL = (rf'(?:\s*전체)?(?:\s*(?:{_REPLY_END}|(?:으)?로'
               rf'(?:\s*(?:요|{_REPLY_ACTION}|할게요|하겠습니다|보고\s*싶어요))?))?\s*[.!?。！？]?\s*')
_REPLACEMENT = re.compile(r'(?<=\S)\s*(?:말고|대신)\s+(?=\S)')
_QUALIFIED_DISTRICT = re.compile(_REPLY_LEAD+'(?:'+'|'.join(pattern for _,pattern in _PROVINCES)
                                 +r')[\s,·]+[가-힣]{1,12}(?:시|군|구)'+_REPLY_TAIL)
_EXPLICIT_AREA = re.compile(r'(?<![가-힣])(?:'+'|'.join(pattern for _,pattern in _PROVINCES)
                           +r')\s*(?:전체(?=$|에서|의|\s)|에서|[가-힣]{1,12}(?:구|군|시)(?=$|에서|에|의|[\s,，]))')
_CURRENT_PROVINCES = {'전라북도':'전북특별자치도', '강원도':'강원특별자치도'}
_GWANGJU_QUALIFIED = re.compile(r'경기(?:도)?\s*광주|광주광역시')


def _gwangju_issue():
    return InputIssue('광주광역시와 경기도 광주시 중 어느 지역인가요?', 'region')


def normalized(value):
    return re.sub(r'\s+','',value.replace('특별시','').replace('광역시','').replace('특별자치시',''))


def _parts(name):
    parts = name.split()
    # The geography catalogue stores names such as 전주시완산구 as one token.
    if len(parts) == 2:
        match = re.fullmatch(r'(.+?시)(.+구)', parts[1])
        if match:
            return [parts[0], *match.groups()]
    return parts


def _mentioned(alias,text):
    # 고양이 is a complete noun. Use 고양시 or another location marker for the city.
    particle_i = '' if alias == '고양' else '|이'
    return bool(re.search(r'(?<![가-힣])'+re.escape(alias)
                          +rf'(?=에서|에|의|를|을|는|은{particle_i}|가|로|으로|전체|(?:{_REPLY_END})(?=[\s,?.!]|$)|[\s,·/?.!]|$)',text))


def _matches_reply(text, name):
    if not name:
        return False
    parts = _parts(name)
    province = next((pattern for _, pattern in _PROVINCES if re.fullmatch(pattern, parts[0])), re.escape(parts[0]))
    address = rf'(?:{province})' if len(parts) == 1 else rf'(?:(?:{province})[\s,·]*)?'
    if len(parts) >= 3:
        address += rf'(?:{re.escape(parts[-2].removesuffix("시"))}시?\s*)?'
    if len(parts) >= 2:
        address += re.escape(parts[-1])
    return bool(re.fullmatch(_REPLY_LEAD+address+_REPLY_TAIL,text))


def _matches_region(text, code, regions):
    return any(_matches_reply(text,row['name']) for row in regions if row['code']==code)


def is_region_reply(text, region_code, regions):
    """Recognize a complete place-only reply after the resolver found one match."""
    if _matches_region(text,region_code,regions):
        return True
    correction = _region_replacement(text,regions)
    return correction is not None and region_code is not None and correction[0]==region_code


def _known_reply(text, resolved, regions):
    code, issue = resolved
    if code:
        return _matches_region(text,code,regions)
    if issue:
        if re.fullmatch(_REPLY_LEAD+r'광주시?'+_REPLY_TAIL, text):
            return True
        if any(_matches_reply(text,row['name']) for row in regions):
            return True
        city = city_districts(text,regions)
        return bool(city and _matches_reply(text,city['name']))
    return False


def _region_replacement(text, regions):
    old, *new = _REPLACEMENT.split(text)
    if len(new)==1:
        old = old.rstrip(' ,，')
        former = _resolve(old,regions)
        if _known_reply(old,former,regions):
            target = _resolve(new[0],regions)
            if _known_reply(new[0],target,regions):
                return target
    return None


def classify_region(text, regions):
    """Return the resolved region, its issue, and whether the turn only answers about place."""
    if correction := _region_replacement(text,regions):
        return (*correction,True)
    code, issue = _resolve(text,regions)
    if not code and _QUALIFIED_DISTRICT.fullmatch(text):
        return None, issue or InputIssue('시도와 시군구의 조합을 보유 지역 목록에서 확인하지 못했습니다. 평가할 지역을 다시 알려주세요.','region'), True
    return code, issue, _known_reply(text,(code,issue),regions)


def resolve_reply(text, regions):
    """Resolve or report ambiguity for a stand-alone answer about the evaluation area."""
    code, issue, region_only = classify_region(text,regions)
    return (code,issue) if region_only else (None,None)


def _declared_provinces(text):
    result={key for key,pattern in _PROVINCES if re.search(r'(?<![가-힣])(?:'+pattern+r')(?=에서|에|의|전체|[\s,·/?.!]|$|[가-힣]{1,6}(?:구|군|시))',text)}
    if re.search(r'경기(?:도)?\s*광주',text):
        result.discard('광주')
    return result


def _belongs(province, declared):
    return any(key in declared and re.fullmatch(pattern,province) for key,pattern in _PROVINCES)


def city_districts(text, regions):
    """Match a multi-district municipality and retain its distinct catalogue entries."""
    groups={}
    for row in regions:
        parts=_parts(row['name'])
        if len(parts)>=3:
            groups.setdefault((parts[0],parts[-2]),{})[parts[-1]]=row['code']
    declared=_declared_provinces(text)
    matched=[(province,city) for (province,city),districts in groups.items()
             if len(districts)>1 and (not declared or _belongs(province,declared))
             and (_mentioned(city,text) or _mentioned(city.removesuffix('시'),text))
             and not any(_mentioned(district,text) for district in districts)]
    if len(matched)==1:
        province,city=matched[0]
        districts=groups[(province,city)]
        province=_CURRENT_PROVINCES.get(province,province)
        return dict(name=f'{province} {city}',short=city,
                    districts=[dict(code=code,name=name) for name,code in sorted(districts.items(),key=lambda row:row[1])])
    return None


def city_label(text, regions):
    """Find a catalogue city label, for flows whose figures are provided by the user."""
    if match:=city_districts(text,regions):
        city=match['short']
        return match['name'],city if city in text else city.removesuffix('시')
    return None


def resolve(text,regions):
    return _region_replacement(text,regions) or _resolve(text,regions)


def has_explicit_area(text):
    """Find a stated area even when the catalogue cannot resolve its name."""
    return bool(_EXPLICIT_AREA.search(text))


def _resolve(text,regions):
    # “광주시” alone can denote a metropolitan municipality or Gyeonggi's city.
    if _mentioned('광주시',text) and not _GWANGJU_QUALIFIED.search(text):
        return None,_gwangju_issue()
    # Match the declared province before trying a district-only alias. A
    # partial catalogue must never turn Busan Nam-gu into Ulsan Nam-gu.
    declared=_declared_provinces(text)
    if declared:
        regions=[r for r in regions if _belongs(r['name'].split()[0],declared)]
        if not regions:return None,InputIssue('말씀하신 시도의 시군구를 보유 지역 목록에서 확인하지 못했습니다. 시도와 시군구를 다시 확인해 주세요. 다른 시도의 동명 지역으로 바꾸지 않습니다.','region')
    compact=normalized(text)
    names=[r for r in regions if not r.get('boiler_notice_only') and normalized(r['name']) in compact]
    if not names:
        for r in regions:
            parts=_parts(r['name'])
            if len(parts)<3:continue
            city=parts[-2];district=parts[-1]
            aliases={city+' '+district,city.removesuffix('시')+' '+district}
            if any(_mentioned(a,text) or _mentioned(a.replace(' ',''),text) for a in aliases):names.append(r)
    if not names:
        names=[r for r in regions if _mentioned(_parts(r['name'])[-1],text)]
    if not names and '경기' in declared and _mentioned('광주',text):
        names=[r for r in regions if _parts(r['name'])[-1]=='광주시']
    if not names:
        for r in regions:
            if r.get('boiler_notice_only'):
                city = _parts(r['name'])[-1].removesuffix('광역시').removesuffix('시')
                if _mentioned(city, text) or _mentioned(city+'시', text):
                    names.append(r)
    if len(names)==1:return names[0]['code'],None
    if len(names)>1:
        return None,InputIssue('대상 지역이 여러 곳으로 해석됩니다. 시도와 시군구를 함께 알려주세요.','region')
    if _mentioned('광주',text) and not _GWANGJU_QUALIFIED.search(text):
        return None,_gwangju_issue()
    if _mentioned('광주광역시',text):
        return None,InputIssue('광주광역시의 어느 구를 검토할까요?', 'region')
    cities={}
    for r in regions:
        p=_parts(r['name'])
        if len(p)>=3:cities.setdefault(p[-2],[]).append(r['name'])
    for city,children in cities.items():
        if len(children)>1 and (_mentioned(city,text) or _mentioned(city.removesuffix('시'),text)):
            return None,InputIssue(city+' 전체는 여러 구를 합쳐야 합니다. 현재 대화 계산은 시군구 한 곳 단위이며 시 전체 집계는 아직 연결되지 않았습니다. 임의의 한 구로 대체하지 않겠습니다. 구별 검토를 원하면 대상 구를 알려주세요.','region')
    return None,None
