"""Compatibility imports. New code should use planning/ and reporting/ directly."""
from clicomap.planning.contracts import SCHEMA_VERSION, PLAN_KEYS, RESEARCH_PERIOD
from clicomap.planning.drafts import new_draft, document_mode, evaluation_window, period_label, active_reference
from clicomap.planning.validation import validate_draft
from clicomap.planning.documents import fingerprint, dumps, now, make_document, parse_document, snapshot, is_stale
from clicomap.planning.migrations import migrate_v3
from clicomap.planning.comparison import research_comparisons
from clicomap.reporting.project_report import report_html
