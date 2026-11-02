import pytest
from knowledge_mining.mining.kb.services.workspace_delivery import prepare_delivery
from knowledge_mining.mining.kb.services.workspace_service import WorkspaceInputError


def test_delivery_maps_column_ids_to_names_and_preserves_values():
    source = {'schema_json': [
        {'column_id': 'c1', 'name': '型号', 'type': 'text'},
        {'column_id': 'c2', 'name': '功率', 'type': 'number'},
    ]}
    rows = [{'source_row': 12, 'data': {'c1': '001', 'c2': 2000}}]
    columns, result = prepare_delivery(source, rows)
    assert columns[1]['type'] == 'float'
    assert result == [{'source_row': 12, 'data': {'型号': '001', '功率': 2000}}]
    assert rows[0]['data']['c1'] == '001'
    assert source['schema_json'][1]['type'] == 'number'


def test_delivery_rejects_duplicate_names_after_trimming():
    source = {'schema_json': [
        {'column_id': 'a', 'name': ' 型号 ', 'type': 'text'},
        {'column_id': 'b', 'name': '型号', 'type': 'text'},
    ]}
    with pytest.raises(WorkspaceInputError):
        prepare_delivery(source, [])
