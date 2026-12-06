"""Dated official notices for household boiler programs. Quantities are program totals."""

from copy import deepcopy


_NOTICES = {
    ('11680', 2024): dict(
        id='gangnam_boiler_20240219', region_name='서울 강남구', published='2024-02-19',
        title='서울 강남구 · 2024년 가정용 친환경 보일러 신청 안내',
        url='https://www.gangnam.go.kr/center/board/B_000282/1096088/view.do?mid=MC190301&office=3220062',
        rate_krw=600_000, announced_units=80, window='2024-02-01부터 예산 소진 시까지',
        eligibility='2024년 환경표지 인증 가정용 콘덴싱 보일러를 설치하는 강남구 저소득층·취약계층, 적격 다자녀가구·사회복지시설',
    ),
    ('26380', 2025): dict(
        id='saha_boiler_20251128', region_name='부산 사하구', published='2025-11-28',
        title='부산 사하구 괴정1동 · 2025년 가정용 친환경 보일러 설치 지원사업 안내',
        url='https://www.busan.go.kr/jumin04/1708366', rate_krw=600_000,
        window='2025-02-10 접수 시작 · 방문 12-12, 온라인 12-14까지 · 예산 소진 시 조기 종료',
        eligibility='사하구 소재 주택에 2025년 친환경 보일러를 설치·교체한 저소득층·취약계층 등. 중복지원 제외.',
    ),
    ('41480', 2025): dict(
        id='paju_boiler_20250219', region_name='경기 파주시', published='2025-02-19',
        title='파주시 · 2025년 가정용 친환경 보일러 설치지원 사업 공고',
        url='https://dong.paju.go.kr/dong/user/board/BD_board.view.do?bbsCd=1022&q_ctgCd=4063&seq=20250219111448910',
        rate_krw=600_000, announced_units=107, budget_krw=64_200_000,
        window='2025-02-21~2025-12-12 · 예산 소진 시 조기 종료',
        eligibility='파주시 저소득·취약계층의 2025년 적격 보일러 교체. 도시가스 미공급 지역의 특정 기존 연료는 인증 LPG 예외.',
    ),
    ('41190', 2025): dict(
        id='bucheon_boiler_20250131', region_name='경기 부천시', published='2025-01-31',
        title='부천시 · 2025년도 가정용 친환경 보일러 설치지원사업 시행',
        url=('https://bucheon.go.kr/site/program/board/basicboard/view?boardtypeid=26736'
             '&encid=398eMuzxbHGTK9+nInnx2Q%3D%3D&menuid=148002001001&pagesize=10'),
        rate_krw=600_000, announced_units=70, window='2025-02-03부터 예산 소진 시까지',
        eligibility='부천시의 2025년 가정용 친환경 보일러 설치 저소득층·취약계층',
    ),
    ('26530', 2025): dict(
        id='sasang_boiler_20250217', region_name='부산 사상구', published='2025-02-17',
        title='부산 사상구 · 2025년 가정용 친환경 보일러 보조금 지원사업 안내',
        url='https://www.sasang.go.kr/board/view.do?boardId=BBS_0000001&dataSid=536369&menuCd=DOM_000000104008001000',
        rate_krw=600_000,
        window='2025-02-10 접수 시작 · 2025-11-25 예산 소진에 따른 조기 종료 공지',
        window_url='https://www.sasang.go.kr/board/view.do?boardId=BBS_0000001&dataSid=553379&menuCd=DOM_000000104008001000',
        eligibility='사상구에서 2025년 적격 가정용 친환경 보일러를 설치한 저소득·취약계층. 일반가구 제외.',
    ),
    ('11200', 2025): dict(
        id='seongdong_boiler_20250908', region_name='서울 성동구', published='2025-09-08',
        title='성동구 응봉동 · 2025년 가정용 친환경보일러 설치지원사업 안내',
        url='https://www.sd.go.kr/eungbong/selectBbsNttView.do?bbsNo=274&key=2546&nttNo=351815&pageIndex=1&pageUnit=10',
        rate_krw=700_000, announced_units=60, window='2025년 1월부터 예산 소진 시까지',
        eligibility='2025년 환경표지 인증 콘덴싱 가스보일러를 설치한 성동구 저소득층·취약계층·적격 다자녀가구 등',
        population='vulnerable_households', funding='대당 국·시비 합계 60만원과 구비 10만원',
    ),
    ('42780', 2025): dict(
        id='cheorwon_boiler_20250502', region_name='강원 철원군', published='2025-05-02',
        title='철원군 · 2025년 가정용 저녹스 보일러 지원사업 공고',
        url=('https://www.cwg.go.kr/www/selectBbsNttView.do?bbsNo=25&integrDeptCode=&key=1226'
             '&nttNo=230293&pageIndex=22&pageUnit=10&searchCnd=SJ&searchCtgry=&searchKrwd=%EC%A7%80%EC%9B%90'),
        rate_krw=600_000, rate_is_cap=True, announced_units=10,
        window='2025-05-19부터 예산 소진 시까지',
        eligibility='환경표지 인증 70kW 이하 콘덴싱 가스보일러로 교체하는 철원군 저소득층·취약계층',
    ),
    ('46230', 2025): dict(
        id='gwangyang_boiler_20250115', region_name='전남 광양시', published='2025-01-15',
        title='광양시 공고 제2025-122호 · 가정용 친환경 보일러 설치지원',
        url='https://gwangyang.go.kr/saeol/gosi.es?act=view&mid=a11005010000&nPage=419&seq=55468&type_code=',
        rate_krw=600_000, window='2025-01-15부터 예산 소진 시까지 · 2025-05-22 2차 공고',
        eligibility='광양시 저소득층 중 2025년에 가정용 친환경 보일러를 설치·교체한 건축물 소유자 또는 세입자',
        scope='회차별 공고의 대당 단가만 적용 · 1차 30대와 2차 20대는 연간 물량으로 합산하지 않음',
    ),
    ('11410', 2025): dict(
        id='seodaemun_boiler_20250203', region_name='서울 서대문구', published='2025-02-03',
        title='서대문구 · 2025년 가정용 친환경보일러 설치지원 시행 공고',
        url='https://www.sdm.go.kr/news/notice/notice.do?mode=view&sdmBoardSeq=299758',
        rate_krw=600_000, window='2025-02-03부터 예산 소진 시까지',
        eligibility='2025년에 가정용 친환경 보일러를 설치·교체한 서대문구 저소득층·취약계층',
    ),
    ('11650', 2025): dict(
        id='seocho_boiler_20250124', region_name='서울 서초구', published='2025-01-24',
        title='서초구 · 2025년 가정용 친환경보일러 설치 지원사업 안내',
        url='https://www.seocho.go.kr/site/seocho/ex/bbs/View.do?bcIdx=396446&cbIdx=57',
        rate_krw=600_000, window='2025-01-17~2025-12-17 · 안내에 2026년 이후 사업 종료 명시',
        eligibility='2025년에 인증 보일러를 설치한 서초구 저소득층·취약계층, 적격 다자녀가구·사회복지시설',
    ),
    ('44210', 2025): dict(
        id='seosan_boiler_20251114', region_name='충남 서산시', published='2025-11-14',
        title='서산시 대산읍 · 2025년 11월 이장회의 자료 8쪽, 친환경 보일러 지원',
        url='https://www.seosan.go.kr/DATA/bbs/178/20251114114753468AkDllH.pdf',
        rate_krw=600_000, window='2025-12-05까지 · 예산 소진 시 조기 마감',
        eligibility='서산시 기초생활수급권자·차상위계층·장애수당 또는 차상위장애연금 수급자·적격 다자녀가구',
        dated_remaining={'units':47,'as_of':'2025-10-28'},
    ),
    ('46150', 2025): dict(
        id='suncheon_boiler_20250205', region_name='전남 순천시', published='2025-02-05',
        title='순천시 · 2025년 가정용 친환경 보일러 설치비 지원 발표',
        url='https://www.suncheon.go.kr/kr/news/0006/0001/?mode=view&seq=67828',
        rate_krw=600_000, announced_units=15, window='2025-02-05부터 선착순 접수',
        eligibility='순천시 가정의 저소득·취약계층 및 기준중위소득 100% 이하 적격 다자녀가구',
    ),
    ('11680', 2025): dict(
        id='gangnam_boiler_20250218', region_name='서울 강남구', published='2025-02-18',
        title='강남구 · 2025년 저소득층 친환경 보일러 설치 지원',
        url='https://www.gangnam.go.kr/board/B_000031/1074206/view.do?mid=ID01_0313',
        window_url='https://www.gangnam.go.kr/center/board/B_000282/1100813/view.do?mid=MC100301',
        rate_krw=600_000, budget_krw=36_000_000,
        window='2025년 2~12월 · 예산 소진 시 종료',
        eligibility='강남구 저소득·취약계층 및 공고 요건을 충족하는 다자녀가구·민간 사회복지시설 등',
        scope='공표 예산과 단가로 계산한 편성 상한 · 공고 물량과 지급 실적은 별도 확인',
    ),
    ('11590', 2026): dict(
        id='dongjak_boiler_20260119', region_name='서울 동작구', published='2026-01-19',
        title='동작구 · 2026년 가정용 친환경보일러 설치지원사업 시행 안내',
        url='https://www.dongjak.go.kr/portal/bbs/B0000022/view.do?menuNo=200641&nttId=10731253',
        rate_krw=600_000, announced_units=100, window='2026-01-19~2026-12-18 · 예산 소진 시 종료',
        eligibility='동작구 취약계층의 2020년 4월 3일 이전 설치 보일러를 2026년에 인증 보일러로 교체',
    ),
    ('47130', 2026): dict(
        id='gyeongju_boiler_20260205', region_name='경북 경주시', published='2026-02-05',
        title='경주시 · 2026년 가정용 친환경 보일러 설치 지원사업 공고',
        url='https://www.gyeongju.go.kr/open_content/ko/page.do?mnu_uid=423&parm_bod_uid=314073&step=258',
        rate_krw=600_000, announced_units=100, window='2026-02-10부터 예산 소진 시까지',
        eligibility='경주시 취약계층·저소득층의 2026년 환경표지 인증 가정용 보일러 설치',
    ),
    ('31140', 2025): dict(
        id='ulsan_namgu_boiler_20250902', region_name='울산 남구', published='2025-09-02',
        title='울산 남구 신정3동 · 2025년 가정용 친환경보일러 설치지원 사업 안내',
        url='https://www.ulsannamgu.go.kr/cop/bbs/selectBoardArticle.do?bbsId=sinjung3dongNotice&nttId=494195',
        rate_krw=600_000, announced_units=256, window='2025-02-10부터 예산 소진 시까지',
        eligibility='울산 남구 취약계층 세대의 2025년 가정용 친환경 보일러 설치·교체',
        dated_remaining={'units': 107, 'as_of': '2025-09-01'},
    ),
    ('11200', 2026): dict(
        id='seongdong_boiler_general_202601', region_name='서울 성동구', published='2026-01-12',
        title='성동구 · 2026년 가정용 친환경 보일러 신청접수(일반가구)',
        url='https://www.sd.go.kr/booking/viewTnOnlineRceptU1.do?key=4871&progrmNo=665&sc3=202601',
        rate_krw=100_000, announced_units=160,
        window='2026-01-12 접수 시작 · 본문과 예약표의 종료일 표기가 다름 · 접수 종료',
        eligibility='2026년에 환경표지 인증을 받은 70kW 이하 콘덴싱 보일러로 교체하는 성동구 일반 가구',
        population='general_households',
    ),
    ('26350', 2025): dict(
        id='haeundae_boiler_20251215', region_name='부산 해운대구', published='2025-12-15',
        title='해운대구 2025-1898호 · 가정용 친환경 보일러 설치 지원사업 재공고(2차)',
        url=('https://eminwon.haeundae.go.kr/emwp/gov/mogaha/ntis/web/ofr/action/OfrAction.do'
             '?Key=B_Subject&context=NTIS&countYn=Y&homepage_pbs_yn=Y&initValue=Y'
             '&jndinm=OfrNotAncmtEJB&method=selectOfrNotAncmtRegst&nodate_recent_mm=12'
             '&not_ancmt_mgt_no=51738&not_ancmt_se_code=01%2C04%2C05&ofr_pageSize=10'
             '&subCheck=Y&title=%EA%B3%A0%EC%8B%9C%EA%B3%B5%EA%B3%A0'),
        rate_krw=600_000, announced_units=545, window='2025-02-01~2025-12-19(2차 재공고)',
        eligibility='가정용 친환경 보일러로 교체하는 해운대구 저소득층·취약계층 등',
    ),
    ('28260', 2025): dict(
        id='incheon_seogu_boiler_20251126', region_name='인천 서구', published='2025-11-26',
        title='인천 서구 · 2025년 가정용 친환경 보일러 지원 안내(수정 2차)',
        url='https://www.seohae.go.kr/open_content/dong/bbs/bbsMsgDetail.do?bcd=notice&msg_seq=29684',
        rate_krw=600_000, announced_units=400,
        window='2025년 사업 · 2025-11-26 수정 2차 안내 기준',
        eligibility='인천 서구의 지원 대상 저소득층·취약계층 등의 2025년 가정용 친환경 보일러 설치',
        dated_remaining={'units': 50, 'as_of': '2025-11-26'},
    ),
    ('28237', 2025): dict(
        id='bupyeong_boiler_20250625', region_name='인천 부평구', published='2025-06-25',
        title='인천 부평구 · 2025년 가정용 친환경보일러 지원 변경 공고 안내',
        url='https://www.icbp.go.kr/main/bbs/bbsMsgDetail.do?bcd=environment&msg_seq=6518&pgno=9',
        rate_url='https://www.icbp.go.kr/newsWebzine/newsWebzineNo/newsWebzineNoDetail.do?menudetail=22&no_seq=9584&pgno=19',
        rate_krw=600_000, announced_units=270, window='2025-02-03 접수 시작 · 2025-06-25 증액 공고 기준',
        eligibility='2025년에 3년 이상 된 가정용 보일러를 교체한 부평구 저소득·취약계층, 적격 다자녀 가구 및 사회복지시설',
    ),
    ('41450', 2024): dict(
        id='hanam_boiler_20240801', region_name='경기 하남시', published='2024-08-01',
        title='하남시 · 청정하남 2024년 8월호 친환경 보일러 지원 안내',
        url='https://www.hanam.go.kr/DATA/newsletter/3462/20240727053203364_69wX.pdf',
        rate_krw=600_000, announced_units=69, window='2024-02-05부터 예산 소진 시까지',
        eligibility='하남시 저소득·취약계층, 적격 다자녀 가구와 사회복지시설의 친환경 보일러 설치·교체',
    ),
    ('44200', 2025): dict(
        id='asan_boiler_20250324', region_name='충남 아산시', published='2025-03-24',
        title='아산시 · 2025년 가정용 친환경 보일러 설치 지원 사업(저소득층) 공고',
        url=('https://www.asan.go.kr/main/cms/?PageNo=33&m_mode=view&no=131'
             '&pds_no=2025032409261869657&tb_nm=city_news_notice'),
        rate_krw=600_000, announced_units=30, window='2025-04-01~2025-04-25',
        scope='4월 모집 공고의 물량 · 추가 접수 및 연간 최종 실적은 별도',
        eligibility='2025년 1월 1일 이후 가정용 친환경 보일러를 설치·교체한 아산시 저소득층·취약계층',
    ),
    ('44250', 2025): dict(
        id='gyeryong_boiler_20250219', region_name='충남 계룡시', published='2025-02-19',
        title='계룡시 2025-151호 · 2025년 가정용 친환경 보일러 설치지원 사업 공고(수정)',
        url='https://new.gyeryong.go.kr/kr/html/sub03/030102.html?mng_no=eaf470d235514acc97cc369010f7b705&mode=V',
        rate_krw=600_000, announced_units=28, window='2025-02-25~2025-12-05 · 예산 소진 시 조기 마감',
        eligibility='2025년에 가정용 친환경 보일러를 설치·교체하는 계룡시 저소득층·취약계층',
    ),
    ('47130', 2024): dict(
        id='gyeongju_boiler_20240513', region_name='경북 경주시', published='2024-05-13',
        title='경주시 · 2024년 가정용 친환경 보일러 설치 지원사업 수정공고',
        url='https://www.gyeongju.go.kr/health/page.do?mnu_uid=3143&parm_bod_uid=276057&step=258',
        rate_krw=600_000, announced_units=135, window='2024-03-04부터 예산 소진 시까지 · 5월 수정공고 기준',
        eligibility='2024년에 환경표지 인증 가정용 보일러를 설치한 경주시 저소득층·취약계층과 사회복지시설',
    ),
    ('47130', 2025): dict(
        id='gyeongju_boiler_20250203', region_name='경북 경주시', published='2025-02-03',
        title='경주시 · 2025년 가정용 친환경 보일러 설치 지원사업 공고',
        url='https://www.gyeongju.go.kr/open_content/ko/page.do?mnu_uid=423&parm_bod_uid=289296&step=258',
        rate_krw=600_000, announced_units=136, window='2025-02-17부터 예산 소진 시까지',
        eligibility='경주시 저소득층·취약계층의 2025년 환경표지 인증 가정용 보일러 설치',
    ),
    ('47190', 2025): dict(
        id='gumi_boiler_20250208', region_name='경북 구미시', published='2025-02-08',
        title='구미시 · 2025년 가정용 친환경 보일러 사업 최초 안내(전체 물량)',
        url='https://www.gumi.go.kr/sinpyeong1/board/post/view.do?bcIdx=1&idx=817436&mid=0201000000',
        rate_krw=600_000, announced_units=131, window='2025-02-06부터 예산·물량 소진 시까지(최초 공고)',
        eligibility='구미시 저소득층·취약계층의 2025년 가정용 친환경 보일러 설치·교체',
    ),
    ('11620', 2025): dict(
        id='gwanak_boiler_20251224', region_name='서울 관악구', published='2025-12-24',
        title='관악구 · 2025년 가정용 친환경 보일러 설치지원 시행 공고',
        url='https://www.gwanak.go.kr/site/gwanak/ex/bbs/View.do?bcIdx=170719&cbIdx=239',
        rate_krw=600_000, announced_units=220,
        window='2025-02-03~2025-12-19 · 게시본에 마감 표시',
        eligibility='2025년에 관악구에서 친환경 보일러를 설치·교체한 취약계층과 공고 자격에 맞는 다자녀 가구',
    ),
    ('42760', 2025): dict(
        id='pyeongchang_boiler_20250225', region_name='강원 평창군', published='2025-02-25',
        title='평창군 · 2025년 가정용 저녹스 보일러 설치 지원사업 공고',
        url='https://m.pc.go.kr/portal/government/government-notification?noticeMgrNo=38347',
        rate_krw=600_000, announced_units=12, window='2025-03-05부터 사업비 소진 시까지',
        eligibility='평창군에서 가정용 친환경 보일러로 교체하는 저소득·취약계층 가구',
    ),
    ('45180', 2025): dict(
        id='jeongeup_boiler_20251113', region_name='전북 정읍시', published='2025-11-13',
        title='정읍시 내장상동 · 2025년 가정용 친환경 보일러 보급사업 신청 안내',
        url='https://www.jeongeup.go.kr/board/view.jeongeup?boardId=BBS_0000012&dataSid=1393685',
        rate_krw=600_000, announced_units=72, window='2025년 사업 · 예산 소진 시까지',
        eligibility='정읍시 저소득·취약계층 가구의 2025년 적격 보일러 설치·교체, 한 가구당 한 대',
        dated_remaining={'units': 8, 'as_of': '2025-11-13'},
    ),
    ('46880', 2025): dict(
        id='jangseong_boiler_20250610', region_name='전남 장성군', published='2025-06-10',
        title='장성군 북이면 · 2025년 6월 10일 이장회의서류 12쪽',
        url=('https://www.jangseong.go.kr/file/wsboard/data/story_bukih/1749538569.pdf/'
             '%EC%9D%B4%EC%9E%A5%ED%9A%8C%EC%9D%98%EC%84%9C%EB%A5%98-2025.%2B6.%2B10..pdf?idx=80193'),
        rate_krw=600_000, announced_units=7, window='2025-05-20부터 예산 소진 시까지',
        eligibility='장성군 저소득·취약계층의 적격 보일러 설치·교체, 노후 보일러 교체 우선',
    ),
    ('31200', 2025): dict(
        id='ulsan_bukgu_boiler_20250207', region_name='울산 북구', published='2025-02-07',
        title='울산 북구 · 2025년 가정용 친환경 보일러 설치 지원사업 안내',
        url='https://www.bukgu.ulsan.kr/lay1/bbs/S1T62C83/A/1/view.do?article_seq=304893&mode=view&cpage=7&rows=10',
        rate_krw=600_000, rate_is_cap=True, announced_units=120,
        window='2025-02-10~2025-12-05 · 예산 소진 시 조기 종료',
        eligibility='울산 북구의 2025년 가정용 친환경 보일러 설치 지원 대상 취약계층',
    ),
    ('44270', 2025): dict(
        id='dangjin_boiler_20250317', region_name='충남 당진시', published='2025-03-17',
        title='당진시 공고 제2025-729호 · 2025년 가정용 친환경 보일러 설치 지원사업',
        url='https://www.dangjin.go.kr/prog/soapClient/kor/sub03_03_01_02/view.do?not_ancmt_mgt_no=50864&pageIndex=15',
        rate_krw=600_000, rate_is_cap=True, announced_units=72, budget_krw=43_200_000,
        window='2025-03-19~2025-09-30 · 예산 소진 시 조기 종료',
        eligibility='당진시 저소득·취약계층의 2025년 적격 보일러 설치·교체',
        funding='공고 예산은 국비 60%·시비 40%. 설치가격이 60만원 이하이면 그 가격까지만 지원.',
    ),
    ('41570', 2025): dict(
        id='gimpo_boiler_20250204', region_name='경기 김포시', published='2025-02-04',
        title='김포시 공고 제2025-267호 · 2025년 가정용 친환경 보일러 보급사업',
        url=('https://www.gimpo.go.kr/portal/ntfcPblancView.do?cate_cd=1&key=1004'
             '&not_ancmt_mgt_no=67527&pageIndex=293&searchCnd=40900000000'),
        rate_krw=600_000, announced_units=128,
        window='2025-02-04~2025-12-09 · 사업비 소진 시 조기 종료',
        eligibility='김포시 저소득층·취약계층 등의 2025년 가정용 친환경 보일러 설치·교체',
    ),
    ('41830', 2024): dict(
        id='yangpyeong_boiler_20240314', region_name='경기 양평군', published='2024-03-14',
        title='양평군 · 2024년 가정용 친환경 보일러 설치 지원사업 공고',
        url=('https://www.yp21.go.kr/www/selectBbsNttView.do?bbsNo=5&integrDeptCode=&key=1119'
             '&nttNo=270229&pageIndex=21&searchCnd=SJ&searchCtgry=&searchKrwd=%ED%99%98%EA%B2%BD'),
        rate_krw=600_000, rate_is_cap=True, announced_units=31,
        window='2024-03-18~2024년 12월 · 예산 소진 시 조기 종료',
        eligibility='양평군 저소득·취약계층 가구와 사회복지시설의 가정용 친환경 보일러 설치',
    ),
    ('42130', 2024): dict(
        id='wonju_boiler_20240205', region_name='강원 원주시', published='2024-02-05',
        title='원주시 · 2024년 가정용 친환경 보일러 설치 지원사업 공식 안내',
        url='https://www.wonju.go.kr/www/selectBbsNttView.do?bbsNo=145&key=222&nttNo=432489',
        rate_krw=600_000, announced_units=55,
        window='2024-02-05부터 접수 · 예산 소진 시까지(원주시 제2024-319호)',
        eligibility='원주시의 저소득·취약계층, 기준중위소득 70% 이하 다자녀 가구 및 사회복지시설',
    ),
    ('42130', 2025): dict(
        id='wonju_boiler_20250205', region_name='강원 원주시', published='2025-02-05',
        title='원주시 공고 제2025-263호 · 2025년 가정용 친환경 보일러 설치 지원사업',
        url='https://www.wonju.go.kr/www/selectBbsNttView.do?bbsNo=140&key=216&nttNo=453991',
        rate_krw=600_000, announced_units=70, budget_krw=42_000_000,
        window='2025-02-05~2025-12-05 · 예산 소진 시 조기 종료',
        eligibility='원주시에 주소를 둔 건물에서 2025년 가정용 친환경 보일러를 설치·교체하는 저소득층·취약계층',
    ),
    ('45710', 2025): dict(
        id='wanju_boiler_20250131', region_name='전북 완주군', published='2025-01-31',
        title='완주군 · 2025년 가정용 친환경 보일러 설치 지원사업 안내',
        url=('https://www.wanju.go.kr/atc/planweb/board/view.9is?boardUid=ff8080818a49961a018ab011af3543bc'
             '&categoryUid2=&contentUid=ff808081898ba9ba0189f1e5b91c01d&dataUid=4028a6029401e6fd0194bb83b30a0c1d&page=155'),
        rate_krw=600_000, announced_units=20, budget_krw=12_000_000,
        window='2025-02-03부터 예산 소진 시까지',
        eligibility='완주군 저소득·취약계층 가구의 2025년 친환경 보일러 설치·교체 · 가구당 한 대',
        funding='공고 예산은 국비 60%·도비 12%·군비 28%',
    ),
    ('26710', 2025): dict(
        id='gijang_boiler_20250121', region_name='부산 기장군', published='2025-01-21',
        title='기장군 · 2025년 가정용 친환경(저녹스) 보일러 설치지원 사업 안내',
        url='https://www.gijang.go.kr/board/view.gijang?boardId=BBS_0000002&dataSid=233382&menuCd=DOM_000000101001001000',
        rate_krw=600_000, announced_units=303, budget_krw=181_800_000,
        window='2025-01-14~2025-12-16 · 예산 소진 시 조기 종료',
        eligibility='기장군 저소득·취약계층의 2025년 적격 보일러 설치·교체. 도시가스 미공급 지역의 특정 기존 연료는 인증 LPG 예외.',
        funding='공고 예산은 국비 109,080,000원·시비 36,360,000원·군비 36,360,000원',
    ),
}


CITY_NOTICE_REGIONS = {
    '30000': '대전광역시',
    '41110': '경기도 수원시',
    '41130': '경기도 성남시',
    '41190': '경기도 부천시',
    '45110': '전북특별자치도 전주시',
}

SUPPORT_OUTCOMES = {
    ('41570', 2025): dict(
        units=94,
        report_date='2026-02-02',
        title='김포시 · 2025년도 주요성과, 친환경보일러 보급사업',
        url='https://www.gimpocouncil.go.kr/upload/mnts/apndx/a08/20260225155831-361062.pdf',
        basis='시의회 공개 업무보고 본문 122쪽 · 김포시 저소득층·취약계층 지원 실적',
    ),
}


_NOTICES.update({
    ('41110', 2025): dict(
        id='suwon_boiler_20250314', region_name='경기 수원시', published='2025-03-14',
        title='수원시 · 2025년 가정용 친환경 보일러 설치 지원사업',
        url=('https://paldal.suwon.go.kr/bbsplus/view.asp?bd_gubn=16&code=tbl_bbs_sub200510'
             '&dong_gubn=&menuid=&mnuflag=&no=MTY0MjMg&page=21'),
        budget_url='https://news.suwon.go.kr/?p=26&reqIdx=202502120937137253&viewMode=view',
        rate_krw=600_000, announced_units=128, budget_krw=76_800_000,
        window='2025-02-03~2025-12-05 · 물량 소진 시 조기 마감',
        eligibility='2019-12-31까지 설치한 가정용 노후 보일러를 교체하는 수원시 저소득·취약계층',
        dated_remaining={'units': 103, 'as_of': '2025-03-14'},
    ),
    ('30000', 2025): dict(
        id='daejeon_boiler_20250205', region_name='대전광역시', published='2025-02-05',
        title='대전광역시 공고 제2025-130호 · 가정용 친환경 보일러 설치 지원사업',
        url=('https://daejeon.go.kr/drh/drhGosiView.do?conifmenddt=2025-12-31'
             '&conifmstdt=2025-01-01&gosigbn=A&menuSeq=1908&pageIndex=1&sno=49685&title='),
        rate_krw=600_000, rate_is_cap=True, announced_units=1_000, budget_krw=600_000_000,
        window='2025-02-10~2025-12-05 · 예산 소진 시 조기 마감',
        eligibility='2025년 가정용 친환경 보일러를 설치·교체하는 대전시 저소득층·취약계층 등',
        funding='공고 총사업비는 국비 60%·대전시비 40%. 설치비가 60만원 미만이면 설치비까지만 지원합니다.',
    ),
    ('41130', 2025): dict(
        id='seongnam_boiler_20250207', region_name='경기 성남시', published='2025-02-07',
        title='성남시 비전성남 · 취약계층 친환경 보일러 설치비 지원 발표',
        url='https://snvision.seongnam.go.kr/20424',
        rate_krw=600_000, announced_units=69, budget_krw=41_400_000,
        window='2025년 사업 · 종료일은 연결한 발표 자료에서 미확인',
        eligibility='저소득·취약계층 및 소득요건에 해당하는 다자녀가구·사회복지시설 등 성남시 지원 대상',
        funding='성남시 발표 총사업비에 국비 60% 포함. 나머지 재원의 세부 분담은 해당 발표에서 확인되지 않습니다.',
        prior_support=dict(year=2024, households=69, unit_krw=600_000,
                           basis='성남시가 2025-02-07에 공표한 2024년 지원 집계'),
    ),
    ('45110', 2024): dict(
        id='jeonju_boiler_20240213', region_name='전북 전주시', published='2024-02-13',
        title='전주시 공보담당관 · 저소득층 가정용 친환경 보일러 설치·교체 지원 발표',
        url=('https://www.jeonju.go.kr/wansangu/planweb/board/view.9is?boardUid=ff8080818b5bc5cf018ba8ca7216641f'
             '&contentUid=ff8080818990c349018b041a87fe3960&dataUid=9be517a88a45ae71018da18fb73a5332&page=363&subPath=%2Fwansangu'),
        rate_krw=600_000, announced_units=460,
        window='2024-02-14부터 접수 · 연결된 보도자료의 발표 기준',
        eligibility='전주시 저소득·취약계층 가구의 가정용 친환경 보일러 설치·교체',
    ),
    ('45110', 2025): dict(
        id='jeonju_boiler_20250121', region_name='전북 전주시', published='2025-01-21',
        title='전주시 공고 제2025-160호 · 가정용 친환경 보일러 설치 지원사업',
        url=('https://www.jeonju.go.kr/planweb/board/view.9is?boardUid=9be517a7914528ce01930aa3ddc26cf0'
             '&contentUid=ff8080818990c349018b041a879f395a&dataUid=2dd3f26cf510458d943815f6d6a80fdf&page=658&tmpField14='),
        rate_krw=600_000, announced_units=226,
        window='2025-01-22~2025-12-10',
        eligibility='전주시에 주소를 둔 저소득층·취약계층과 사회복지시설 등',
    ),
})


def notice_for(region, year):
    """Match the municipality and year. The return value is safe to embed in a record."""
    return deepcopy(_NOTICES.get((region,year)))


PROGRAM_CLOSURES = {
    ('26530', 2026): dict(region_name='부산 사상구', published='2025-11-25',
        url='https://www.sasang.go.kr/board/view.do?boardId=BBS_0000001&dataSid=553379&menuCd=DOM_000000104008001000'),
    ('28237', 2026): dict(region_name='인천 부평구', published='2025-09-29',
        url='https://www.icbp.go.kr/main/bbs/bbsMsgDetail.do?bcd=environment&msg_seq=6533&pgno=7'),
}
