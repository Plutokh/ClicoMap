"""Prepare a compact download without loading the uncompressed daily ledger."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from clicomap.planning.daily_export import export_daily_csv
from clicomap.planning.documents import dumps


def daily_download(calculation, inputs, names, paths, progress=None):
    """Use a unique temporary job folder and return only the compressed artifact."""
    parent = paths.output_path('daily-downloads')
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='job-', dir=parent) as temporary:
        job = Path(temporary)
        csv_path = job / 'clicomap-daily.csv'
        result = export_daily_csv(calculation, inputs, csv_path, names, progress)
        archive = job / 'clicomap-daily.zip'
        metadata = {key: calculation[key] for key in
                    ('input', 'input_hash', 'versions', 'calculated_at', 'conditions', 'sign')}
        for key in ('decision_evidence', 'decision_evidence_hash', 'road_analysis', 'road_analysis_hash',
                    'decision_review_result', 'decision_review_hash'):
            if key in calculation:
                metadata[key] = calculation[key]
        metadata.update(row_count=result['row_count'], mass_unit='t', rate_unit='t/year equivalent',
                        csv='clicomap-daily.csv', missing='empty cells; not zero')
        with ZipFile(archive, 'w', compression=ZIP_DEFLATED, compresslevel=6) as bundle:
            bundle.write(csv_path, csv_path.name)
            bundle.writestr('calculation.json', dumps(metadata).encode('utf-8'))
        return {'data': archive.read_bytes(), 'row_count': result['row_count'],
                'input_hash': result['input_hash']}
