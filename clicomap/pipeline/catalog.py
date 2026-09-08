"""Create a separate DuckDB catalog over derived Parquet datasets."""
from .common import PROCESSED


def build_catalog():
    import duckdb
    PROCESSED.mkdir(parents=True, exist_ok=True)
    path = PROCESSED / 'policy_pipeline.duckdb'
    tables = ['pm25_sgg_daily', 'weather_sgg_daily', 'capss_sector_yearly',
              'spatial_edges', 'policy_registry', 'model_panel']
    registered = []
    with duckdb.connect(str(path)) as con:
        for name in tables:
            source = PROCESSED / (name + '.parquet')
            if source.exists():
                quoted_path = source.as_posix().replace("'", "''")
                con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet('{quoted_path}')")
                registered.append(name)
        counts = {name: con.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] for name in registered}
    return {'catalog': str(path), 'rows': counts}
