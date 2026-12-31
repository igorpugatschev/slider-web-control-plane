from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

from scripts.linked_context import (
    LinkKind,
    LinkedContextError,
    LinkedFailureKind,
    LinkedResolution,
    YandexWikiChannel,
    YandexWikiApiResponse,
    YANDEX_WIKI_HOMEPAGE,
    load_yandex_wiki_api_credentials,
    is_allowed_yandex_auth_url,
    load_yandex_credentials,
    parse_figma_public_url,
    parse_yandex_wiki_url,
    read_yandex_wiki_api_context,
    resolve_figma_public,
    resolve_supported_links,
    resolve_yandex_wiki_browser_diagnostic,
    resolve_yandex_wiki_readiness,
    resolve_yandex_wiki_with_recovery,
    select_yandex_wiki_channel,
    yandex_wiki_slug,
)


def _write_env(tmp_path: Path, content: str) -> Path:
    env_path = tmp_path / ".env"
    env_path.write_text(content, encoding="utf-8")
    return env_path


def test_wiki_cli_requires_rest_credentials_without_browser_fallback(tmp_path: Path) -> None:
    env_path = _write_env(tmp_path, "yandex_login=example\nyandex_password=example\n")
    script = Path(__file__).resolve().parents[1] / "yandex_wiki_read.py"
    result = subprocess.run(
        [sys.executable, str(script), "--mode", "readiness", "--env-path", str(env_path)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "[AUTH]" in result.stdout


def test_yandex_channel_prefers_complete_oauth_pair(tmp_path: Path) -> None:
    env_path = _write_env(
        tmp_path,
        "yandex_wiki_oauth_token=oauth-secret\n"
        "yandex_wiki_org_id=org-secret\n"
        "yandex_login=qa@example.test\n"
        "yandex_password=browser-secret\n",
    )

    assert select_yandex_wiki_channel(env_path) is YandexWikiChannel.PUBLIC_API


@pytest.mark.parametrize(
    "partial_oauth",
    [
        "yandex_wiki_oauth_token=oauth-secret\n",
        "yandex_wiki_org_id=org-secret\n",
    ],
)
def test_yandex_channel_rejects_partial_oauth_without_browser_fallback(
    tmp_path: Path,
    partial_oauth: str,
) -> None:
    env_path = _write_env(
        tmp_path,
        partial_oauth
        + "yandex_login=qa@example.test\n"
        + "yandex_password=browser-secret\n",
    )

    with pytest.raises(LinkedContextError) as captured:
        select_yandex_wiki_channel(env_path)

    assert captured.value.failure_kind is LinkedFailureKind.AUTH
    assert "oauth-secret" not in str(captured.value)
    assert "browser-secret" not in str(captured.value)


def test_yandex_channel_uses_browser_for_login_password_pair(
    tmp_path: Path,
) -> None:
    env_path = _write_env(
        tmp_path,
        "yandex_login=qa@example.test\n"
        "yandex_password=browser-secret\n",
    )

    assert select_yandex_wiki_channel(env_path) is YandexWikiChannel.BROWSER_READONLY


def test_yandex_channel_requires_one_complete_credential_pair(
    tmp_path: Path,
) -> None:
    env_path = _write_env(tmp_path, "yandex_login=qa@example.test\n")

    with pytest.raises(LinkedContextError) as captured:
        select_yandex_wiki_channel(env_path)

    assert captured.value.failure_kind is LinkedFailureKind.AUTH


def test_yandex_wiki_target_and_auth_hosts_are_exactly_allowlisted() -> None:
    target = parse_yandex_wiki_url(
        "https://wiki.example.internal/homepage/slider/sloi/?token=secret#fragment"
    )

    assert target.kind is LinkKind.YANDEX_WIKI
    assert target.canonical_url == (
        "https://wiki.example.internal/homepage/slider/sloi/"
    )
    assert is_allowed_yandex_auth_url(
        "https://auth.cloud.yandex.ru/oauth/authorize?state=secret"
    )
    assert not is_allowed_yandex_auth_url(
        "https://evil.example/oauth/authorize"
    )
    with pytest.raises(LinkedContextError, match="allowlist"):
        parse_yandex_wiki_url("https://wiki.example.internal.evil.example/page/")


def test_yandex_credentials_are_loaded_from_env_and_redacted(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_login=qa@example.test\n"
        "yandex_password=private-password\n",
        encoding="utf-8",
    )

    credentials = load_yandex_credentials(env_path)

    assert str(credentials.login) == "qa@example.test"
    assert str(credentials.password) == "private-password"
    assert "qa@example.test" not in repr(credentials)
    assert "private-password" not in repr(credentials)


def test_yandex_wiki_api_credentials_default_to_360_header_and_are_redacted(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_wiki_oauth_token=private-oauth-token\n"
        "yandex_wiki_org_id=private-org-id\n",
        encoding="utf-8",
    )

    credentials = load_yandex_wiki_api_credentials(env_path)

    assert credentials.org_header == "X-Org-Id"
    assert str(credentials.oauth_token) == "private-oauth-token"
    assert str(credentials.org_id) == "private-org-id"
    assert "private-oauth-token" not in repr(credentials)
    assert "private-org-id" not in repr(credentials)


def test_yandex_wiki_cloud_org_header_requires_explicit_config(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_wiki_oauth_token=private-oauth-token\n"
        "yandex_wiki_org_id=private-org-id\n"
        "yandex_wiki_org_header=X-Cloud-Org-Id\n",
        encoding="utf-8",
    )

    credentials = load_yandex_wiki_api_credentials(env_path)

    assert credentials.org_header == "X-Cloud-Org-Id"


def test_yandex_wiki_slug_drops_query_and_rejects_path_traversal() -> None:
    assert yandex_wiki_slug(
        "https://wiki.example.internal/homepage/slider/sloi/?token=secret#fragment"
    ) == "homepage/slider/sloi"

    for unsafe_url in (
        "https://wiki.example.internal/homepage/../secret/",
        "https://wiki.example.internal/homepage/%2e%2e/secret/",
        "https://wiki.example.internal/homepage/%2Fsecret/",
    ):
        with pytest.raises(LinkedContextError) as captured:
            yandex_wiki_slug(unsafe_url)
        assert captured.value.failure_kind is LinkedFailureKind.ACCESS


@pytest.mark.parametrize("body", ["Требования к слоям", "Раздел требований\n" * 4000 + "Конец страницы"])
def test_yandex_wiki_api_uses_only_get_and_redacts_secrets(
    tmp_path: Path,
    body: str,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_wiki_oauth_token=private-oauth-token\n"
        "yandex_wiki_org_id=private-org-id\n",
        encoding="utf-8",
    )
    calls: list[dict[str, object]] = []

    def transport(**kwargs: object) -> YandexWikiApiResponse:
        calls.append(kwargs)
        return YandexWikiApiResponse(
            status=200,
            payload={
                "title": "Слои",
                "content": body,
                "slug": "homepage/slider/sloi",
                "updatedAt": "2026-07-30T12:00:00Z",
            },
        )

    context = read_yandex_wiki_api_context(
        url="https://wiki.example.internal/homepage/slider/sloi/?secret=value",
        env_path=env_path,
        transport=transport,
    )

    assert len(calls) == 1
    assert calls[0]["method"] == "GET"
    assert calls[0]["url"] == (
        "https://api.wiki.yandex.net/v1/pages?"
        "slug=homepage%2Fslider%2Fsloi&fields=content"
    )
    assert calls[0]["headers"] == {
        "Authorization": "OAuth private-oauth-token",
        "X-Org-Id": "private-org-id",
        "Accept": "application/json",
    }
    assert context == {
        "kind": "YANDEX_WIKI",
        "url": "https://wiki.example.internal/homepage/slider/sloi/",
        "authenticated": True,
        "channel": "yandex-wiki-public-api-v1",
        "title": "Слои",
        "body": body,
        "slug": "homepage/slider/sloi",
        "updated": "2026-07-30T12:00:00Z",
    }
    assert "private-oauth-token" not in repr(context)
    assert "private-org-id" not in repr(context)


@pytest.mark.parametrize(
    ("status", "expected_kind"),
    [
        (401, LinkedFailureKind.AUTH),
        (403, LinkedFailureKind.ACCESS),
        (404, LinkedFailureKind.INCOMPLETE_CONTEXT),
        (503, LinkedFailureKind.CONNECTIVITY),
    ],
)
def test_yandex_wiki_api_maps_status_to_typed_failure(
    tmp_path: Path,
    status: int,
    expected_kind: LinkedFailureKind,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_wiki_oauth_token=private-oauth-token\n"
        "yandex_wiki_org_id=private-org-id\n",
        encoding="utf-8",
    )

    with pytest.raises(LinkedContextError) as captured:
        read_yandex_wiki_api_context(
            url=YANDEX_WIKI_HOMEPAGE,
            env_path=env_path,
            transport=lambda **_: YandexWikiApiResponse(
                status=status,
                payload={},
            ),
        )

    assert captured.value.failure_kind is expected_kind
    assert "private-oauth-token" not in str(captured.value)
    assert "private-org-id" not in str(captured.value)


def test_yandex_wiki_api_rejects_empty_or_malformed_content(
    tmp_path: Path,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "yandex_wiki_oauth_token=private-oauth-token\n"
        "yandex_wiki_org_id=private-org-id\n",
        encoding="utf-8",
    )

    with pytest.raises(LinkedContextError) as captured:
        read_yandex_wiki_api_context(
            url=YANDEX_WIKI_HOMEPAGE,
            env_path=env_path,
            transport=lambda **_: YandexWikiApiResponse(
                status=200,
                payload={"title": "Homepage", "content": ""},
            ),
        )

    assert captured.value.failure_kind is LinkedFailureKind.INCOMPLETE_CONTEXT


def _wiki_context() -> dict[str, object]:
    return {
        "kind": "YANDEX_WIKI",
        "url": "https://wiki.example.internal/homepage/slider/sloi/",
        "authenticated": True,
        "title": "Заголовок",
        "body": "Требования к слоям",
        "updated": None,
    }


def test_yandex_resolver_bootstraps_and_retries_exactly_once(
    tmp_path: Path,
) -> None:
    calls = {"read": 0, "bootstrap": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        if calls["read"] == 1:
            raise LinkedContextError(
                LinkedFailureKind.AUTH,
                "YANDEX AUTH REFRESH REQUIRED",
            )
        return _wiki_context()

    def bootstrap(**_: object) -> Path:
        calls["bootstrap"] += 1
        return tmp_path / "yandex-state.json"

    result = resolve_yandex_wiki_browser_diagnostic(
        url=_wiki_context()["url"],
        env_path=tmp_path / ".env",
        state_path=tmp_path / "yandex-state.json",
        read_context=read_context,
        bootstrap=bootstrap,
    )

    assert result.recovery == "credentials_bootstrap"
    assert result.context["title"] == "Заголовок"
    assert calls == {"read": 2, "bootstrap": 1}


def test_unified_yandex_resolver_uses_browser_channel_with_secure_recovery(
    tmp_path: Path,
) -> None:
    env_path = _write_env(
        tmp_path,
        "yandex_login=qa@example.test\n"
        "yandex_password=browser-secret\n",
    )
    calls = {"read": 0, "bootstrap": 0, "api": 0}

    def browser_read(**_: object) -> dict[str, object]:
        calls["read"] += 1
        if calls["read"] == 1:
            raise LinkedContextError(
                LinkedFailureKind.AUTH,
                "YANDEX AUTH REFRESH REQUIRED",
            )
        return _wiki_context()

    def browser_bootstrap(**_: object) -> Path:
        calls["bootstrap"] += 1
        return tmp_path / "yandex-state.json"

    def api_read(**_: object) -> dict[str, object]:
        calls["api"] += 1
        raise AssertionError("API channel не должен вызываться")

    result = resolve_yandex_wiki_with_recovery(
        url=str(_wiki_context()["url"]),
        env_path=env_path,
        state_path=tmp_path / "yandex-state.json",
        api_read_context=api_read,
        browser_read_context=browser_read,
        browser_bootstrap=browser_bootstrap,
    )

    assert result.recovery == "credentials_bootstrap"
    assert result.context["channel"] == "yandex-wiki-browser-readonly"
    assert calls == {"read": 2, "bootstrap": 1, "api": 0}


@pytest.mark.parametrize(
    "failure_kind",
    [LinkedFailureKind.AUTH, LinkedFailureKind.ACCESS],
)
def test_oauth_auth_or_access_failure_never_falls_back_to_browser(
    tmp_path: Path,
    failure_kind: LinkedFailureKind,
) -> None:
    env_path = _write_env(
        tmp_path,
        "yandex_wiki_oauth_token=oauth-secret\n"
        "yandex_wiki_org_id=org-secret\n"
        "yandex_login=qa@example.test\n"
        "yandex_password=browser-secret\n",
    )
    calls = {"api": 0, "browser": 0, "bootstrap": 0}

    def api_read(**_: object) -> dict[str, object]:
        calls["api"] += 1
        raise LinkedContextError(
            failure_kind,
            "OAuth rejected",
        )

    with pytest.raises(LinkedContextError) as captured:
        resolve_yandex_wiki_with_recovery(
            url=str(_wiki_context()["url"]),
            env_path=env_path,
            state_path=tmp_path / "yandex-state.json",
            api_read_context=api_read,
            browser_read_context=lambda **_: calls.__setitem__(
                "browser", calls["browser"] + 1
            ),
            browser_bootstrap=lambda **_: calls.__setitem__(
                "bootstrap", calls["bootstrap"] + 1
            ),
        )

    assert captured.value.failure_kind is failure_kind
    assert calls == {"api": 1, "browser": 0, "bootstrap": 0}
    assert "oauth-secret" not in str(captured.value)
    assert "browser-secret" not in str(captured.value)


def test_yandex_readiness_uses_exact_homepage_and_secure_state(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, object]] = []

    def resolver(**kwargs: object) -> LinkedResolution:
        calls.append(kwargs)
        return LinkedResolution(
            context={
                "kind": "YANDEX_WIKI",
                "url": YANDEX_WIKI_HOMEPAGE,
                "authenticated": True,
                "channel": "yandex-wiki-browser-readonly",
                "title": "Wiki",
                "body": "Homepage",
                "updated": None,
            },
            recovery="not_needed",
        )

    result = resolve_yandex_wiki_readiness(
        env_path=tmp_path / ".env",
        state_path=tmp_path / "yandex-state.json",
        resolver=resolver,
    )

    assert result.context["url"] == YANDEX_WIKI_HOMEPAGE
    assert result.context["channel"] == "yandex-wiki-browser-readonly"
    assert calls == [
        {
            "url": YANDEX_WIKI_HOMEPAGE,
            "env_path": tmp_path / ".env",
            "state_path": tmp_path / "yandex-state.json",
        }
    ]


@pytest.mark.parametrize(
    "failure_kind",
    [
        LinkedFailureKind.CONNECTIVITY,
        LinkedFailureKind.INCOMPLETE_CONTEXT,
    ],
)
def test_yandex_resolver_stops_after_one_bounded_read_retry(
    tmp_path: Path,
    failure_kind: LinkedFailureKind,
) -> None:
    calls = {"read": 0}

    def read_context(**_: object) -> dict[str, object]:
        calls["read"] += 1
        raise LinkedContextError(failure_kind, "bounded failure")

    with pytest.raises(LinkedContextError) as captured:
        resolve_yandex_wiki_browser_diagnostic(
            url=_wiki_context()["url"],
            env_path=tmp_path / ".env",
            state_path=tmp_path / "yandex-state.json",
            read_context=read_context,
            bootstrap=lambda **_: tmp_path / "yandex-state.json",
        )

    assert captured.value.failure_kind is failure_kind
    assert calls["read"] == 2


def test_figma_public_contract_rejects_login_gated_content_as_access() -> None:
    target = parse_figma_public_url(
        "https://www.figma.com/design/ABC123/Slider?node-id=1-2"
    )
    calls = {"read": 0}

    def reader(**_: object) -> dict[str, object]:
        calls["read"] += 1
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            "public content недоступен",
        )

    with pytest.raises(LinkedContextError) as captured:
        resolve_figma_public(url=target.canonical_url, reader=reader)

    assert target.kind is LinkKind.FIGMA
    assert target.canonical_url == "https://www.figma.com/design/ABC123/Slider"
    assert captured.value.failure_kind is LinkedFailureKind.ACCESS
    assert calls["read"] == 1


def test_figma_cdn_403_is_blocked_instead_of_resolved(tmp_path: Path) -> None:
    link = {
        "id": "LINK-001",
        "kind": "FIGMA",
        "url": "https://www.figma.com/design/ABC123/Slider?node-id=1-2",
        "host": "www.figma.com",
        "provenance": ["description"],
    }

    def reader(**_: object) -> dict[str, object]:
        return {
            "title": "ERROR: The request could not be satisfied",
            "text": "403 ERROR\nThe request could not be satisfied. Request blocked.",
            "pages": [],
            "frames": [],
        }

    result = resolve_supported_links(
        [link],
        env_path=tmp_path / ".env",
        figma_resolver=lambda **kwargs: resolve_figma_public(
            **kwargs, reader=reader
        ),
    )

    assert result[0]["status"] == "BLOCKED"
    assert result[0]["failure_kind"] == "ACCESS"
    assert "context" not in result[0]


def test_supported_link_resolution_records_resolved_blocked_and_skipped(
    tmp_path: Path,
) -> None:
    links = [
        {
            "id": "LINK-001",
            "kind": "YANDEX_WIKI",
            "url": "https://wiki.example.internal/homepage/slider/sloi/",
            "host": "wiki.example.internal",
            "provenance": ["description"],
        },
        {
            "id": "LINK-002",
            "kind": "FIGMA",
            "url": "https://www.figma.com/design/ABC123/Slider",
            "host": "www.figma.com",
            "provenance": ["comments[0]"],
        },
        {
            "id": "LINK-003",
            "kind": "OTHER",
            "url": "https://docs.example.test/specification.pdf",
            "host": "docs.example.test",
            "provenance": ["attachments[0].href"],
        },
    ]

    order: list[str] = []

    def yandex_readiness(**_: object) -> LinkedResolution:
        order.append("readiness")
        return LinkedResolution(context=_wiki_context(), recovery="not_needed")

    def yandex_resolver(**_: object) -> LinkedResolution:
        order.append("task")
        return LinkedResolution(context=_wiki_context(), recovery="not_needed")

    def figma_resolver(**_: object) -> LinkedResolution:
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            "public content требует login",
        )

    resolved = resolve_supported_links(
        links,
        env_path=tmp_path / ".env",
        yandex_state_path=tmp_path / "yandex-state.json",
        yandex_resolver=yandex_resolver,
        yandex_readiness=yandex_readiness,
        figma_resolver=figma_resolver,
    )

    assert order == ["readiness", "task"]
    assert [item["status"] for item in resolved] == [
        "RESOLVED",
        "BLOCKED",
        "SKIPPED_UNSUPPORTED",
    ]
    assert resolved[0]["context"]["body"] == "Требования к слоям"
    assert resolved[1]["failure_kind"] == "ACCESS"
    assert "context" not in resolved[1]
    assert "context" not in resolved[2]
