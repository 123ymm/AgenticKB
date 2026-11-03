"""人工修正的身份核对：行号只用于首次选择，更新资料后必须核对同一条记录。"""
from copy import deepcopy
from datetime import datetime, timezone


def prepare_corrections(config, columns, rows, table_id, user_id):
    config = deepcopy(config)
    ids = {c['column_id'] for c in columns}
    corrections = config.get('corrections') or []
    if not corrections or len(corrections) > 100:
        raise ValueError('每次请提交 1 至 100 处人工修正')
    for change in corrections:
        row = next((r for r in rows if str(r['source_row']) == str(change.get('source_row'))), None)
        cid = change.get('column_id')
        if row is None or cid not in ids:
            raise ValueError('修正目标行或字段不存在')
        if row['data'].get(cid) != change.get('before'):
            raise ValueError('原值已变化，请刷新后重新核对')
        fields = change.get('identity_fields') or sorted(ids - {cid})
        if not isinstance(fields, list) or set(fields) - ids or cid in fields:
            raise ValueError('记录识别字段必须存在，且不能包含正在修改的字段')
        identity = {f: row['data'].get(f) for f in fields}
        if identity and sum(all(r['data'].get(f) == v for f, v in identity.items()) for r in rows) != 1:
            raise ValueError('记录识别字段不唯一，请选择业务编号等唯一字段')
        # 以下身份信息只由服务端生成，不能采用客户端传入的旧身份或修改人。
        change.update(identity=identity, base_table_id=table_id, changed_by=user_id,
                      changed_at=datetime.now(timezone.utc).isoformat())
    return config


def correction_row(rows, change, input_table_id):
    identity = change.get('identity')
    if identity:
        matches = [r for r in rows if all(f in r['data'] and r['data'][f] == v for f, v in identity.items())]
        if len(matches) != 1:
            raise ValueError('人工修正冲突：原记录已变化、缺失或不唯一，请核对新资料后重新保存修正')
        return matches[0]
    if change.get('base_table_id') and input_table_id != change['base_table_id']:
        raise ValueError('人工修正冲突：缺少稳定的记录识别字段，不能将旧行号应用到新资料')
    return next((r for r in rows if str(r['source_row']) == str(change.get('source_row'))), None)
