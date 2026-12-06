"""Public funding inputs tied to a municipality and a specific recruitment notice."""

from copy import deepcopy


def _gyeonggi_notice(round_id, units, budget):
    first = round_id == 'initial'
    notice_number = '34' if first else '일반-83'
    announcement = '120359' if first else '123056'
    return {
        'title': f'경기환경에너지진흥원 공고 제2026-{notice_number}호 · 음식점 방지시설 설치 지원',
        'url': f'https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000{announcement}',
        'published': '2026-03-23' if first else '2026-06-10',
        'window': '1차 모집 · 2026-04-17 접수 마감' if first else '2차 모집 · 2026-06-10 게시 · 예산 소진 시까지',
        'eligibility': '해당 시 소재 미세먼지·악취 배출 음식점 · 선정 시설 3년 의무 운영',
        'rate_pct': 90, 'eligible_cost_cap_krw': 40_000_000, 'grant_cap_krw': 36_000_000,
        'announced_units': units, 'public_budget_krw': budget,
    }


NOTICES = {
    ('경기도 의정부시', 2026, 'initial'): _gyeonggi_notice('initial', 2, 64_800_000),
    ('경기도 구리시', 2026, 'initial'): _gyeonggi_notice('initial', 1, 32_400_000),
    ('경기도 의왕시', 2026, 'initial'): _gyeonggi_notice('initial', 1, 32_400_000),
    ('경기도 의정부시', 2026, 'second'): _gyeonggi_notice('second', 1, 32_580_000),
    ('경기도 구리시', 2026, 'second'): _gyeonggi_notice('second', 1, 32_400_000),
    ('경기도 수원시', 2026, 'second'): {
        'title': '수원시 · 2026년 음식점 방지시설 설치 지원 2차 모집',
        'url': 'https://news.suwon.go.kr/_Ext/news/viewPrint.php?reqIdx=202603310949331803',
        'published': '2026-03-31', 'window': '2차 모집 · 2026-04-10 접수 마감',
        'eligibility': '수원시 직화구이 등 저감시설 설치 대상 음식점 · 선정 시설 3년 의무 운영',
        'rate_pct': 90, 'eligible_cost_cap_krw': 36_000_000, 'announced_units': 1,
    },
    ('경기도 양주시', 2026, 'initial'): {
        'title': '양주시 공고 제2026-1370호 · 음식점 방지시설 설치지원 최초 공고',
        'url': ('https://www.yangju.go.kr/www/selectEminwonView.do?key=4075&not_ancmt_mgt_no=66636'
                '&ofr_pageSize=10&pageIndex=11&pageUnit=10&searchCnd=all%C2%AC_ancmt_mgt_no58554'),
        'published': '2026-05-20', 'window': '최초 공고 · 2026-05-20 게시 · 10월 변경 전 기준',
        'eligibility': '양주시 소재 음식점의 외부 미세먼지·악취 방지시설 설치',
        'rate_pct': 90, 'grant_cap_krw': 27_000_000, 'announced_units': 4,
        'grant_source': {'title': '기업마당 · 양주시 최초 공고의 공공지원금 한도',
                         'url':'https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId=PBLN_000000000122305'},
        'units_source': {'title': '경기환경에너지진흥원 · 양주시 최초 공고 지원대상 4개소',
                         'url':'https://ggeea.or.kr/news/320?page=9'},
    },
    ('경기도 양주시', 2026, 'amended'): {
        'title': '양주시 공고 제2026-2184호 · 음식점 방지시설 설치지원 변경 공고',
        'url': ('https://www.yangju.go.kr/www/selectEminwonView.do?key=4075&not_ancmt_mgt_no=68005'
                '&ofr_pageSize=10&pageIndex=1&pageUnit=10&searchCnd=all%C2%AC_ancmt_mgt_no59246'),
        'published': '2026-10-02', 'window': '2026-10-02 변경 공고부터 · 예산 소진 시까지',
        'eligibility': '양주시 소재 음식점의 외부 미세먼지·악취 방지시설 설치',
        'rate_pct': 90, 'grant_cap_krw': 36_000_000,
    },
}
ROUND_LABELS = {'second': '2차 공고', 'initial': '최초 공고', 'amended': '변경 공고'}


def notice_for(fields):
    entry = NOTICES.get(tuple(fields.get(key) for key in ('region_name', 'program_year', 'program_round')))
    return deepcopy(entry)


def scope_options(fields, today):
    return [(year, round_id) for (place, year, round_id), entry in NOTICES.items()
            if place == fields.get('region_name') and entry['published'] <= today
            and fields.get('program_year', year) == year]
