import importlib.util
import subprocess
from pathlib import Path


MODULE = Path(__file__).parents[1] / "resolve-branch-head.py"
SPEC = importlib.util.spec_from_file_location("resolve_branch_head", MODULE)
resolve_branch_head = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(resolve_branch_head)

SHA_OLD = "8640fef830264b5b4925560daf1601a3cd4e6ba0"
SHA_NEW = "e9e8cc01c2bc6cad9bebe5344585f542d4485ee2"


def test_normalize_branch_strips_known_prefixes():
    assert resolve_branch_head.normalize_branch("origin/t_27022_updated") == "t_27022_updated"
    assert resolve_branch_head.normalize_branch("refs/remotes/origin/t_27022_updated") == "t_27022_updated"
    assert resolve_branch_head.normalize_branch("refs/heads/stage") == "stage"
    assert resolve_branch_head.normalize_branch("stage") == "stage"


def test_parse_ls_remote_ignores_noise():
    text = f"{SHA_NEW}\trefs/remotes/origin/t_27022_updated\nnot-a-sha\trefs/heads/x\n"
    assert resolve_branch_head.parse_ls_remote(text) == {
        "refs/remotes/origin/t_27022_updated": SHA_NEW
    }


def test_resolve_head_prefers_heads_over_nonstandard_namespace():
    refs = {
        f"refs/remotes/origin/task": SHA_OLD,
        f"refs/heads/task": SHA_NEW,
    }
    assert resolve_branch_head.resolve_head(refs, "task") == ("refs/heads/task", SHA_NEW)


def test_resolve_head_supports_nonstandard_namespace():
    refs = {f"refs/remotes/origin/t_27022_updated": SHA_NEW}
    assert resolve_branch_head.resolve_head(refs, "origin/t_27022_updated") == (
        "refs/remotes/origin/t_27022_updated",
        SHA_NEW,
    )


def test_resolve_head_missing_branch():
    assert resolve_branch_head.resolve_head({}, "absent") == (None, None)


def test_compare_local_refs_marks_stale():
    refs = {"refs/heads/task": SHA_NEW}
    local = {"refs/remotes/origin/task": SHA_OLD}
    [item] = resolve_branch_head.compare_local_refs(refs, "task", local)
    assert item["stale"] is True
    assert item["remote_sha"] == SHA_NEW


def test_compare_local_refs_marks_fresh():
    refs = {"refs/remotes/origin/task": SHA_NEW}
    local = {"refs/remotes/origin/task": SHA_NEW}
    [item] = resolve_branch_head.compare_local_refs(refs, "task", local)
    assert item["stale"] is False


def _git(*args, cwd):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_cli_reports_nonstandard_namespace_and_stale_local_ref(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    clone = tmp_path / "clone"
    _git("init", "--bare", "-q", str(remote), cwd=tmp_path)
    _git("init", "-q", str(work), cwd=tmp_path)
    _git("config", "user.email", "qa@example.com", cwd=work)
    _git("config", "user.name", "qa", cwd=work)
    (work / "file.txt").write_text("v1\n", encoding="utf-8")
    _git("add", "file.txt", cwd=work)
    _git("commit", "-q", "-m", "first", cwd=work)
    _git("remote", "add", "origin", str(remote), cwd=work)
    _git("push", "-q", "origin", "HEAD:refs/remotes/origin/t_27022_updated", cwd=work)

    _git("clone", "-q", str(remote), str(clone), cwd=tmp_path)
    _git("config", "user.email", "qa@example.com", cwd=clone)
    _git("config", "user.name", "qa", cwd=clone)
    (clone / "later.txt").write_text("later\n", encoding="utf-8")
    _git("add", "later.txt", cwd=clone)
    _git("commit", "-q", "-m", "later", cwd=clone)
    stale_sha = _git("rev-parse", "HEAD", cwd=clone)
    _git(
        "update-ref",
        "refs/remotes/origin/t_27022_updated",
        stale_sha,
        cwd=clone,
    )

    code = resolve_branch_head.main(
        ["--repo", str(clone), "--json", "t_27022_updated"]
    )
    assert code == 0

    head = _git(
        "--git-dir", str(remote), "rev-parse", "refs/remotes/origin/t_27022_updated", cwd=tmp_path
    )
    _, ref, sha = resolve_branch_head.remote_head(str(clone), "t_27022_updated")
    assert ref == "refs/remotes/origin/t_27022_updated"
    assert sha == head
    assert sha != stale_sha


def test_cli_returns_blocked_for_unknown_branch(tmp_path):
    repo = tmp_path / "repo"
    remote = tmp_path / "empty.git"
    _git("init", "--bare", "-q", str(remote), cwd=tmp_path)
    _git("init", "-q", str(repo), cwd=tmp_path)
    _git("remote", "add", "origin", str(remote), cwd=repo)
    assert resolve_branch_head.main(["--repo", str(repo), "absent"]) == 1
