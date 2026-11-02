import pytest
from knowledge_mining.mining.kb.services.workspace_operators import extended_transform, sections


COLUMNS = [dict(column_id='a', name='编号', type='text'), dict(column_id='b', name='值', type='text')]
ROWS = [dict(source_row=4, data={'a': '001', 'b': ' 20 '})]


def test_normalize_preserves_code_and_casts_number():
    cols, rows = extended_transform(COLUMNS, ROWS, 'normalize', {'mappings': [
        {'column_id': 'b', 'name': '功率', 'type': 'number'}]})
    assert rows[0]['data'] == {'a': '001', 'b': 20}
    assert cols[1]['name'] == '功率'
    assert ROWS[0]['data']['b'] == ' 20 '


def test_merge_maps_independent_column_ids_and_tracks_source():
    _, rows = extended_transform(COLUMNS, ROWS, 'merge', {'mapping': {'a': 'z'}},
        ([dict(column_id='z', name='代码', type='text')], [dict(source_row=9, data={'z': '002'})]))
    assert rows[1]['data'] == {'a': '002', 'b': None}
    assert rows[1]['_sources'] == [{'side': 'right', 'row': 9}]
    assert len({r['source_row'] for r in rows}) == 2


def test_join_duplicate_matches_keep_unique_result_rows():
    right = [dict(source_row=i, data={'a': '001', 'b': str(i)}) for i in [1, 2]]
    _, rows = extended_transform(COLUMNS, ROWS, 'join', {'left_key': 'a', 'right_key': 'a'}, (COLUMNS, right))
    assert len(rows) == 2
    assert rows[0]['source_row'] != rows[1]['source_row']
    assert rows[0]['_sources'][0]['row'] == 4


def test_sections_ignore_code_headings():
    text = '## 参数\n值\n~~~\n## 伪标题\n~~~\n## 用途\n说明'
    assert [title for title, _ in sections(text, 2)] == ['参数', '用途']


def test_expand_missing_section_is_null():
    _, rows = extended_transform(COLUMNS, [dict(source_row=1, data={'b': '## 参数\n值'})],
        'expand', {'field': 'b', 'headings': ['参数', '用途'], 'level': 2})
    assert list(rows[0]['data'].values())[-2:] == ['值', None]


def test_manual_requires_matching_before_and_evidence():
    change = dict(source_row=4, column_id='b', before='old', value='30', reason='核对', evidence='原文')
    with pytest.raises(ValueError, match='原值已变化'):
        extended_transform(COLUMNS, ROWS, 'manual', {'corrections': [change]})
    change['before'] = ' 20 '
    _, rows = extended_transform(COLUMNS, ROWS, 'manual', {'corrections': [change]})
    assert rows[0]['data']['b'] == '30'
