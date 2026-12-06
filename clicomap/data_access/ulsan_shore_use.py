"""Published AMP usage in thousand kWh, transcribed without reconciling discrepancies."""

SOURCE = {
    'title': '울산항만공사 · 울산항 육상전원공급설비(AMP) 설치현황',
    'url': 'https://www.upa.or.kr/portal/contents.do?mid=0302040200',
}
YEARS = range(2018,2024)
SITES = {
    '일반부두': (None,182,489,459,483,535),
    '남화물양장': (162,158,165,178,171,286),
    '매암부두': (836,825,858,825,795,727),
    '신항 작업부두': (101,105,86,39,32,15),
    '온산항 예부선정계지': (93,137,209,200,245,189),
    '울산항 공표 합계': (1192,1407,1807,1701,1726,1732),
}
TOTAL = '울산항 공표 합계'


def usage(site, year):
    if year not in YEARS or site not in SITES:
        return None
    published = SITES[site][year-2018]
    if published is None:
        return None
    values = [row[year-2018] for label,row in SITES.items() if label!=TOTAL]
    subtotal = sum(values) if None not in values else None
    discrepancy = subtotal is not None and subtotal!=SITES[TOTAL][year-2018]
    return dict(published_thousand_kwh=published, kwh=published*1000,
                affected=discrepancy and site in (TOTAL,'남화물양장'),
                row_sum_kwh=None if subtotal is None else subtotal*1000,
                published_total_kwh=SITES[TOTAL][year-2018]*1000)
