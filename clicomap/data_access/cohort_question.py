"""Current producer revision for optional vehicle-question coverage records."""
from .paths import REPOSITORY
from .replay_predictions import code_digest
from clicomap.planning.cohort_question import CODE


def source_version():
    return dict(contract_version=1,code_sha256={name:code_digest(REPOSITORY/name) for name in CODE})
