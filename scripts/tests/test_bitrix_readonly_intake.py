from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.bitrix_readonly_intake import (
    _normalize_task_files,
    BitrixCanonicalIntakeError,
    BitrixFailureKind,
    BitrixIntakeError,
    assert_storage_state_secure,
    build_task_source_manifest,
    compare_task_source_manifests,
    extract_links_from_task_context,
    is_allowed_corporate_auth_url,
    is_authenticated_task_url,
    load_credentials,
    normalize_related_tasks,
    normalize_task_media,
    parse_task_url,
    read_task_context_with_recovery,
    resolve_task_id,
    validate_task_context,
    write_task_context,
)


def test_task_files_preserve_media_and_drop_temporary_download_query() -> None:
    files = _normalize_task_files(
        [
            {
                "name": "Запись экрана.mov",
                "object_id": "93354",
                "media_type": "video",
                "href": "https://tracker.example.internal/media/example?attachedId=1&token=secret",
            },
            {
                "name": "Запись экрана.mov",
                "object_id": "93354",
                "media_type": "video",
                "href": "https://tracker.example.internal/media/example?attachedId=1&token=secret",
            },
        ]
    )

    assert len(files) == 1
    assert files[0]["source"] == "TASK_FILE"
    assert files[0]["media_type"] == "video"
    assert "token=secret" not in str(files)


def test_parse_task_url_accepts_slider_ai_task() -> None:
    target = parse_task_url(
        "https://tracker.example.internal/workgroups/group/16/"
        "tasks/task/view/28276/"
    )

    assert target.task_id == 28276
    assert target.canonical_url.endswith("/tasks/task/view/28276/")


def test_parse_task_url_accepts_personal_route_and_canonicalizes_it() -> None:
    target = parse_task_url(
        "https://tracker.example.internal/company/personal/user/7768/"
        "tasks/task/view/27898/"
    )

    assert target.task_id == 27898
    assert target.canonical_url == (
        "https://tracker.example.internal/workgroups/group/16/"
        "tasks/task/view/27898/"
    )


def test_resolve_task_id_canonicalizes_to_group_url() -> None:
    target = resolve_task_id(28614)

    assert target.task_id == 28614
    assert target.canonical_url == parse_task_url(target.canonical_url).canonical_url


def test_resolve_task_id_rejects_non_positive() -> None:
    for value in (0, -5):
        with pytest.raises(BitrixIntakeError, match="BITRIX_TASK_ID_INVALID"):
            resolve_task_id(value)


def test_oauth_redirect_with_task_id_is_not_authenticated_task() -> None:
    assert not is_authenticated_task_url(
        "https://auth2.bitrix24.net/oauth/authorize/"
        "?redirect_uri=https%3A%2F%2Ftracker.example.internal%2F"
        "workgroups%2Fgroup%2F16%2Ftasks%2Ftask%2Fview%2F28276%2F",
        expected_task_id=28276,
    )


def test_corporate_auth_host_is_allowed_only_as_auth_redirect() -> None:
    auth_url = "https://auth2.bitrix24.net/passport/"

    assert is_allowed_corporate_auth_url(auth_url)
    assert not is_allowed_corporate_auth_url("https://evil.example/passport/")
    assert not is_authenticated_task_url(auth_url, expected_task_id=28276)


def test_portal_task_url_with_app_query_is_authenticated() -> None:
    assert is_authenticated_task_url(
        "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28764/"
        "?any=group%2F16%2Ftasks%2Ftask%2Fview%2F28764",
        expected_task_id=28764,
    )
    assert not is_authenticated_task_url(
        "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28764/?x=1",
        expected_task_id=28062,
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/tasks/task/view/28276/",
        "https://tracker.example.internal/workgroups/group/17/"
        "tasks/task/view/28276/",
        "https://tracker.example.internal/workgroups/group/16/tasks/",
    ],
)
def test_parse_task_url_rejects_non_task_or_wrong_scope(url: str) -> None:
    with pytest.raises(BitrixIntakeError, match="URL"):
        parse_task_url(url)


def test_load_credentials_redacts_values_in_repr(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "bitrix24_login=qa@example.test\n"
        "bitrix24_password=private-password\n",
        encoding="utf-8",
    )

    credentials = load_credentials(env_file)

    assert str(credentials.login) == "qa@example.test"
    assert str(credentials.password) == "private-password"
    assert "qa@example.test" not in repr(credentials)
    assert "private-password" not in repr(credentials)


def test_validate_task_context_requires_fresh_readiness_contract() -> None:
    context = {
        "task_id": 28276,
        "url": (
            "https://tracker.example.internal/workgroups/group/16/"
            "tasks/task/view/28276/"
        ),
        "authenticated": True,
        "title": "Название",
        "description": "",
        "comments": [],
        "attachments": [],
        "chat_scan": {
            "completed": True,
            "stabilized": True,
        },
    }

    with pytest.raises(BitrixIntakeError, match="description"):
        validate_task_context(context, expected_task_id=28276)


@pytest.mark.parametrize(
    "invalid_field",
    [None, "transport", "description_status", "task_id", "description", "checksum", "chat_scan"],
)
def test_empty_description_requires_server_proof_and_complete_chat(invalid_field) -> None:
    context = {
        "task_id": 28276,
        "authenticated": True,
        "title": "Название",
        "description": "",
        "description_status": "empty_confirmed",
        "transport": "BITRIX_HTTP_API",
        "task_fields": {
            "id": 28276,
            "description": "",
            "descriptionChecksum": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        },
        "comments": ["Требование из обсуждения"],
        "attachments": [],
        "comments_loaded": True,
        "attachments_loaded": True,
        "chat_scan": {"completed": True, "stabilized": True},
    }
    if invalid_field == "task_id":
        context["task_fields"]["id"] = 1
    elif invalid_field == "description":
        context["task_fields"].pop("description")
    elif invalid_field == "checksum":
        context["task_fields"]["descriptionChecksum"] = "unknown"
    elif invalid_field == "chat_scan":
        context["chat_scan"]["completed"] = False
    elif invalid_field:
        context.pop(invalid_field)
    if invalid_field:
        with pytest.raises(BitrixIntakeError, match="description|chat_scan_complete"):
            validate_task_context(context, expected_task_id=28276)
    else:
        assert validate_task_context(context, expected_task_id=28276) is context


def test_validate_task_context_accepts_empty_loaded_chat() -> None:
    context = {
        "task_id": 28276,
        "url": (
            "https://tracker.example.internal/workgroups/group/16/"
            "tasks/task/view/28276/"
        ),
        "authenticated": True,
        "title": "Название",
        "description": "Описание",
        "comments": [],
        "attachments": [],
        "comments_loaded": True,
        "attachments_loaded": True,
        "chat_scan": {
            "completed": True,
            "stabilized": True,
            "messages_seen": 0,
            "media_seen": 0,
        },
    }

    assert validate_task_context(context, expected_task_id=28276) is context


def test_validate_task_context_rejects_unfinished_virtual_chat_scan() -> None:
    context = {
        "task_id": 28276,
        "authenticated": True,
        "title": "Название",
        "description": "Описание",
        "comments": [],
        "attachments": [],
        "comments_loaded": True,
        "attachments_loaded": True,
        "chat_scan": {
            "completed": False,
            "stabilized": False,
        },
    }

    with pytest.raises(BitrixIntakeError, match="chat_scan_complete"):
        validate_task_context(context, expected_task_id=28276)


def test_write_task_context_is_confined_to_reports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    context = {"task_id": 28276}

    output = write_task_context(context, Path(".reports/bitrix/28276.json"))

    assert output.read_text(encoding="utf-8").endswith("}\n")
    with pytest.raises(BitrixIntakeError, match="OUTPUT BLOCKED"):
        write_task_context(context, Path("docs/28276.json"))


@pytest.mark.skipif(os.name == "nt", reason="chmod 600/644 не управляет доступом на NTFS; контракт проверяется на POSIX")
def test_storage_state_requires_private_permissions(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text("{}\n", encoding="utf-8")
    state_path.chmod(0o644)

    with pytest.raises(BitrixIntakeError, match="права 600"):
        assert_storage_state_secure(state_path)

    state_path.chmod(0o600)
    assert_storage_state_secure(state_path)


def test_task_link_inventory_classifies_deduplicates_and_preserves_provenance() -> None:
    context = {
        "description": (
            "Требования: https://wiki.example.internal/homepage/slider/sloi/"
            "?utm_source=task"
        ),
        "comments": [
            "Макет https://www.figma.com/design/ABC123/Slider?node-id=1-2",
            "Повтор https://wiki.example.internal/homepage/slider/sloi/#section",
            "Связанная задача https://tracker.example.internal/"
            "company/personal/user/7768/tasks/task/view/27788/",
        ],
        "attachments": [
            {
                "name": "Спецификация",
                "href": "https://docs.example.test/specification.pdf?token=secret",
            }
        ],
    }

    links = extract_links_from_task_context(context)

    assert [(item["kind"], item["host"]) for item in links] == [
        ("YANDEX_WIKI", "wiki.example.internal"),
        ("FIGMA", "www.figma.com"),
        ("OTHER", "docs.example.test"),
    ]
    assert all("#" not in item["url"] for item in links)
    # Figma сохраняет node-id: без него ссылка не указывает на конкретный фрейм.
    figma = next(item for item in links if item["kind"] == "FIGMA")
    assert figma["url"].endswith("?node-id=1-2")
    assert all("?" not in item["url"] for item in links if item["kind"] != "FIGMA")
    assert links[0]["provenance"] == ["description", "comments[1]"]
    assert links[1]["provenance"] == ["comments[0]"]
    assert links[2]["provenance"] == ["attachments[0].href"]


def test_task_link_inventory_normalizes_bb_and_html_markup() -> None:
    context = {
        "description": "[url]https://wiki.example.internal/homepage/slider/sloi/[/url]",
        "comments": [
            "[url=https://www.figma.com/design/ABC123/Slider?node-id=1-2]макет[/url]",
            '<a href="https://wiki.example.internal/homepage/slider/figury/">фигуры</a>',
        ],
        "attachments": [],
    }

    links = extract_links_from_task_context(context)

    urls = {item["url"] for item in links}
    assert "https://wiki.example.internal/homepage/slider/sloi/" in urls
    assert "https://wiki.example.internal/homepage/slider/figury/" in urls
    assert all("[" not in url and "]" not in url for url in urls)
    figma = next(item for item in links if item["kind"] == "FIGMA")
    assert figma["url"].endswith("?node-id=1-2")


def test_media_inventory_keeps_only_stable_message_media_without_tokens() -> None:
    items = [
        {
            "object_id": "92606",
            "media_type": "image",
            "title": "image (6).png",
            "unified_link": (
                "https://tracker.example.internal/picture/Tc5qF4ST"
                "?token=secret"
            ),
            "message_id": "1018296",
        },
        {
            "object_id": "theme",
            "media_type": "video",
            "title": "neptune.webm",
            "unified_link": "https://video.1c-bitrix.ru/neptune.webm",
        },
        {
            "object_id": "92610",
            "media_type": "video",
            "title": "Блокирование слоя.mp4",
            "unified_link": (
                "https://tracker.example.internal/media/zriZFUQ29E1HryZ3"
            ),
            "message_id": "1018302",
        },
        {
            "object_id": "92606",
            "media_type": "image",
            "title": "duplicate.png",
            "unified_link": "https://tracker.example.internal/picture/other",
        },
    ]

    media = normalize_task_media(items)

    assert media == [
        {
            "object_id": "92606",
            "media_type": "image",
            "title": "image (6).png",
            "unified_link": (
                "https://tracker.example.internal/picture/Tc5qF4ST"
            ),
            "message_id": "1018296",
        },
        {
            "object_id": "92610",
            "media_type": "video",
            "title": "Блокирование слоя.mp4",
            "unified_link": (
                "https://tracker.example.internal/media/zriZFUQ29E1HryZ3"
            ),
            "message_id": "1018302",
        },
    ]


def test_related_tasks_are_canonical_deduplicated_and_exclude_current() -> None:
    related = normalize_related_tasks(
        [
            {
                "title": "WEB. Автоматическая нумерация",
                "url": (
                    "https://tracker.example.internal/company/personal/"
                    "user/7768/tasks/task/view/27788/"
                ),
            },
            {
                "title": "Дубликат",
                "url": (
                    "https://tracker.example.internal/workgroups/group/16/"
                    "tasks/task/view/27788/"
                ),
            },
            {
                "title": "Текущая",
                "url": (
                    "https://tracker.example.internal/company/personal/"
                    "user/7768/tasks/task/view/27898/"
                ),
            },
        ],
        current_task_id=27898,
    )

    assert related == [
        {
            "task_id": 27788,
            "title": "WEB. Автоматическая нумерация",
            "url": (
                "https://tracker.example.internal/workgroups/group/16/"
                "tasks/task/view/27788/"
            ),
        }
    ]


def _complete_context(task_id: int = 28276) -> dict[str, object]:
    return {
        "task_id": task_id,
        "url": (
            "https://tracker.example.internal/workgroups/group/16/"
            f"tasks/task/view/{task_id}/"
        ),
        "authenticated": True,
        "title": "Название",
        "description": "Описание",
        "comments": [],
        "attachments": [],
        "comments_loaded": True,
        "attachments_loaded": True,
        "chat_scan": {
            "completed": True,
            "stabilized": True,
        },
    }


def test_canonical_intake_reads_existing_valid_state_without_bootstrap(
    tmp_path: Path,
) -> None:
    calls = {"read": 0, "bootstrap": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        return _complete_context()

    def bootstrap(**_: object) -> Path:
        calls["bootstrap"] += 1
        return tmp_path / "state.json"

    result = read_task_context_with_recovery(
        task_url=_complete_context()["url"],
        env_path=tmp_path / ".env",
        state_path=tmp_path / "state.json",
        read_context=read_context,
        bootstrap=bootstrap,
    )

    assert result.context["task_id"] == 28276
    assert result.recovery == "not_needed"
    assert calls == {"read": 1, "bootstrap": 0}


def test_canonical_intake_bootstraps_credentials_and_retries_read_exactly_once(
    tmp_path: Path,
) -> None:
    calls = {"read": 0, "bootstrap": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        if calls["read"] == 1:
            raise BitrixIntakeError("BITRIX AUTH REFRESH REQUIRED")
        return _complete_context()

    def bootstrap(**_: object) -> Path:
        calls["bootstrap"] += 1
        return tmp_path / "state.json"

    result = read_task_context_with_recovery(
        task_url=_complete_context()["url"],
        env_path=tmp_path / ".env",
        state_path=tmp_path / "state.json",
        read_context=read_context,
        bootstrap=bootstrap,
    )

    assert result.recovery == "credentials_bootstrap"
    assert calls == {"read": 2, "bootstrap": 1}


@pytest.mark.parametrize(
    ("first_error", "expected_kind"),
    [
        (OSError("network unreachable"), BitrixFailureKind.CONNECTIVITY),
        (
            BitrixIntakeError(
                "BITRIX TASK INTAKE BLOCKED: карточка или чат не загрузились"
            ),
            BitrixFailureKind.INCOMPLETE_CONTEXT,
        ),
    ],
)
def test_canonical_intake_classifies_failure_after_one_bounded_retry(
    tmp_path: Path,
    first_error: Exception,
    expected_kind: BitrixFailureKind,
) -> None:
    calls = {"read": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        raise first_error

    with pytest.raises(BitrixCanonicalIntakeError) as captured:
        read_task_context_with_recovery(
            task_url=_complete_context()["url"],
            env_path=tmp_path / ".env",
            state_path=tmp_path / "state.json",
            read_context=read_context,
            bootstrap=lambda **_: tmp_path / "state.json",
        )

    assert captured.value.failure_kind is expected_kind
    assert calls["read"] == 2


def test_canonical_intake_classifies_unsuccessful_bootstrap_as_auth(
    tmp_path: Path,
) -> None:
    calls = {"read": 0, "bootstrap": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        raise BitrixIntakeError("BITRIX AUTH REFRESH REQUIRED")

    def bootstrap(**_: object) -> Path:
        calls["bootstrap"] += 1
        raise BitrixIntakeError("BITRIX AUTH BLOCKED: сессия не подтверждена")

    with pytest.raises(BitrixCanonicalIntakeError) as captured:
        read_task_context_with_recovery(
            task_url=_complete_context()["url"],
            env_path=tmp_path / ".env",
            state_path=tmp_path / "state.json",
            read_context=read_context,
            bootstrap=bootstrap,
        )

    assert captured.value.failure_kind is BitrixFailureKind.AUTH
    assert calls == {"read": 1, "bootstrap": 1}


def test_source_manifest_hashes_comments_media_and_links_without_tokens() -> None:
    context = {
        "task_id": 24182,
        "description": "Требование",
        "messages": [
            {"id": "101", "text": "Комментарий", "time": "12:30"},
        ],
        "attachments": [
            {
                "object_id": "92606",
                "name": "video.mp4",
                "media_type": "video",
                "href": "https://tracker.example.internal/media/stable?token=secret",
                "message_id": "101",
            }
        ],
        "links": [
            {
                "id": "LINK-001",
                "kind": "FIGMA",
                "url": "https://www.figma.com/design/ABC/file",
                "provenance": ["messages[0].text"],
            }
        ],
    }

    manifest = build_task_source_manifest(context)

    assert manifest["task_id"] == 24182
    assert [item["id"] for item in manifest["sources"]] == [
        "BITRIX-DESCRIPTION",
        "BITRIX-MESSAGE-101",
        "BITRIX-ATTACHMENT-92606-000",
        "LINK-001",
    ]
    assert manifest["sources"][2]["analysis_status"] == "PENDING"
    assert "secret" not in str(manifest)


def test_source_manifest_delta_reports_only_changed_sources() -> None:
    previous = build_task_source_manifest(
        {
            "task_id": 1,
            "description": "v1",
            "messages": [],
            "attachments": [],
            "links": [],
        }
    )
    current = build_task_source_manifest(
        {
            "task_id": 1,
            "description": "v2",
            "messages": [{"id": "2", "text": "new"}],
            "attachments": [],
            "links": [],
        }
    )

    assert compare_task_source_manifests(previous, current) == {
        "added": ["BITRIX-MESSAGE-2"],
        "changed": ["BITRIX-DESCRIPTION"],
        "removed": [],
    }
