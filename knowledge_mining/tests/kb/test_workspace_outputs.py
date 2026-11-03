import pytest
from knowledge_mining.mining.kb.services.workspace_outputs import build_outputs, output_specs, output_table
from knowledge_mining.mining.kb.services.workspace_steps import WorkspaceStepsService


def test_outputs_have_independent_columns_and_granularity():
    columns = [dict(column_id='a', name='型号', type='text'), dict(column_id='b', name='设备', type='text')]
    rows = [dict(source_row=i, data={'a': 'P1', 'b': device}) for i, device in enumerate(['A', 'B'], 1)]
    result = build_outputs(columns, rows, {'outputs': [
        {'key': 'spec', 'name': '规格表', 'columns': ['a'], 'deduplicate': True},
        {'key': 'relations', 'name': '配套表', 'columns': ['a', 'b']},
    ]})
    assert [len(o['rows']) for o in result] == [1, 2]
    assert result[0]['rows'][0]['data'] == {'a': 'P1'}
    assert len(rows) == 2 and rows[0]['data']['b'] == 'A'


def test_invalid_output_field_aborts_all_outputs():
    with pytest.raises(ValueError):
        build_outputs([dict(column_id='a', name='A', type='text')], [], {'outputs': [
            {'key': 'a', 'name': 'A'}, {'key': 'b', 'name': 'B', 'columns': ['missing']}]})


def test_output_keys_and_names_are_unique():
    with pytest.raises(ValueError):
        output_specs({'outputs': [{'key': 'a', 'name': 'A'}, {'key': 'a', 'name': 'B'}]})


def test_legacy_single_output_remains_addressable():
    assert output_table({'latest_table_id': 'old'}) == 'old'
    assert output_table({'latest_table_id': 'old'}, 'missing') is None


def test_consumer_tracks_selected_output_not_default():
    parent = dict(step_id='p', parent_step_id=None, input_table_id='source', config={},
                  version=1, executed_version=1, executed_input_id='source', latest_table_id='default',
                  latest_outputs={'main': {'table_id': 'default'}, 'relation': {'table_id': 'relation-v2'}})
    child = dict(step_id='c', parent_step_id='p', input_table_id=None, config={'parent_output_key': 'relation'},
                 version=1, executed_version=1, executed_input_id='relation-v1', latest_table_id='child')
    assert WorkspaceStepsService.states([parent, child])[1]['state'] == 'stale'
