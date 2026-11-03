"""W04 扩展算子：字段标准化、多表加工、Markdown 章节与人工修正。"""
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import math
import re


def cast(value, kind):
    if value is None or value == '': return None
    if kind == 'text': return str(value)
    if kind == 'number':
        try:
            number = Decimal(str(value))
            if not number.is_finite(): raise ValueError('数值必须有限')
            if abs(number) > Decimal('1e100'): raise ValueError('数值超出支持范围')
            converted = int(number) if number == number.to_integral_value() else float(number)
            if isinstance(converted, float) and not math.isfinite(converted): raise ValueError('数值超出支持范围')
            return converted
        except InvalidOperation: raise ValueError('无法转换为数值') from None
    if kind == 'date': return date.fromisoformat(str(value)).isoformat()
    if kind == 'bool':
        if str(value).lower() in {'true', '1', '是'}: return True
        if str(value).lower() in {'false', '0', '否'}: return False
        raise ValueError('无法转换为布尔值')
    raise ValueError('不支持的字段类型')


def sections(text, level):
    """按 Markdown 标题拆分，忽略围栏代码块中的伪标题。"""
    result, title, content, fence = [], '正文', [], None
    for line in str(text or '').splitlines():
        match = re.match(r'^\s*(`{3,}|~{3,})', line)
        if match:
            marker = match.group(1)[0]
            fence = None if fence == marker else marker if fence is None else fence
        heading = re.match(r'^(#{1,6})\s+(.+?)\s*#*$', line) if fence is None else None
        if heading and len(heading.group(1)) <= level:
            if content or title != '正文': result.append((title, '\n'.join(content).strip()))
            title, content = heading.group(2), []
        else: content.append(line)
    if content or title != '正文': result.append((title, '\n'.join(content).strip()))
    return result


def extended_transform(columns, rows, operator, config, secondary=None):
    columns, rows = deepcopy(columns), deepcopy(rows)
    ids = {c['column_id'] for c in columns}
    def field(key='field'):
        value = config.get(key)
        if value not in ids: raise ValueError('请选择有效字段')
        return value
    def add_column(name, kind='text'):
        if not name or name in {c['name'] for c in columns}: raise ValueError('新增字段名称为空或重复')
        index = len(columns) + 1
        while f'x{index}' in ids: index += 1
        cid = f'x{index}'; ids.add(cid)
        columns.append(dict(column_id=cid, name=name, type=kind))
        return cid
    if operator == 'normalize':
        mappings = config.get('mappings', [])
        if not mappings: raise ValueError('请配置字段映射')
        for item in mappings:
            cid = item['column_id']
            col = next((c for c in columns if c['column_id'] == cid), None)
            if not col: raise ValueError('映射字段不存在')
            col['name'], col['type'] = item['name'].strip(), item['type']
            for row in rows:
                value = row['data'].get(cid)
                if isinstance(value, str) and item.get('trim', True): value = value.strip()
                row['data'][cid] = cast(value, col['type'])
    elif operator in {'merge', 'join'}:
        if not secondary: raise ValueError('请选择第二张输入表')
        right_cols, right_rows = secondary
        right_ids = {c['column_id'] for c in right_cols}
        if operator == 'merge':
            mapping = config.get('mapping', {})
            if set(mapping) - ids or set(mapping.values()) - right_ids: raise ValueError('合并字段映射无效')
            for row in right_rows:
                rows.append(dict(source_row=row['source_row'], _sources=[{'side': 'right', 'row': row['source_row']}], data={
                    c['column_id']: cast(row['data'].get(mapping.get(c['column_id'])), c['type']) for c in columns
                }))
        else:
            left_key, right_key = field('left_key'), config.get('right_key')
            if right_key not in right_ids: raise ValueError('右表关联字段不存在')
            mode = config.get('mode', 'left')
            if mode not in {'left', 'inner'}: raise ValueError('请选择左关联或内关联')
            out_ids = {c['column_id']: add_column('右表_' + c['name'], c['type']) for c in right_cols}
            def key(value):
                if value is None or value == '': return None
                return json.dumps(value, sort_keys=True, ensure_ascii=False)
            index = {}
            for right in right_rows:
                k = key(right['data'].get(right_key))
                if k is not None: index.setdefault(k, []).append(right)
            output = []
            for row in rows:
                matches = index.get(key(row['data'].get(left_key)), [])
                for right in matches or ([None] if mode == 'left' else []):
                    data = {**row['data'], **{out: right['data'].get(cid) if right else None for cid, out in out_ids.items()}}
                    output.append(dict(source_row=row['source_row'], data=data, _sources=[
                        {'side': 'left', 'row': row['source_row']},
                        *([{'side': 'right', 'row': right['source_row']}] if right else [])]))
                    if len(output) > 10000: raise ValueError('关联结果超过 10000 行，请检查重复关联键')
            rows = output
    elif operator in {'sections', 'expand'}:
        cid = field()
        level = int(config.get('level', 2))
        if not 1 <= level <= 6: raise ValueError('标题级别必须为 1 至 6')
        if operator == 'sections':
            title_id, text_id = add_column('章节标题'), add_column('章节正文')
            rows = [dict(source_row=row['source_row'], data={**row['data'], title_id: title, text_id: body})
                    for row in rows for title, body in sections(row['data'].get(cid), level)]
        else:
            names = config.get('headings', [])
            if not names: raise ValueError('请指定要展开的章节标题')
            outputs = {name: add_column(name) for name in names}
            for row in rows:
                parts = sections(row['data'].get(cid), level)
                for name, output in outputs.items():
                    values = [body for title, body in parts if title == name]
                    row['data'][output] = '\n\n'.join(values) if values else None
    elif operator == 'manual':
        corrections = config.get('corrections', [])
        if not corrections: raise ValueError('请填写修正记录')
        from .workspace_manual import correction_row
        for change in corrections:
            row, cid = correction_row(rows, change, config.get('_input_table_id')), change.get('column_id')
            if row is None or cid not in ids: raise ValueError('修正目标行或字段不存在')
            if not str(change.get('reason', '')).strip() or not str(change.get('evidence', '')).strip():
                raise ValueError('人工修正必须填写原因和依据')
            if 'before' not in change or row['data'].get(cid) != change['before']:
                raise ValueError('人工修正冲突：原值已变化，请重新核对修正记录；旧人工结果仍然保留')
            kind = next(c['type'] for c in columns if c['column_id'] == cid)
            row['data'][cid] = cast(change.get('value'), kind)
            row.setdefault('_manual_changes', []).append({**change, 'source_row': row['source_row'],
                'after': row['data'][cid]})
    else: raise ValueError('不支持的加工动作')
    names = [c['name'] for c in columns]
    if any(not n or len(n) > 200 for n in names) or len(set(names)) != len(names):
        raise ValueError('字段名称为空、重复或超过 200 字')
    if len(columns) > 200 or len(rows) > 10000: raise ValueError('结果超过 200 列或 10000 行')
    # 拆分、关联可能一对多，重新生成唯一行序号，原始行来源进入数据之外的处理配置链。
    if operator in {'merge', 'join', 'sections'}:
        for i, row in enumerate(rows):
            row.setdefault('_sources', [{'side': 'left', 'row': row['source_row']}])
            row['source_row'] = i + 1
    return columns, rows
