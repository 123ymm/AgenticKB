from copy import deepcopy
import pytest
from knowledge_mining.mining.kb.services.workspace_steps import WorkspaceStepsService
from knowledge_mining.mining.kb.services.workspace_service import WorkspaceInputError


def chain():
    return [
        dict(step_id='a', parent_step_id=None, input_table_id='source', version=1,
             executed_version=1, executed_input_id='source', latest_table_id='out-a'),
        dict(step_id='b', parent_step_id='a', input_table_id=None, version=1,
             executed_version=1, executed_input_id='out-a', latest_table_id='out-b'),
        dict(step_id='c', parent_step_id='b', input_table_id=None, version=1,
             executed_version=1, executed_input_id='out-b', latest_table_id='out-c'),
    ]


def test_config_edit_invalidates_all_descendants_without_destroying_results():
    steps = chain()
    steps[0]['version'] = 2
    before = deepcopy(steps)
    assert [s['state'] for s in WorkspaceStepsService.states(steps)] == ['pending', 'stale', 'stale']
    assert [s['latest_table_id'] for s in steps] == [s['latest_table_id'] for s in before]


def test_replaced_input_snapshot_requires_update():
    steps = chain()
    steps[0]['latest_table_id'] = 'out-a-new'
    assert [s['state'] for s in WorkspaceStepsService.states(steps)] == ['completed', 'stale', 'stale']


def test_failed_parent_marks_downstream_stale():
    steps = chain()
    steps[0].update(last_status='failed', last_version=1)
    assert [s['state'] for s in WorkspaceStepsService.states(steps)] == ['failed', 'stale', 'stale']


def test_cycle_is_rejected():
    steps = chain()
    steps[0]['parent_step_id'] = 'c'
    with pytest.raises(WorkspaceInputError):
        WorkspaceStepsService.states(steps)


def dual_chain():
    steps = chain()
    steps[2].update(operator='join', config={'secondary_step_id': 'a'}, executed_secondary_id='out-a')
    return steps


def test_secondary_snapshot_change_invalidates_result():
    steps = dual_chain()
    steps[2]['parent_step_id'] = None
    steps[2]['input_table_id'] = 'left'
    steps[2]['executed_input_id'] = 'left'
    steps[0]['latest_table_id'] = 'new-right'
    assert WorkspaceStepsService.states(steps)[2]['state'] == 'stale'


def test_secondary_pending_invalidates_result_even_before_new_output():
    steps = dual_chain()
    steps[0]['version'] += 1
    assert WorkspaceStepsService.states(steps)[2]['state'] == 'stale'


def test_secondary_cycle_rejected_in_dependency_order():
    steps = dual_chain()
    steps[0].update(operator='merge', config={'secondary_step_id': 'c'})
    with pytest.raises(WorkspaceInputError, match='循环'):
        WorkspaceStepsService.ordered_steps({s['step_id']: s for s in steps}, 'c')


def test_shared_ancestor_executes_once_before_consumer():
    steps = dual_chain()
    order = WorkspaceStepsService.ordered_steps({s['step_id']: s for s in steps}, 'c')
    assert [s['step_id'] for s in order] == ['a', 'b', 'c']


def test_missing_secondary_dependency_rejected():
    steps = dual_chain()
    steps[2]['config']['secondary_step_id'] = 'outside-workspace'
    with pytest.raises(WorkspaceInputError):
        WorkspaceStepsService.states(steps)


def test_fixed_snapshot_does_not_follow_other_steps():
    steps = dual_chain()
    steps[2].update(parent_step_id=None, input_table_id='left', executed_input_id='left',
                    config={'secondary_table_id': 'out-a'})
    steps[0]['version'] += 1
    assert WorkspaceStepsService.states(steps)[2]['state'] == 'completed'
