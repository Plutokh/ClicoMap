"""VOC content readings from publicly posted Korean test reports."""

METHOD = '국립환경과학원고시 제2023-36호'
LAB = '한국화학융합시험연구원(KTR)'
PAINT_REFERENCES = {
    'monotan-plus': {
        'name': '모노탄1액형노출방수재플러스', 'content_g_l': 30,
        'report': 'TAK-2024-047080', 'date': '2024-04-12',
        'url': 'https://www.kccworld.co.kr/techdoc/d02/cvt/D02F202404150538376.pdf',
        'preparation': '성적서에 최대희석비 별도 기재 없음',
    },
    'sup-shingle': {
        'name': '숲으로슁글방수재', 'content_g_l': 23,
        'report': 'TAK-2024-052375', 'date': '2024-04-25',
        'url': 'https://www.kccworld.co.kr/techdoc/d02/cvt/D02F202404260572427.pdf',
        'preparation': '성적서 최대희석비 10(증류수)',
    },
    'sup-interior-putty': {
        'name': '숲으로퍼티(내부용)', 'content_g_l': 27,
        'report': 'TAK-2024-059064', 'date': '2024-05-08',
        'url': 'https://www.kccworld.co.kr/techdoc/d02/cvt/D02F202405080607171.pdf',
        'preparation': '성적서에 최대희석비 별도 기재 없음',
    },
    'natural-dew-precoat': {
        'name': '내츄럴듀프리코트수성결로보완용도료', 'content_g_l': 23,
        'report': 'TAK-2024-000462', 'date': '2024-02-29',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2024-000462.pdf',
        'preparation': '성적서에 함유량의 최대희석비 별도 기재 없음',
    },
    'natural-interior-putty': {
        'name': '내츄럴퍼티(내부용)', 'content_g_l': 27,
        'report': 'TAK-2025-060895', 'date': '2025-05-27',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2025-060895-0048-2025052714551420010027MAIL.pdf',
        'preparation': '수성 내부용 퍼티 시료 · 함유량의 최대희석비 별도 기재 없음',
    },
    'dhdc-1800bg': {
        'name': 'DHDC-1800BG', 'content_g_l': 486,
        'report': 'TAK-2024-180227', 'date': '2025-01-22',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2024-180227-0048-2025012217052920230074MAIL.pdf',
        'preparation': '액상 주제:분말 1:1.8 질량비',
    },
    'dhdc-5000hb': {
        'name': 'DHDC-5000HB', 'content_g_l': 258,
        'report': 'TAK-2024-032714', 'date': '2024-03-12',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2024-032714.pdf',
        'preparation': '주제:경화제 10:1 질량비',
    },
    'dhdc-1650p': {
        'name': 'DHDC-1650P', 'content_g_l': 627,
        'report': 'TAK-2025-041585', 'date': '2025-04-23',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2025-041585-0048-2025042314314720010027MAIL.pdf',
        'preparation': '주제:경화제 3:1 질량비',
    },
    'waterborne-anytan-bg': {
        'name': '수용성애니탄BG', 'content_g_l': 45,
        'report': 'TAK-2024-025115', 'date': '2024-04-05',
        'url': 'https://office.noroo.co.kr/office/standard/file/TAK-2024-025115.pdf',
        'preparation': '성적서 2쪽에 주제:경화제 5.5:1 질량비 기재',
    },
}
