"""The original imported file survives editing, saving and reopening a project."""
import base64
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from clicomap.planning.documents import (document_for_save, dumps, make_document,
                                        migration_source_bytes, parse_document)
from clicomap.planning.drafts import new_draft
from clicomap.planning.state import update_draft


def archived():
    original = make_document(new_draft('emissions', '11110'))
    original['schema_version'] = 4
    raw = ('\ufeff' + json.dumps(original, ensure_ascii=False) + '\r\n').encode('utf-8')
    document = make_document(new_draft('emissions', '11110', project_kind='long_term'))
    document['migration_source'] = dict(raw_base64=base64.b64encode(raw).decode('ascii'),
                                      sha256=sha256(raw).hexdigest(), schema_version=4)
    return document, raw


def test_archive_survives_edit_save_reopen_exactly():
    document, raw = archived()
    before = deepcopy(document)
    changed = deepcopy(document['draft'])
    changed['name'] = '이관 후 수정'
    saved = document_for_save(update_draft(document, changed))
    reopened, _ = parse_document(dumps(saved), ['11110'], [])
    assert migration_source_bytes(reopened) == raw
    assert reopened['draft']['name'] == '이관 후 수정'
    assert document == before
    reopened['migration_source']['sha256'] = 'tampered'
    assert document['migration_source']['sha256'] == sha256(raw).hexdigest()


@pytest.mark.parametrize('field,value', [('sha256', '0' * 64), ('raw_base64', '!!!!'),
                                        ('schema_version', 3), ('schema_version', True)])
def test_invalid_archive_rejected_on_open_and_save(field, value):
    document, _ = archived()
    document['migration_source'][field] = value
    with pytest.raises(ValueError, match='원본'):
        parse_document(dumps(document), ['11110'], [])
    with pytest.raises(ValueError, match='원본'):
        document_for_save(document)


def test_non_migrated_document_has_no_archive_and_size_counts_bytes():
    document = make_document(new_draft('emissions', '11110'))
    assert migration_source_bytes(document) is None
    assert 'migration_source' not in document_for_save(document)
    with pytest.raises(ValueError, match='8MB'):
        parse_document('한' * 2_666_667, ['11110'], [])
