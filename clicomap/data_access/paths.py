"""Explicit product input/output roots; existing research paths stay unchanged."""
from dataclasses import dataclass
import os
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class DataPaths:
    data_root: Path
    output_root: Path

    def __post_init__(self):
        object.__setattr__(self, 'data_root', Path(self.data_root).expanduser().resolve())
        object.__setattr__(self, 'output_root', Path(self.output_root).expanduser().resolve())
        if self.output_root.is_relative_to(self.data_root):
            raise ValueError('출력 폴더는 입력 자료 폴더 밖에 지정해 주세요.')

    @classmethod
    def from_environment(cls):
        """Read at call time so separately configured worktrees remain isolated."""
        return cls(Path(os.environ.get('CLICOMAP_DATA_ROOT') or REPOSITORY / 'clicomap/data'),
                   Path(os.environ.get('CLICOMAP_OUTPUT_ROOT') or REPOSITORY / 'tmp/planning'))

    @property
    def processed(self):
        return self.data_root / 'processed'

    @property
    def boundary(self):
        return self.data_root / 'static/sgg.geojson'

    @property
    def curve(self):
        return self.processed / 'lassocmaq_pilot_v2/response_bundle.json'

    @property
    def policy_targets(self):
        if self.data_root == (REPOSITORY / 'clicomap/data').resolve():
            return REPOSITORY / 'data/policy_targets/2026-10-15/regional_context.json'
        return self.processed / 'policy_targets/regional_context.json'

    @property
    def capss_correction(self):
        if self.data_root == (REPOSITORY / 'clicomap/data').resolve():
            return REPOSITORY / 'data/capss_inventory/2026-10-27/inventory_2020.json'
        return self.processed / 'capss_inventory_2020.json'

    @property
    def integrated_inventory(self):
        if self.data_root == (REPOSITORY / 'clicomap/data').resolve():
            return REPOSITORY / 'data/integrated_inventory/2026-10-27/inventory_2023_9.json'
        return self.processed / 'integrated_inventory_2023_9.json'

    def output_path(self, relative):
        """Resolve an output inside this job's root without creating or writing it."""
        relative = Path(relative)
        target = (self.output_root / relative).resolve()
        if relative.is_absolute() or target == self.output_root or not target.is_relative_to(self.output_root):
            raise ValueError('출력 파일은 작업별 출력 폴더 안에 있어야 합니다.')
        if target.is_relative_to(self.data_root):
            raise ValueError('입력 자료를 출력으로 덮어쓸 수 없습니다.')
        return target
