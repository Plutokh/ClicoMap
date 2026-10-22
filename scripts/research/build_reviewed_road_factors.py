"""Encode visually reviewed CAPSS VII hot-exhaust rows; no guessed coefficients."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/road_expansion/2026-10-22'
PDF=ROOT/'clicomap/data/raw/road_update_2026-10-07/capss_manual_vii.pdf'
SHA='fd84b21d6b0e54408e376ca027948a0355c65546d50a15b46ee0da1e08b7ed37'
URL='https://www.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49'


def build():
    assert hashlib.sha256(PDF.read_bytes()).hexdigest()==SHA
    rows=[]
    def add(vehicle,fuel,pollutant,start,end,formula,page,lo=5,hi=120,li=True,ui=True,tlo=None,thi=None,scale=1):
        rows.append(dict(id=f'capss7-{len(rows)+1:03}',vehicle_type=vehicle,fuel=fuel,pollutant=pollutant,
            model_start=start,model_end=end,speed_min_kmh=lo,speed_max_kmh=hi,speed_min_inclusive=li,
            speed_max_inclusive=ui,temperature_min_c=tlo,temperature_max_c=thi,formula=formula,pm_scale=scale,
            source_page=page,source_sha256=SHA,source_url=URL))
    def power(a,b): return dict(kind='power',a=a,b=b)
    def quad(c0,c1,c2): return dict(kind='quadratic',c0=c0,c1=c1,c2=c2)
    def constant(v): return dict(kind='constant',value=v)
    # Source table 1-2, PDF349. Last '2018 onward' row is bounded to the manual's 2020 inventory.
    gas=[('1900-01','1986-12',power(3.1140,-.2278)),('1987-01','1990-12',power(6.2007,-.6781)),
         ('1991-01','1999-12',power(7.5244,-.7634)),('2000-01','2002-12',power(1.2613,-.3873)),
         ('2003-01','2005-12',power(.1563,-.2671)),('2006-01','2008-12',quad(.0112,.000330,-.0000035)),
         ('2009-01','2011-12',quad(.010404,.00030653,-.0000032511)),('2012-01','2013-12',quad(.010117,.00029809,-.0000031615)),
         ('2014-01','2014-12',quad(.0098301,.00028964,-.0000030719)),('2015-01','2015-12',quad(.0095434,.00028119,-.0000029823)),
         ('2016-01','2016-12',quad(.013699,-.00014999,.00000055718)),('2017-01','2017-12',quad(.013178,-.00014891,.00000057226)),
         ('2018-01','2020-12',quad(.012786,-.00014810,.00000058363))]
    for vehicle,first,low,high in [('passenger_small_mpi','1900-01',.00030,.00075),('passenger_small_gdi','2010-01',.0010,.0025)]:
        for start,end,formula in gas:
            if end>=first: add(vehicle,'gasoline','NOx',max(start,first),end,formula,349)
        add(vehicle,'gasoline','PM2.5',first,'2020-12',constant(low),349,hi=85,ui=False,scale=.92)
        add(vehicle,'gasoline','PM2.5',first,'2020-12',constant(high),349,lo=85,scale=.92)
    # LPG small passenger NOx table 3-2 PDF390; PM split and k=.92 confirmed PDF391 footnote.
    lpg=[('1900-01','1990-12',power(9.3011,-.6781)),('1991-01','1996-12',power(11.287,-.7634)),
         ('1997-01','1999-12',power(7.5371,-.7864)),('2000-01','2005-12',power(4.7108,-.7864)),
         ('2006-01','2007-12',power(1.8419,-.7864)),('2008-01','2008-12',quad(.0055,.0006,-.000004)),
         ('2009-01','2011-12',quad(.0051333,.00056,-.0000037333)),('2012-01','2013-12',quad(.0050013,.00054560,-.0000036373)),
         ('2014-01','2014-12',quad(.0048693,.00053120,-.0000035413)),('2015-01','2015-12',quad(.0047373,.00051680,-.0000034453))]+gas[-3:]
    for start,end,formula in lpg: add('passenger_small','lpg','NOx',start,end,formula,390)
    add('passenger_small','lpg','PM2.5','1900-01','2020-12',constant(.0002),390,hi=85,ui=False,scale=.92)
    add('passenger_small','lpg','PM2.5','1900-01','2020-12',constant(.0005),390,lo=85,scale=.92)
    # Diesel small passenger table 2-2. The 2006-2010 0..10C row has a visible 'L-' artifact;
    # deliberately omit that branch rather than silently repairing the official PDF.
    for start,end in [('1900-01','2004-12'),('2005-01','2005-12'),('2006-01','2010-12')]:
        for a,b,lower,upper in [(32.4104,-.6377,20,None),(24.3491,-.7277,10,20),(12.4051,-.4960,None,0)]:
            add('passenger_small','diesel','NOx',start,end,power(a,b),366,tlo=lower,thi=upper)
        if start!='2006-01': add('passenger_small','diesel','NOx',start,end,power(17.2988,-.5818),366,tlo=0,thi=10)
    for lower,upper,c0 in [(20,None,1.8035),(10,20,1.4773),(None,10,2.0031)]:
        add('passenger_small','diesel','NOx','2011-01','2015-08',quad(c0,-.0324,.0003),366,tlo=lower,thi=upper)
    for lower,upper,a,b in [(20,None,2.7144,-.3437),(10,20,2.7702,-.3869),(None,10,2.7241,-.2743)]:
        add('passenger_small','diesel','NOx','2015-09','2017-12',power(a,b),366,tlo=lower,thi=upper)
    add('passenger_small','diesel','NOx','2018-01','2020-12',dict(kind='exponential',a=.10031,b=-.030196),366)
    # Ambiguous k placement in the pre2005 high-speed PM formula is not encoded.
    add('passenger_small','diesel','PM2.5','1900-01','2004-12',power(.3861,-.5093),366,hi=65,scale=.92)
    for start,end,a,b in [('2005-01','2005-12',.0839,-.3420),('2006-01','2010-12',.0420,-.3420)]:
        add('passenger_small','diesel','PM2.5',start,end,power(a,b),366,scale=.92)
    for start,end in [('2011-01','2015-08'),('2015-09','2020-12')]:
        add('passenger_small','diesel','PM2.5',start,end,power(.0225,-.7264),366,hi=65.4,scale=.92)
        add('passenger_small','diesel','PM2.5',start,end,power(.0009,.0416),366,lo=65.4,li=False,scale=.92)
    bus=[('1900-01','1995-12',41.346,-.3645),('1996-01','2000-09',42.1379,-.3786),
         ('2000-10','2004-08',36.7191,-.3548),('2004-09','2007-12',30.5870,-.3548),
         ('2008-01','2010-09',40.7564,-.4757),('2010-10','2014-12',40.3729,-.5386),('2015-01','2020-12',112.1229,-1.6393)]
    for start,end,a,b in bus: add('bus_large','diesel','NOx',start,end,power(a,b),376)
    for start,end,a,b in [('1900-01','1995-12',5.2158,-.5048),('1996-01','1997-12',2.4911,-.4149),
         ('1998-01','2000-09',1.4432,-.3870),('2000-10','2001-12',.9375,-.3910),('2002-01','2004-08',1.1507,-.4804),
         ('2008-01','2010-09',.2418,-.4727),('2010-10','2014-12',.2125,-.4650),('2015-01','2020-12',.0363,-.4727)]:
        add('bus_large','diesel','PM2.5',start,end,power(a,b),376,scale=.92)
    add('bus_large','diesel','PM2.5','2004-09','2007-12',power(.4657,-.5634),376,hi=80,scale=.92)
    add('bus_large','diesel','PM2.5','2004-09','2007-12',power(.0014,.7970),376,lo=80,li=False,scale=.92)
    for start,end,formula in [('1900-01','2005-12',dict(kind='exponential',a=8.6972,b=-.0130)),
         ('2006-01','2010-06',power(33.1287,-.5966)),('2010-07','2013-12',power(14.9841,-.4592)),
         ('2014-01','2020-12',quad(1.4756,-.041,.0003))]: add('bus_city','cng','NOx',start,end,formula,405)
    add('bus_city','cng','PM2.5','1900-01','2020-12',constant(.0038),405,hi=55,scale=.92)
    add('bus_city','cng','PM2.5','1900-01','2020-12',constant(.0011),405,lo=55,li=False,scale=.92)
    return dict(version=1,source=dict(url=URL,raw_sha256=SHA,method='CAPSS VII',published_on='2025-04-29',
        original_path=PDF.relative_to(ROOT).as_posix(),original_retrieved_on='2026-10-07'),
        application_limits=['열간 배기관 NOx/PM2.5만 포함. 냉간·비배기·재비산·역외 발전 배출 제외',
         '편람은 2020 산정용 설명을 포함. 현재 CAPSS2023와 일치하는 공식 재고 재현이 아닌 방법 전용 조건부 계산',
         '연식 이후 행은 검토 범위 2020-12까지 제한; 2021년 이후 차량 미지원',
         '속도 5~120km/h는 이 구현의 명시적 운용 제한. 원문 전체 실험 유효범위 인증을 뜻하지 않음',
         '온도 경계는 하한 포함·상한 제외로 구현(20도는 에어컨 가동 분기). 실제 에어컨 여부 미관측',
         '경유 소형승용 2006~2010 0~10도 NOx와 2004이전 65km/h초과 PM은 원문 표기 확인 필요로 제외'],
        policy_effect_validated=False,factors=rows)


if __name__=='__main__':
    bundle=build()
    (OUT/'reviewed_factors.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(len(bundle['factors']),'reviewed factor branches')
