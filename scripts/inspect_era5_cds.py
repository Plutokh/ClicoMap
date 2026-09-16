"""Read-only inspection of a CDS NetCDF ZIP; never extracts archive paths.

Usage: python scripts/inspect_era5_cds.py path/to/download.zip
Prints raw metadata and value ranges. This is not a KST/SGG converter or a
scientific validation of ERA5, and does not mark data as training-ready.
"""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
from netCDF4 import Dataset, num2date


def inspect(path):
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    report = {'file': str(path.resolve()), 'bytes': path.stat().st_size,
              'sha256': digest,
              'training_ready': False, 'members': []}
    with zipfile.ZipFile(path) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > 100 or sum(entry.file_size for entry in entries) > 512 * 1024**2:
            raise ValueError('This small-sample inspector accepts at most 100 members / 512 MiB uncompressed')
        corrupt = archive.testzip()
        if corrupt is not None:
            raise ValueError(f'ZIP checksum failed: {corrupt}')
        report['zip_crc_ok'] = True
        for entry in entries:
            member = {'name': entry.filename, 'bytes': entry.file_size}
            report['members'].append(member)
            if not entry.filename.lower().endswith('.nc'):
                member['status'] = 'not_netcdf_not_interpreted'
                continue
            with Dataset('inmemory', mode='r', memory=archive.read(entry)) as dataset:
                member['dimensions'] = {name: len(dim) for name, dim in dataset.dimensions.items()}
                member['variables'] = {}
                for name, var in dataset.variables.items():
                    info = {'dimensions': list(var.dimensions), 'shape': list(var.shape),
                            'dtype': str(var.dtype), 'units': str(getattr(var, 'units', '')),
                            'long_name': str(getattr(var, 'long_name', ''))}
                    member['variables'][name] = info
                    if np.issubdtype(np.dtype(var.dtype), np.number):
                        values = np.ma.masked_invalid(var[:])
                        info['missing_or_nonfinite'] = int(values.size - values.count())
                        info['min'] = float(values.min()) if values.count() else None
                        info['max'] = float(values.max()) if values.count() else None
                        if ' since ' in info['units'] and values.count():
                            endpoints = num2date([values.min(), values.max()], info['units'],
                                                 calendar=getattr(var, 'calendar', 'standard'))
                            info['start'] = str(endpoints[0])
                            info['end'] = str(endpoints[1])
                            if values.ndim == 1:
                                info['unique_values'] = int(len(np.unique(values.compressed())))
                                info['step_values'] = np.unique(np.diff(values.compressed())).tolist()
                    else:
                        info['status'] = 'nonnumeric_coordinate'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip_file', type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.zip_file), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
