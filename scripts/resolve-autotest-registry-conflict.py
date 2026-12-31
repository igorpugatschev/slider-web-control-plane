#!/usr/bin/env python3
"""Объединить только независимые добавления в конфликтующий lifecycle-реестр."""
import argparse
import re
import subprocess
from pathlib import Path

import yaml


REGISTRY = 'config/test_layers.yaml'


class RegistryConflict(ValueError):
    pass


class UniqueLoader(yaml.SafeLoader):
    pass


def unique_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if key in result:
            raise RegistryConflict(f'Повторный YAML-ключ: {key}')
        result[key] = loader.construct_object(value_node)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def read_registry(text):
    data = yaml.load(text, Loader=UniqueLoader)
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('rules'), list):
        raise RegistryConflict('Ожидается реестр version: 1 с rules')
    selectors = set()
    for rule in data['rules']:
        if not isinstance(rule, dict) or not isinstance(rule.get('selector'), str) or not rule['selector']:
            raise RegistryConflict('Правило без непустого selector')
        if rule.get('layer') not in {'prod_regression', 'stage_delta', 'known_issues', 'quarantine'}:
            raise RegistryConflict('Неизвестный lifecycle layer')
        if rule['selector'] in selectors:
            raise RegistryConflict(f'Повторный selector: {rule["selector"]}')
        selectors.add(rule['selector'])
    return data


def merge_additions(base_text, ours_text, theirs_text):
    """Сохранить байты ours и дописать только уникальные новые блоки theirs."""
    base, ours, theirs = [read_registry(t) for t in (base_text, ours_text, theirs_text)]
    size = len(base['rules'])
    for data, text in ((ours, ours_text), (theirs, theirs_text)):
        if {k: v for k, v in data.items() if k != 'rules'} != {k: v for k, v in base.items() if k != 'rules'}:
            raise RegistryConflict('Изменены общие параметры реестра')
        if data['rules'][:size] != base['rules'] or not text.startswith(base_text.rstrip()):
            raise RegistryConflict('Старые правила изменены, удалены или переставлены; нужен review')
    known = {rule['selector']: rule for rule in ours['rules']}
    tree = yaml.compose(theirs_text, Loader=UniqueLoader)
    if tree.value[-1][0].value != 'rules':
        raise RegistryConflict('Автоматическое добавление требует rules в конце файла')
    nodes = tree.value[-1][1].value
    lines = theirs_text.splitlines(keepends=True)
    additions = []
    for index in range(size, len(theirs['rules'])):
        rule = theirs['rules'][index]
        selector = rule['selector']
        if selector in known:
            if known[selector] != rule:
                raise RegistryConflict(f'Разные настройки одного selector: {selector}')
            continue
        start = nodes[index].start_mark.line
        end = nodes[index + 1].start_mark.line if index + 1 < len(nodes) else len(lines)
        additions.append(''.join(lines[start:end]))
        known[selector] = rule
    merged = ours_text.rstrip() + '\n' + ''.join(additions)
    expected = ours['rules'] + [r for r in theirs['rules'][size:] if r['selector'] not in {x['selector'] for x in ours['rules']}]
    if read_registry(merged)['rules'] != expected:
        raise RegistryConflict('Результат не совпадает с объединением правил')
    return merged


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True)


def resolve(repo, apply=False):
    stages = git(repo, 'ls-files', '-u', '--', REGISTRY)
    if not stages:
        return 'Конфликта lifecycle-реестра нет'
    if {line.split()[2] for line in stages.splitlines()} != {'1', '2', '3'}:
        raise RegistryConflict('Ожидается обычный трёхсторонний конфликт существующего файла')
    texts = [git(repo, 'show', f':{stage}:{REGISTRY}') for stage in (1, 2, 3)]
    merged = merge_additions(*texts)
    path = repo / REGISTRY
    # Не перезаписывать уже начатое ручное разрешение конфликта.
    if not re.search(r'^<<<<<<< ', path.read_text(), re.M):
        raise RegistryConflict('Рабочий файл уже изменён вручную; автоматическая запись запрещена')
    if apply:
        path.write_text(merged)
        git(repo, 'add', '--', REGISTRY)
    return 'REGISTRY MERGE: PASS; ' + ('реестр объединён и добавлен в index' if apply else 'dry-run, файлы не изменены')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--apply', action='store_true', help='записать результат и разрешить только этот файл')
    args = parser.parse_args()
    try:
        print(resolve(args.repo.resolve(), args.apply))
    except (RegistryConflict, yaml.YAMLError, subprocess.CalledProcessError, OSError) as error:
        parser.exit(1, f'REGISTRY MERGE: STOP — {error}\n')


if __name__ == '__main__':
    main()
