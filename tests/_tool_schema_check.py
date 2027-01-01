"""Structural Draft-7 keywords used by the shared round-trip fixture."""
def schema_errors(value, rule, root=None, path='$'):
    root = rule if root is None else root
    if '$ref' in rule:
        target = root
        for key in rule['$ref'][2:].split('/'):
            target = target[key]
        return schema_errors(value, target, root, path)
    errors = []
    for key in ('oneOf', 'anyOf'):
        if key in rule:
            matches = sum(not schema_errors(value, r, root, path) for r in rule[key])
            if (matches != 1 if key == 'oneOf' else matches == 0):
                errors.append(path + ':' + key)
    def is_type(t):
        return {'object': isinstance(value, dict), 'array': isinstance(value, list), 'null': value is None,
                'integer': type(value) is int, 'number': type(value) in (int, float),
                'boolean': type(value) is bool, 'string': isinstance(value, str)}.get(t, True)
    types = rule.get('type', [])
    types = [types] if isinstance(types, str) else types
    if types and not any(is_type(t) for t in types):
        return errors + [path + ':type']
    if 'enum' in rule and value not in rule['enum']:
        errors.append(path + ':enum')
    if type(value) in (int, float) and (value < rule.get('minimum', value) or value > rule.get('maximum', value)):
        errors.append(path + ':bounds')
    if isinstance(value, list):
        if len(value) < rule.get('minItems', 0): errors.append(path + ':minItems')
        if 'items' in rule:
            for i, v in enumerate(value): errors.extend(schema_errors(v, rule['items'], root, f'{path}[{i}]'))
    elif isinstance(value, dict):
        errors.extend(path + '.' + k + ':required' for k in rule.get('required', []) if k not in value)
        for key, v in value.items():
            key = str(key)
            if key in rule.get('properties', {}): errors.extend(schema_errors(v, rule['properties'][key], root, path + '.' + key))
            elif rule.get('additionalProperties') is False: errors.append(path + '.' + key + ':additional')
            elif isinstance(rule.get('additionalProperties'), dict): errors.extend(schema_errors(v, rule['additionalProperties'], root, path + '.' + key))
    return errors
