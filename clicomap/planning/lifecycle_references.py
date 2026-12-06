"""Published assumptions used by equipment lifecycle calculations."""

PPS_SOURCE = 'https://www.law.go.kr/LSW/flDownload.do?flSeq=147336025'
PPS_TITLE = '조달청 내용연수 고시 제2024-30호(2025-01-01 시행)'
PPS_ASSETS = {
    '25101963': ('노면청소차', 8),
    '25101520': ('전기버스', 9),
    '40161503': ('집진기', 10),
    '40161602': ('공기청정기', 7),
    '40102003': ('전기보일러', 13),
    '40102004': ('천연가스동력보일러', 9),
}
DISCOUNT = {
    'title': '예비타당성조사 수행 총괄지침 제50조(2026-05-29 시행)',
    'url': 'https://www.law.go.kr/LSW/admRulLsInfoP.do?admRulSeq=2100000280172',
    'percent': 4.5,
}
