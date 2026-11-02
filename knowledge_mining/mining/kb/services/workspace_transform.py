"""确定性表格算子：稳定字段 ID 保持不变，每次执行生成新的结果快照。"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json


def transform(columns, rows, operator, config):
    columns, rows = deepcopy(columns), deepcopy(rows)
    ids = {c['column_id'] for c in columns}
    selected = config.get('columns', [])
    if not isinstance(selected, list) or any(not isinstance(k, str) for k in selected):
        raise ValueError('字段列表格式错误')
    if operator in {'select', 'deduplicate'}:
        if not selected or not set(selected) <= ids:
            raise ValueError('请选择有效字段')
    if operator == 'select':
        columns = [c for c in columns if c['column_id'] in selected]
        for row in rows:
            row['data'] = {k: v for k, v in row['data'].items() if k in selected}
    elif operator == 'rename':
        names = config.get('names', {})
        if not isinstance(names, dict):
            raise ValueError('字段改名配置格式错误')
        if not set(names) <= ids:
            raise ValueError('字段不存在')
        for col in columns:
            col['name'] = str(names.get(col['column_id'], col['name'])).strip()
        labels = [c['name'] for c in columns]
        if any(not n or len(n) > 200 for n in labels) or len(set(labels)) != len(labels):
            raise ValueError('字段名称不能为空、重复或超过 200 字')
    elif operator == 'deduplicate':
        seen, result = set(), []
        for row in rows:
            key = json.dumps([row['data'].get(k) for k in selected], sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                result.append(row)
        rows = result
    elif operator == 'filter':
        field, condition, value = config.get('field'), config.get('condition'), config.get('value', '')
        if not isinstance(field, str) or field not in ids or condition not in {'eq', 'contains', 'empty', 'not_empty', 'gt', 'gte', 'lt', 'lte'}:
            raise ValueError('筛选字段或条件无效')
        numeric = condition in {'gt', 'gte', 'lt', 'lte'}
        if numeric:
            try:
                threshold = Decimal(str(value))
                if not threshold.is_finite(): raise InvalidOperation
            except InvalidOperation:
                raise ValueError('请输入有效筛选数值') from None
        def matches(row):
            actual = row['data'].get(field)
            empty = actual is None or actual == ''
            if condition == 'empty': return empty
            if condition == 'not_empty': return not empty
            if numeric:
                try:
                    number = Decimal(str(actual))
                    if not number.is_finite(): return False
                except InvalidOperation:
                    return False
                return {'gt': number > threshold, 'gte': number >= threshold,
                        'lt': number < threshold, 'lte': number <= threshold}[condition]
            if condition == 'eq': return str(actual) == str(value) if not empty else value == ''
            return not empty and str(value) in str(actual)
        rows = [row for row in rows if matches(row)]
    else:
        from .workspace_operators import extended_transform
        return extended_transform(columns, rows, operator, config)
    return columns, rows
