"""Published seasonal aggregates for one Pyeongchang laying-hen house."""

TITLE = '평창 국립축산과학원 가금연구소 무창 산란계사'
REGION = '51760'
HEADS = 13_500
SOURCE = 'https://pmc.ncbi.nlm.nih.gov/articles/PMC12715440/'
DOI = '10.5187/jast.2024.e95'
SPECIES = ('PM10', 'PM2.5', 'NH3')
CONCENTRATION_UNITS = ('µg/m³', 'µg/m³', 'ppm')
FACTOR_UNIT = 'kg/마리/년'

# Concentration (table 2), reported factor (table 3), and the three cfm
# entries (table 1). Keep the first summer flow token as printed.
SEASONS = {
    '가을': ('2021년 9~11월', (332.1, 47.6, 3.79), (.025, .0039, .208), ('17,733', '17,733', '17,733')),
    '겨울': ('2021년 12월~2022년 2월', (391.6, 50.4, 9.33), (.006, .0011, .167), ('12,666', '7,600', '7,066')),
    '봄': ('2022년 3~5월', (346.4, 62.8, 8.37), (.016, .0027, .490), ('12,666', '12,666', '20,266')),
    '여름': ('2022년 6~7월', (223.7, 37.5, 1.50), (.062, .0103, .666), ('121.600', '121,600', '121,600')),
}
