"""Offline tests for the AI PR reviewer (.github/scripts/ai_review.py): diff line mapping,
sensitive-area detection, the severity gate and fail-closed behaviour. No network, no SDK."""
import importlib.util
import pathlib
import sys

import pytest

_PATH = pathlib.Path(__file__).resolve().parents[1] / ".github" / "scripts" / "ai_review.py"
_spec = importlib.util.spec_from_file_location("ai_review", _PATH)
ar = importlib.util.module_from_spec(_spec)
sys.modules["ai_review"] = ar  # dataclasses look the module up by name
_spec.loader.exec_module(ar)

PATCH = """@@ -10,4 +10,5 @@ def place(order):
     qty = order.qty
-    px = order.px
+    px = order.limit_px
+    api_key = os.environ["KEY"]
     return send(qty, px)
@@ -40,2 +41,2 @@ def other():
-    a = 1
+    a = 2
     b = 3"""


def test_new_side_lines_are_numbered_and_only_those_are_commentable():
    fd = ar.annotate_patch("bots/broker.py", "modified", PATCH)
    # hunk 1: 10 ctx, 11 +, 12 +, 13 ctx ; hunk 2: 41 +, 42 ctx
    assert fd.commentable == {10, 11, 12, 13, 41, 42}
    assert "    11 +     px = order.limit_px" in fd.annotated
    assert "       -     px = order.px" in fd.annotated  # removed line has no number
    assert fd.sensitive_lines == [12]                     # api_key on an added line


def test_findings_on_lines_outside_the_diff_go_to_the_summary_not_inline():
    fd = ar.annotate_patch("a.py", "modified", PATCH)
    good = {"path": "a.py", "line": 11, "severity": "critical"}
    bad_line = {"path": "a.py", "line": 99, "severity": "warning"}
    bad_path = {"path": "nope.py", "line": 11, "severity": "warning"}
    inline, loose = ar.partition_findings([good, bad_line, bad_path], [fd])
    assert inline == [good] and loose == [bad_line, bad_path]


@pytest.mark.parametrize("severities,passes", [
    ([], True), (["warning"], True), (["warning"] * 5, True),
    (["critical"], False), (["warning", "critical"], False),
])
def test_only_critical_blocks_the_merge(severities, passes):
    assert ar.gate([{"severity": s} for s in severities]) is passes


def test_auth_money_and_data_are_flagged_and_style_files_are_not():
    hit = ar.annotate_patch("bots/kraken/krakenbot/hedge.py", "modified", "@@ -1 +1 @@\n-x\n+y = 1")
    assert ar.sensitive_reasons(hit) == ["path"]
    sql = ar.annotate_patch("app/report.py", "modified",
                            '@@ -1 +1 @@\n-x\n+cur.execute(f"SELECT * FROM t WHERE id={uid}")')
    assert sql.sensitive_lines == [1]
    plain = ar.annotate_patch("README.md", "modified", "@@ -1 +1 @@\n-hello\n+hello world")
    assert ar.sensitive_reasons(plain) == []


def test_lockfiles_binaries_and_deletions_are_skipped_with_a_note():
    files = [
        {"filename": "poetry.lock", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
        {"filename": "img/logo.png", "status": "added"},
        {"filename": "old.py", "status": "removed", "patch": "@@ -1 +0,0 @@\n-x"},
        {"filename": "src/app.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
    ]
    reviewed, skipped, text = ar.build_diff(files, 10_000)
    assert [fd.path for fd in reviewed] == ["src/app.py"]
    assert len(skipped) == 3 and "### FILE: src/app.py" in text


@pytest.mark.parametrize("name", ["big.py", "models/state.pkl", "data/trades.sqlite"])
def test_a_file_github_sends_without_a_diff_fails_closed(name):
    files = [{"filename": "src/app.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
             # no patch: too large (GitHub still reports the line counts) or opaque binary
             {"filename": name, "status": "modified", **({"additions": 9000, "changes": 9000} if name.endswith(".py") else {})}]
    with pytest.raises(ar.ReviewError, match="no text diff"):
        ar.build_diff(files, 10_000)


@pytest.mark.parametrize("path,skipped", [
    ("build/out.js", True), ("dist/app.js", True), ("vendor/lib.py", True),
    ("web/node_modules/x/index.js", True),
    ("tools/build/deploy.py", False), ("src/vendor/exchange_client.py", False),
    ("scripts/dist/release.sh", False),
])
def test_build_dirs_are_skipped_only_at_the_repo_root(path, skipped):
    assert ar.should_skip(path) is skipped


def test_a_pr_github_lists_only_partly_fails_closed(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "7")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "abc"}, "changed_files": 2}
        if p.endswith("/pulls/7") else
        [{"filename": "src/x.py", "status": "modified", "patch": PATCH}], {}))
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: pytest.fail("must not review a partial PR"))
    assert ar.main() == 1
    assert "listed 1 of 2" in capsys.readouterr().out


def test_a_diff_too_large_to_review_whole_fails_closed():
    files = [{"filename": "a.py", "status": "modified", "patch": "@@ -1 +1,2 @@\n-a\n+" + "x" * 500}]
    with pytest.raises(ar.ReviewError, match="split the PR"):
        ar.build_diff(files, 100)


def test_malformed_model_output_fails_closed_instead_of_passing():
    with pytest.raises(ar.ReviewError):
        ar.validate_output({"summary": "ok"})
    with pytest.raises(ar.ReviewError):
        ar.validate_output({"summary": "", "findings": [{"severity": "blocker", "path": "a", "line": 1}]})
    ok = ar.validate_output({"summary": "s", "findings": [
        {"path": "a.py", "line": 1, "severity": "warning", "title": " t ", "explanation": "e"}]})
    assert ok["findings"][0]["title"] == "t" and ok["findings"][0]["category"] == "logic"


def test_missing_api_key_fails_the_check(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert ar.main() == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().out


def test_end_to_end_critical_finding_posts_inline_and_exits_1(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "7")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    posted = []

    def fake_gh(method, path, token, body=None):
        if path.endswith("/pulls/7"):
            return {"number": 7, "title": "t", "body": "", "head": {"sha": "abc1234def"}}, {}
        if "/files" in path:
            return [{"filename": "bots/broker.py", "status": "modified", "patch": PATCH}], {}
        posted.append((method, path, body))
        return {}, {}

    monkeypatch.setattr(ar, "gh", fake_gh)
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: {"summary": "s", "findings": [
        {"path": "bots/broker.py", "line": 11, "severity": "critical", "category": "money_movement",
         "title": "limit price used as market", "explanation": "e", "suggestion": "f"},
        {"path": "bots/broker.py", "line": 41, "severity": "warning", "category": "edge_case",
         "title": "w", "explanation": "e", "suggestion": ""}]})
    assert ar.main() == 1
    (method, path, body), = posted
    assert method == "POST" and path.endswith("/pulls/7/reviews")
    assert body["commit_id"] == "abc1234def" and body["event"] == "COMMENT"
    assert [(c["path"], c["line"], c["side"]) for c in body["comments"]] == [
        ("bots/broker.py", 11, "RIGHT"), ("bots/broker.py", 41, "RIGHT")]
    assert "Merge blocked" in body["body"] and "Sensitive areas" in body["body"]


def test_end_to_end_warnings_only_passes(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "7")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "abc1234"}} if p.endswith("/pulls/7")
        else [{"filename": "src/x.py", "status": "modified", "patch": PATCH}] if "/files" in p else {}, {}))
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: {"summary": "s", "findings": [
        {"path": "src/x.py", "line": 41, "severity": "warning", "category": "performance",
         "title": "w", "explanation": "e", "suggestion": ""}]})
    assert ar.main() == 0


@pytest.mark.parametrize("f", [
    {"filename": "pkg/__init__.py", "status": "added", "additions": 0, "deletions": 0, "changes": 0},
    {"filename": "new/name.py", "status": "renamed", "additions": 0, "deletions": 0, "changes": 0},
    {"filename": "run.sh", "status": "modified", "additions": 0, "deletions": 0, "changes": 0},
])
def test_renames_empty_files_and_chmods_are_skipped_not_blocked(f):
    reviewed, skipped, _ = ar.build_diff([f], 10_000)
    assert reviewed == [] and "no content to review" in skipped[0]


def test_a_binary_data_file_with_zero_reported_lines_still_fails_closed():
    f = {"filename": "models/state.pkl", "status": "modified", "additions": 0, "deletions": 0, "changes": 0}
    with pytest.raises(ar.ReviewError, match="no text diff"):
        ar.build_diff([f], 10_000)


def test_network_errors_become_a_clear_fail_closed_message(monkeypatch):
    import urllib.error

    def boom(*a, **k):
        raise urllib.error.URLError("dns failure")
    monkeypatch.setattr(ar.urllib.request, "urlopen", boom)
    with pytest.raises(ar.ReviewError, match="URLError"):
        ar.gh("GET", "/repos/o/r/pulls/1", "t")
