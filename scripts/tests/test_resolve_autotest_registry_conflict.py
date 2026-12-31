"""Независимые правила сохраняются, смысловые конфликты остаются открытыми."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

PATH = Path(__file__).parents[1] / 'resolve-autotest-registry-conflict.py'
SPEC = importlib.util.spec_from_file_location('registry_merge', PATH)
MERGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MERGE)
BASE = 'version: 1\nrules:\n- selector: tests/base.py\n  layer: stage_delta\n'
A = '- selector: tests/task_28388.py\n  layer: stage_delta\n'
B = '- selector: tests/task_29008.py\n  layer: stage_delta\n'


def test_independent_additions_preserve_both_rules_and_existing_bytes():
    result = MERGE.merge_additions(BASE, BASE + A, BASE + B)
    assert result == BASE + A + B


def test_identical_addition_is_not_duplicated():
    assert MERGE.merge_additions(BASE, BASE + A, BASE + A) == BASE + A


@pytest.mark.parametrize('theirs', [
    BASE + A.replace('stage_delta', 'prod_regression'),
    BASE.replace('stage_delta', 'prod_regression') + B,
    'version: 1\nrules: []\n',
    BASE.replace('version: 1', 'version: 2') + B,
    BASE + B + B,
    BASE + B + '  layer: known_issues\n',
])
def test_semantic_conflict_or_invalid_registry_is_not_resolved(theirs):
    with pytest.raises((MERGE.RegistryConflict, MERGE.yaml.YAMLError)):
        MERGE.merge_additions(BASE, BASE + A, theirs)


def run(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True)


def make_conflict(repo, theirs):
    run(repo, 'init', '-q', '-b', 'main')
    run(repo, 'config', 'user.name', 'QA test')
    run(repo, 'config', 'user.email', 'qa@example.invalid')
    p = repo / MERGE.REGISTRY
    p.parent.mkdir()
    p.write_text(BASE)
    run(repo, 'add', '.')
    run(repo, 'commit', '-qm', 'base')
    run(repo, 'checkout', '-qb', 'task')
    p.write_text(theirs)
    run(repo, 'commit', '-qam', 'task')
    run(repo, 'checkout', '-q', 'main')
    p.write_text(BASE + A)
    run(repo, 'commit', '-qam', 'main')
    result = subprocess.run(['git', '-C', str(repo), 'merge', '--no-commit', 'task'], capture_output=True)
    assert result.returncode == 1
    return p


def test_real_git_conflict_dry_run_then_apply(tmp_path):
    p = make_conflict(tmp_path, BASE + B)
    before = p.read_bytes()
    assert 'dry-run' in MERGE.resolve(tmp_path)
    assert p.read_bytes() == before
    MERGE.resolve(tmp_path, apply=True)
    assert p.read_text() == BASE + A + B
    assert run(tmp_path, 'ls-files', '-u', '--', MERGE.REGISTRY) == ''


def test_real_semantic_conflict_keeps_file_and_index_unchanged(tmp_path):
    p = make_conflict(tmp_path, BASE + A.replace('stage_delta', 'prod_regression'))
    before, index = p.read_bytes(), run(tmp_path, 'ls-files', '-u')
    with pytest.raises(MERGE.RegistryConflict):
        MERGE.resolve(tmp_path, apply=True)
    assert p.read_bytes() == before
    assert run(tmp_path, 'ls-files', '-u') == index


@pytest.mark.parametrize('manual', [BASE + A, BASE + A + '# начат ручной review\n'])
def test_manual_resolution_is_not_overwritten(tmp_path, manual):
    p = make_conflict(tmp_path, BASE + B)
    p.write_text(manual)
    with pytest.raises(MERGE.RegistryConflict, match='вручную'):
        MERGE.resolve(tmp_path, apply=True)
