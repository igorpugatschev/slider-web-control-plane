"""Pre-runtime gate происхождения данных новых Editor UI/E2E тестов."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qa_fixture_provenance_preflight import FixtureProvenanceBlocked, evaluate


@pytest.fixture
def repository(tmp_path):
    for args in (
        ["init", "-b", "main"],
        ["config", "user.email", "qa@example.invalid"],
        ["config", "user.name", "QA fixture"],
    ):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    (tmp_path / "tests/ui/helpers").mkdir(parents=True)
    (tmp_path / "tests/api").mkdir(parents=True)
    legacy = tmp_path / "tests/ui/test_legacy.py"
    legacy.write_text(
        "from tests.ui.editor_content_helpers import create_disposable_presentation\n"
        "def test_legacy(api_client, auth_token):\n"
        "    create_disposable_presentation(api_client, auth_token)\n"
    )
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "fixture"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
        capture_output=True,
    )
    return tmp_path


def write(root, relative, body):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


@pytest.mark.parametrize(
    "body,expected_symbol",
    [
        (
            "from tests.ui.editor_content_helpers import create_disposable_presentation\n"
            "def test_new(api_client, auth_token):\n"
            "    create_disposable_presentation(api_client, auth_token)\n",
            "create_disposable_presentation",
        ),
        (
            "from tests.ui.editor_content_helpers import create_disposable_presentation as prepare\n"
            "def test_new(api_client, auth_token):\n"
            "    prepare(api_client, auth_token)\n",
            "create_disposable_presentation",
        ),
        (
            "from utils.api_steps import authorized_post\n"
            "def test_new(api_client, auth_token):\n"
            "    authorized_post(api_client, '/api/rest_presentation', auth_token,\n"
            "                    json={'id_pres': 0, 'mode': 'set', 'api': {}})\n",
            "authorized_post",
        ),
    ],
)
def test_changed_editor_ui_api_setup_is_blocked(repository, body, expected_symbol):
    write(repository, "tests/ui/test_new.py", body)
    with pytest.raises(FixtureProvenanceBlocked) as caught:
        evaluate(repository, ["tests/ui/test_new.py"])
    assert caught.value.reason == "FIXTURE_PROVENANCE_API_SETUP"
    assert caught.value.violations == [
        {
            "path": "tests/ui/test_new.py",
            "line": 3,
            "symbol": expected_symbol,
            "policy": "EDITOR_UI_FIXTURE_MUST_BE_CREATED_THROUGH_UI",
        }
    ]


def test_changed_imported_wrapper_cannot_hide_api_setup(repository):
    write(
        repository,
        "tests/ui/helpers/api_setup.py",
        "from utils.api_steps import authorized_post\n"
        "def prepare(client, token):\n"
        "    return authorized_post(client, '/api/rest_presentation', token,\n"
        "                           json={'id_pres': 0, 'mode': 'set', 'api': {}})\n",
    )
    write(
        repository,
        "tests/ui/test_new.py",
        "from tests.ui.helpers.api_setup import prepare\n"
        "def test_new(api_client, auth_token):\n"
        "    prepare(api_client, auth_token)\n",
    )
    with pytest.raises(FixtureProvenanceBlocked) as caught:
        evaluate(repository, ["tests/ui/test_new.py"])
    assert caught.value.violations[0]["path"] == "tests/ui/helpers/api_setup.py"
    assert caught.value.violations[0]["symbol"] == "authorized_post"


def test_ui_owned_creation_readback_cleanup_and_save_observation_are_allowed(repository):
    write(
        repository,
        "tests/ui/test_new.py",
        "from tests.ui.helpers.ui_owned_document import create_ui_document, dispose_ui_document\n"
        "from tests.ui.editor_content_helpers import get_presentation_json, delete_presentation\n"
        "from utils.api_steps import authorized_post\n"
        "def test_new(page, base_url, api_client, auth_token):\n"
        "    with page.expect_response(lambda r: '/api/rest_presentation' in r.url):\n"
        "        document = create_ui_document(page, base_url, api_client, auth_token)\n"
        "    authorized_post(api_client, '/api/rest_presentation', auth_token,\n"
        "                    json={'id_pres': document.id, 'mode': 'get'})\n"
        "    get_presentation_json(api_client, auth_token, document.id)\n"
        "    dispose_ui_document(document)\n"
        "    delete_presentation(api_client, auth_token, document.id)\n",
    )
    receipt = evaluate(repository, ["tests/ui/test_new.py"])
    assert receipt["status"] == "PASS"
    assert receipt["checked_paths"] == ["tests/ui/test_new.py"]


def test_unchanged_legacy_ui_setup_is_not_retroactively_blocked(repository):
    receipt = evaluate(repository, ["tests/ui/test_legacy.py"])
    assert receipt == {"status": "NOT_REQUIRED", "checked_paths": []}


def test_unrelated_change_does_not_reclassify_unchanged_legacy_fixture(repository):
    path = repository / "tests/ui/test_legacy.py"
    path.write_text("# Сдвиг строк не изменяет legacy-функцию.\n" + path.read_text()
                    + "\ndef unrelated():\n    return 'UI'\n")
    assert evaluate(repository, ["tests/ui/test_legacy.py"])["status"] == "PASS"


def test_editing_legacy_setup_owner_still_requires_ui_creation(repository):
    path = repository / "tests/ui/test_legacy.py"
    path.write_text(path.read_text() + "    assert True\n")
    with pytest.raises(FixtureProvenanceBlocked):
        evaluate(repository, ["tests/ui/test_legacy.py"])


@pytest.mark.parametrize("before,after", [
    ("from helpers import safe_read as prepare\n",
     "from tests.ui.editor_content_helpers import create_disposable_presentation as prepare\n"),
    ("from utils.api_steps import authorized_post\nENDPOINT = '/safe-read'\n",
     "from utils.api_steps import authorized_post\nENDPOINT = '/api/rest_presentation'\n"),
])
def test_changed_binding_does_not_exempt_unchanged_function(repository, before, after):
    body = ("def test_bound(client, token):\n    prepare(client, token)\n" if "prepare" in before else
            "def test_bound(client, token):\n"
            "    authorized_post(client, ENDPOINT, token, json={'id_pres': 0, 'mode': 'set'})\n")
    path = write(repository, "tests/ui/test_bound.py", before + body)
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", "binding"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repository), "update-ref", "refs/remotes/origin/main", "HEAD"],
                   check=True, capture_output=True)
    path.write_text(after + body)
    with pytest.raises(FixtureProvenanceBlocked):
        evaluate(repository, ["tests/ui/test_bound.py"])


def test_non_ui_api_test_is_outside_editor_fixture_policy(repository):
    write(
        repository,
        "tests/api/test_presentation_contract.py",
        "from utils.api_steps import authorized_post\n"
        "def test_contract(client, token):\n"
        "    authorized_post(client, '/api/rest_presentation', token,\n"
        "                    json={'id_pres': 0, 'mode': 'set', 'api': {}})\n",
    )
    receipt = evaluate(repository, ["tests/api/test_presentation_contract.py"])
    assert receipt == {"status": "NOT_APPLICABLE", "checked_paths": []}
