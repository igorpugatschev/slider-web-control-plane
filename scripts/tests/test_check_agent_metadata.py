"""Контрактные проверки единого валидатора метаданных агентов."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "check_agent_metadata", ROOT / "scripts" / "check_agent_metadata.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def fixture(tmp_path: Path) -> Path:
    (tmp_path / "configs").mkdir()
    (tmp_path / "agents/slider-ai-qa/skills/demo-skill").mkdir(parents=True)
    (tmp_path / "agents/slider-ai-qa/prompts").mkdir(parents=True)
    (tmp_path / "configs/prompt-flow-registry.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "prompt_root": "agents/slider-ai-qa/prompts",
                "prompts": [
                    {
                        "id": "demo-prompt",
                        "path": "agents/slider-ai-qa/prompts/demo-prompt.md",
                        "owner_skill": "demo-skill",
                        "flow_id": "demo-flow",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "configs/skills-manifest.json").write_text(
        json.dumps({"schema_version": 1, "skills": [{"name": "demo-skill"}]}),
        encoding="utf-8",
    )
    prompt = "---\nkind: prompt\nid: demo-prompt\nname: Demo\ndescription: Демо\nowner_skill: demo-skill\nflow_id: demo-flow\n---\n\n# Demo\n"
    (tmp_path / "agents/slider-ai-qa/prompts/demo-prompt.md").write_text(prompt, encoding="utf-8")
    skill = '---\nname: demo-skill\ndescription: "Демо-навык"\n---\n\n# Demo skill\n'
    (tmp_path / "agents/slider-ai-qa/skills/demo-skill/SKILL.md").write_text(skill, encoding="utf-8")
    return tmp_path


def test_valid_fixture_passes(tmp_path: Path) -> None:
    assert MODULE.check(fixture(tmp_path)) == []


def test_real_repository_passes() -> None:
    assert MODULE.check(ROOT) == []


def test_missing_prompt_frontmatter(tmp_path: Path) -> None:
    root = fixture(tmp_path)
    path = root / "agents/slider-ai-qa/prompts/demo-prompt.md"
    path.write_text("# Demo\n", encoding="utf-8")
    assert any("отсутствует YAML-frontmatter" in e for e in MODULE.check(root))


def test_prompt_id_mismatch(tmp_path: Path) -> None:
    root = fixture(tmp_path)
    path = root / "agents/slider-ai-qa/prompts/demo-prompt.md"
    path.write_text(path.read_text(encoding="utf-8").replace("id: demo-prompt", "id: other"), encoding="utf-8")
    assert any("id='other'" in e for e in MODULE.check(root))


def test_skill_name_mismatch(tmp_path: Path) -> None:
    root = fixture(tmp_path)
    path = root / "agents/slider-ai-qa/skills/demo-skill/SKILL.md"
    path.write_text(path.read_text(encoding="utf-8").replace("name: demo-skill", "name: other"), encoding="utf-8")
    assert any("frontmatter name='other'" in e for e in MODULE.check(root))


def test_undeclared_skill(tmp_path: Path) -> None:
    root = fixture(tmp_path)
    path = root / "configs/skills-manifest.json"
    path.write_text(json.dumps({"schema_version": 1, "skills": []}), encoding="utf-8")
    assert any("отсутствует в configs/skills-manifest.json" in e for e in MODULE.check(root))
