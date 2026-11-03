"""命名输出端口：每份结果可选择字段并独立去重，端口 ID 在改名时保持稳定。"""
from .workspace_transform import transform


def output_specs(config):
    specs = config.get('outputs') or [{'key': 'main', 'name': '结果表'}]
    if not isinstance(specs, list) or not 1 <= len(specs) <= 8:
        raise ValueError('每个步骤须有 1 至 8 个输出')
    keys, names = set(), set()
    for spec in specs:
        if not isinstance(spec, dict): raise ValueError('输出配置格式错误')
        key, name = spec.get('key'), spec.get('name')
        if not isinstance(key, str) or not key or len(key) > 100 or key in keys:
            raise ValueError('输出标识为空或重复')
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or name.strip() in names:
            raise ValueError('输出名称为空或重复')
        keys.add(key); names.add(name.strip())
        if 'columns' in spec and (not isinstance(spec['columns'], list) or any(not isinstance(c, str) for c in spec['columns'])):
            raise ValueError('输出字段列表格式错误')
    return specs


def build_outputs(columns, rows, config):
    results = []
    for spec in output_specs(config):
        cols, data = columns, rows
        if spec.get('columns'):
            cols, data = transform(cols, data, 'select', {'columns': spec['columns']})
        if spec.get('deduplicate'):
            cols, data = transform(cols, data, 'deduplicate', {'columns': [c['column_id'] for c in cols]})
        results.append(dict(key=spec['key'], name=spec['name'].strip(), columns=cols, rows=data))
    return results


def output_table(step, key='main'):
    outputs = step.get('latest_outputs') or {}
    if outputs: return outputs.get(key, {}).get('table_id')
    return step.get('latest_table_id') if key == 'main' else None
