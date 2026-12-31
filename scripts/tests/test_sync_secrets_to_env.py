from pathlib import Path


def test_sync_secrets_default_env_path_is_outside_repo_docs():
    script = Path("scripts/sync-secrets-to-env.js").read_text(encoding="utf-8")

    assert "docs/.env" not in script
    assert ".codex" in script
    assert "local-secrets.env" in script
    assert "CODEXCLI_SECRETS_ENV" in script
