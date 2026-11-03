"""工作区快照不是额外的原文授权：读取、加工、历史及交付均检查来源权限。"""
from .workspace_service import WorkspaceInputError


class SourceUnavailable(WorkspaceInputError):
    def __init__(self):
        super().__init__('来源不存在或当前无权访问，已限制读取和加工')


async def assert_source_access(tx, user, workspace_id, table_id, checked=None, visiting=None):
    checked = checked if checked is not None else set()
    visiting = visiting if visiting is not None else set()
    if table_id in checked:
        return
    if not table_id or table_id in visiting or len(visiting) >= 100:
        raise SourceUnavailable()
    visiting.add(table_id)
    table = await tx.get_table(workspace_id, table_id)
    if not table:
        raise SourceUnavailable()
    ref = table.get('source_ref') or {}
    processing = ref.get('processing') or {}
    if processing:
        await assert_source_access(tx, user, workspace_id, processing.get('parent_table_id'), checked, visiting)
        secondary = processing.get('secondary_table_id') or processing.get('config', {}).get('secondary_table_id')
        if secondary:
            await assert_source_access(tx, user, workspace_id, secondary, checked, visiting)
    elif table.get('source_kind') == 'kb':
        if not await tx.kb_source_readable(user['id'], ref.get('kb_id'), ref.get('document_ids') or []):
            raise SourceUnavailable()
    visiting.remove(table_id)
    checked.add(table_id)


async def assert_step_sources(tx, user, workspace_id, steps, checked=None):
    """检查配置中可含人工依据的来源，不只检查当前输出。"""
    checked = checked if checked is not None else set()
    for step in steps:
        refs = [step.get('input_table_id'), step.get('latest_table_id'),
                step.get('config', {}).get('secondary_table_id')]
        for table_id in refs:
            if table_id:
                await assert_source_access(tx, user, workspace_id, table_id, checked)
