"""Compare planned and delayed burner effects on the same calendar window."""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from math import fsum

import pandas as pd


UNIFORM = '모든 공장에 같은 개월 수 지연 적용'
INDIVIDUAL = '공장별 변경 효과 시작일을 입력'


def _months(start,end):
    cursor = start.replace(day=1)
    while cursor<=end:
        last = cursor.replace(day=monthrange(cursor.year,cursor.month)[1])
        yield max(start,cursor),min(end,last)
        cursor = last+timedelta(days=1)


def _days(start,end,activation):
    return max(0,(end-max(start,activation)).days+1)


def _timeline(site,count,start,end,planned,delayed):
    months = []
    for first,last in _months(start,end):
        planned_days,delayed_days = (_days(first,last,day) for day in (planned,delayed))
        load = site['overrides'].get(str(first.month),site['load'])
        if planned_days and (load is None or load=='lower_pending'):
            key = f"site_{site['site']}_m{first.month}" if load=='lower_pending' else f"site_{site['site']}_load"
            prompt = (f"{site['site']}번 공장의 {first.month}월 최종 가동률은 몇 %인가요?" if load=='lower_pending' else
                      f"{site['site']}번 공장의 평소 가동률을 알려주세요. 월마다 다르면 해당 월의 가동률도 적어 주세요.")
            return None,([key],prompt)
        fraction = Decimal(str(load))/100 if load is not None and load!='lower_pending' else Decimal(0)
        before,after = (float(24*days*fraction) for days in (planned_days,delayed_days))
        months.append(dict(month=f'{first.year:04d}-{first.month:02d}',load=load,planned_days=planned_days,
                           delayed_days=delayed_days,planned_hours=before,delayed_hours=after))
    return dict(site=site['site'],units=count,planned=planned.isoformat(),delayed=delayed.isoformat(),months=months,
                planned_hours=fsum(row['planned_hours'] for row in months),delayed_hours=fsum(row['delayed_hours'] for row in months)),None


def assess(fields,sites,allocation):
    missing_dates = [key for key in ('schedule_start','schedule_end') if key not in fields]
    if missing_dates:
        labels = {'schedule_start':'시작일','schedule_end':'종료일'}
        return None,(missing_dates,'효과 비교의 '+'과 '.join(labels[key] for key in missing_dates)+
                     '을 알려주세요. 예를 들어 평가기간 2026년 12월부터 2027년 2월까지입니다.')
    start,end = (date.fromisoformat(fields[key]) for key in ('schedule_start','schedule_end'))
    if not 1990<=start.year<=2100 or not 0<=(end-start).days<1096:
        raise ValueError('평가 시작일과 종료일을 실제 날짜로, 최대 3년 범위에서 알려주세요.')
    months = fields.get('schedule_delay_months')
    if months is not None and (type(months) is not int or not 0<=months<=36):
        raise ValueError('설치 지연을 0–36개월 정수로 알려주세요.')
    rule = fields.get('schedule_delay_rule')
    if rule=='pending' and fields.get('site_count')==1:
        rule = 'uniform'
    if rule=='pending':
        return None,(['schedule_delay_rule'],'모든 공장의 효과 시작일을 같은 개월 수만큼 옮길까요? 공장별 지연이 다르면 변경 효과 시작일을 각각 입력할 수 있습니다.')
    if not fields.get('pollutants'):
        return None,(['pollutants'],'바로 비교할 직접 배출물질을 알려주세요. 예를 들어 NOx입니다.')
    if 'site_count' not in fields:
        return None,(['site_count'],'함께 비교할 공장 수를 알려주세요. 예를 들어 3곳입니다.')

    prior = {row['site']:row['count'] for row in allocation['rows']} if allocation else {}
    quantities = {row['site']:fields.get(f"site_{row['site']}_scheduled",prior.get(row['site'],0) if allocation else None)
                  for row in sites}
    if absent:=next((index for index,value in quantities.items() if value is None),None):
        return None,([f'site_{absent}_scheduled'],f'{absent}번 공장은 양쪽 시나리오에서 버너 몇 기를 교체하나요? 교체가 없으면 0기로 입력할 수 있습니다.')
    for site in sites:
        units = quantities[site['site']]
        if type(units) is not int or not 0<=units<=10**6 or site['capacity'] is not None and units>site['capacity']:
            raise ValueError(f"{site['site']}번 공장의 교체 수량을 0 이상의 정수와 교체 가능 수량 범위로 확인해 주세요.")

    rows = []
    for site in sites:
        index = site['site']
        count = quantities[index]
        if not count:
            continue
        prefix = f'site_{index}_'
        planned_text = fields.get(prefix+'planned',fields.get('common_planned'))
        if planned_text is None:
            return None,([prefix+'planned'],f'{index}번 공장의 예정 효과 시작일을 알려주세요. 교체 후 저감이 처음 적용되는 날짜입니다.')
        planned = date.fromisoformat(planned_text)
        changed = fields.get(prefix+'delayed')
        if changed is None and (rule!='uniform' or months is None):
            return None,([prefix+'delayed'],f'{index}번 공장의 변경 효과 시작일을 알려주세요. 모든 공장이 같은 지연이면 개월 수도 지정할 수 있습니다.')
        delayed = date.fromisoformat(changed) if changed else (pd.Timestamp(planned)+pd.DateOffset(months=months)).date()
        if delayed<planned:
            raise ValueError(f'{index}번 공장의 변경 효과 시작일이 예정일보다 빠릅니다. 지연 비교의 날짜를 확인해 주세요.')
        row,missing = _timeline(site,count,start,end,planned,delayed)
        if missing:
            return None,missing
        revision = (fields.get('schedule_from_allocation') or {}).get('revision')
        row['quantity_basis'] = ('사용자 지정 수량' if prefix+'scheduled' in fields else
                                 f'계산 기록 #{revision}의 시비 배정 수량')
        row['delay_basis'] = '변경일 입력' if changed else f'공통 {months}개월 지연'
        rows.append(row)

    effects,missing = {},None
    for species in fields['pollutants']:
        terms = []
        for row in rows:
            if row['planned_hours']==0:
                continue
            key = f"site_{row['site']}_rate_{species}"
            if key not in fields:
                missing = missing or ([key],f"{row['site']}번 공장 버너 1기의 정격 {species} 배출률 차이(교체 전 − 후)를 kg/h로 알려주세요.")
                break
            rate = fields[key]
            planned_kg = row['units']*row['planned_hours']*rate
            delayed_kg = row['units']*row['delayed_hours']*rate
            terms.append(dict(site=row['site'],units=row['units'],rate=rate,planned_hours=row['planned_hours'],
                              delayed_hours=row['delayed_hours'],planned_kg=planned_kg,delayed_kg=delayed_kg))
        else:
            before = fsum(term['planned_kg'] for term in terms)
            after = fsum(term['delayed_kg'] for term in terms)
            effects[species] = dict(planned=before,delayed=after,difference=before-after,sites=terms)
    return dict(start=start.isoformat(),end=end.isoformat(),sites=rows,effects=effects),missing
