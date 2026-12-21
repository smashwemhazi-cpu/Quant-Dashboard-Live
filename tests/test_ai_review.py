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


def test_only_images_are_skipped_and_lockfiles_deletions_vendor_are_reviewed():
    files = [
        {"filename": "poetry.lock", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
        {"filename": "img/logo.png", "status": "added"},
        {"filename": "auth/guard.py", "status": "removed", "patch": "@@ -1 +0,0 @@\n-check()"},
        {"filename": "vendor/lib.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
        {"filename": "src/app.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
    ]
    reviewed, skipped, text = ar.build_diff(files, 10_000)
    assert [fd.path for fd in reviewed] == ["poetry.lock", "auth/guard.py", "vendor/lib.py", "src/app.py"]
    assert skipped == ["img/logo.png (image/PDF/node_modules)"]
    assert "### FILE: auth/guard.py (removed)" in text and "- check()" in text
    assert ar.sensitive_reasons(reviewed[1]) == ["path"]  # deleting auth code is flagged


def test_a_huge_deletion_without_a_patch_is_still_shown_as_deleted():
    f = {"filename": "risk/limits.py", "status": "removed", "deletions": 4000, "changes": 4000}
    reviewed, _, text = ar.build_diff([f], 10_000)
    assert "whole file deleted; 4000 lines" in text and reviewed[0].commentable == set()


@pytest.mark.parametrize("name", ["dist/pkg.whl", "drop/payload.zip", "a/b.tar.gz"])
def test_archives_fail_closed_because_they_can_carry_code(name):
    with pytest.raises(ar.ReviewError, match="no text diff"):
        ar.build_diff([{"filename": name, "status": "added", "additions": 0, "changes": 0}], 10_000)


@pytest.mark.parametrize("name", ["big.py", "models/state.pkl", "data/trades.sqlite"])
def test_a_file_github_sends_without_a_diff_fails_closed(name):
    files = [{"filename": "src/app.py", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"},
             # no patch: too large (GitHub still reports the line counts) or opaque binary
             {"filename": name, "status": "modified", **({"additions": 9000, "changes": 9000} if name.endswith(".py") else {})}]
    with pytest.raises(ar.ReviewError, match="no text diff"):
        ar.build_diff(files, 10_000)


@pytest.mark.parametrize("path,skipped", [
    ("web/node_modules/x/index.js", True), ("docs/chart.png", True), ("docs/report.pdf", True),
    ("build/out.js", False), ("dist/app.js", False), ("vendor/lib.py", False),
    ("tools/build/deploy.py", False), ("img/icon.svg", False), ("static/app.min.js", False),
    ("poetry.lock", False),
])
def test_only_files_that_cannot_carry_code_are_skipped(path, skipped):
    assert ar.should_skip(path) is skipped


def test_a_pr_github_lists_only_partly_fails_closed(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "7")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "abc", "repo": {"full_name": "o/r"}}, "changed_files": 2}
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
            return {"number": 7, "title": "t", "body": "", "head": {"sha": "abc1234def", "repo": {"full_name": "o/r"}}}, {}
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
        {"number": 7, "title": "t", "body": "", "head": {"sha": "abc1234", "repo": {"full_name": "o/r"}}} if p.endswith("/pulls/7")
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


def _env(monkeypatch):
    for k, v in {"GITHUB_TOKEN": "x", "GITHUB_REPOSITORY": "o/r", "PR_NUMBER": "7",
                 "ANTHROPIC_API_KEY": "dummy"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def test_fork_prs_fail_closed_without_spending_on_a_review(monkeypatch, capsys):
    _env(monkeypatch)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "a", "repo": {"full_name": "stranger/r"}}}, {}))
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: pytest.fail("must not pay for a fork review"))
    assert ar.main() == 1
    assert "forks are not auto-reviewed" in capsys.readouterr().out


def test_model_text_cannot_inject_workflow_commands(monkeypatch, capsys):
    _env(monkeypatch)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "a", "repo": {"full_name": "o/r"}}}
        if p.endswith("/pulls/7") else
        [{"filename": "src/x.py", "status": "modified", "patch": PATCH}] if "/files" in p else {}, {}))
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: {"summary": "s", "findings": [
        {"path": "src/x.py", "line": 41, "severity": "warning", "category": "logic",
         "title": "x\n::stop-commands::tok\r\n::error::fake", "explanation": "e", "suggestion": ""}]})
    assert ar.main() == 0
    out = capsys.readouterr().out
    assert not any(line.startswith("::stop-commands") or line.startswith("::error::fake")
                   for line in out.splitlines())
    assert "x%0A::stop-commands::tok%0D%0A::error::fake" in out


def test_inline_fallback_only_on_422_never_after_a_timeout(monkeypatch):
    calls = []

    def fail(status):
        def gh(m, p, t, b=None):
            calls.append(b)
            raise ar.ReviewError("boom", status=status)
        return gh
    finding = [{"path": "a.py", "line": 1, "severity": "warning", "category": "logic",
                "title": "t", "explanation": "e", "suggestion": ""}]
    for status in (None, 502):  # timeout / server error: the first POST may have landed
        calls.clear()
        monkeypatch.setattr(ar, "gh", fail(status))
        with pytest.raises(ar.ReviewError):
            ar.post_review("o/r", 1, "t", "sha", ar.ReviewBody("body", []), finding)
        assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(ar, "gh", fail(422))
    with pytest.raises(ar.ReviewError):
        ar.post_review("o/r", 1, "t", "sha", ar.ReviewBody("body", []), finding)
    assert len(calls) == 2 and "comments" not in calls[1]  # body-only retry


def test_review_body_stays_under_githubs_size_limit():
    many = [f"`f{i}.py` — path" for i in range(5000)]
    body = ar.review_body("s" * 70_000, [], [], many, many, "abcdef1", "m")
    out = body.render()
    assert len(out) <= ar.MAX_BODY and "... and 4975 more" in out


def test_a_huge_lockfile_fails_closed():
    f = {"filename": "poetry.lock", "status": "modified", "additions": 9000, "changes": 9000}
    with pytest.raises(ar.ReviewError, match="lockfile too large"):
        ar.build_diff([f], 10_000)


def test_huge_lockfile_fails_the_check(monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(ar, "gh", lambda m, p, t, b=None: ({}, {}) if m == "POST" else (
        {"number": 7, "title": "t", "body": "", "head": {"sha": "a", "repo": {"full_name": "o/r"}}}
        if p.endswith("/pulls/7") else
        [{"filename": "uv.lock", "status": "modified", "additions": 9000, "changes": 9000}], {}))
    assert ar.main() == 1


def test_long_summary_and_skipped_list_never_push_out_findings():
    loose = [{"path": f"f{i}.py", "line": 1, "severity": "warning", "category": "logic",
              "title": f"w{i}", "explanation": "e" * 300, "suggestion": ""} for i in range(30)]
    loose.append({"path": "z.py", "line": 1, "severity": "critical", "category": "logic",
                  "title": "THE CRITICAL", "explanation": "e", "suggestion": ""})
    skipped = [f"img/{i}.png (image/PDF/node_modules)" + "x" * 200 for i in range(5000)]
    body = ar.review_body("S" * 90_000, loose, loose, [], skipped, "abcdef1", "m").render()
    assert len(body) <= ar.MAX_BODY
    assert "THE CRITICAL" in body and "... and 6 more" in body
    assert body.count("S") < ar.MAX_SUMMARY + 50


def test_422_fallback_puts_inline_findings_before_the_skipped_list(monkeypatch):
    sent = []

    def gh(m, p, t, b=None):
        sent.append(b)
        if len(sent) == 1:
            raise ar.ReviewError("bad anchor", status=422)
        return {}, {}
    monkeypatch.setattr(ar, "gh", gh)
    body = ar.review_body("s", [], [], [], ["a.png (image)"], "abcdef1", "m")
    f = [{"path": "a.py", "line": 3, "severity": "critical", "category": "logic",
          "title": "INLINE", "explanation": "e", "suggestion": ""}]
    ar.post_review("o/r", 1, "t", "sha", body, f)
    final = sent[1]["body"]
    assert final.index("INLINE") < final.index(ar.DETAILS_START) < final.index(ar.FOOTER_START)


def test_workflow_has_no_pr_controlled_trigger():
    import re
    text = (_PATH.parents[1] / "workflows" / "ai-review.yml").read_text()
    # The on: block runs to the next top-level key; blank and comment lines stay inside it.
    block = re.search(r"^on:[ \t]*\n((?:(?:[ \t]+.*|[ \t]*(?:#.*)?)\n)+)", text, re.M).group(1)
    triggers = re.findall(r"^[ \t]+([a-z_]+):", block, re.M)
    triggers = [t for t in triggers if t != "types" and t != "branches" and t != "paths"]
    assert triggers == ["pull_request_target"]


def test_long_findings_fit_without_the_hard_cut(monkeypatch):
    big = [{"path": f"f{i}.py", "line": 1, "severity": "warning", "category": "logic",
            "title": "t" * 300, "explanation": "e" * 20_000, "suggestion": "s" * 5_000} for i in range(40)]
    big[-1]["severity"] = "critical"
    big[-1]["title"] = "LAST CRITICAL"
    body = ar.review_body("S" * 90_000, big, big, [], [], "abcdef1", "m")
    sent = []

    def gh(m, p, t, b=None):
        sent.append(b)
        if len(sent) == 1:
            raise ar.ReviewError("bad anchor", status=422)
        return {}, {}
    monkeypatch.setattr(ar, "gh", gh)
    ar.post_review("o/r", 1, "t", "sha", body, big)
    final = sent[1]["body"]
    assert len(final) <= ar.MAX_BODY and "review truncated" not in final
    assert final.count("LAST CRITICAL") == 2 and ar.FOOTER_START in final


def test_markers_in_model_text_or_file_names_do_not_move_the_cut(monkeypatch):
    quote = f"see {ar.DETAILS_START} and </details> and {ar.FOOTER_START}"
    loose = [{"path": "a.py", "line": 1, "severity": "critical", "category": "logic",
              "title": "KEEP ME", "explanation": quote, "suggestion": ""}]
    # PR-controlled file names that quote the markers, after the real section start
    skipped = [f"img/{ar.DETAILS_START}/{i}.png" + "x" * 3000 for i in range(29)] + [f"{ar.FOOTER_START}.png"]
    body = ar.review_body(quote + "S" * 4000, loose, loose, [], skipped, "abcdef1", "m")
    capped = body.render()
    assert "KEEP ME" in capped and "skipped-files list omitted" in capped
    assert "review truncated" not in capped and capped.endswith(ar.FOOTER)
    sent = []

    def gh(m, p, t, b=None):
        sent.append(b)
        if len(sent) == 1:
            raise ar.ReviewError("bad anchor", status=422)
        return {}, {}
    monkeypatch.setattr(ar, "gh", gh)
    ar.post_review("o/r", 1, "t", "sha", body, [dict(loose[0], title="INLINE ONE")])
    final = sent[1]["body"]
    assert final.index("KEEP ME") < final.index("INLINE ONE") and final.endswith(ar.FOOTER)


# --------------------------------------------------------------------------- gate files

HEAD40 = "abc1234def5678abc1234def5678abc1234def56"  # 40 hex characters


def _gate_run(monkeypatch, files, allow=None):
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("PR_NUMBER", "7")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    if allow is None:
        monkeypatch.delenv("AI_REVIEW_ALLOW_PR", raising=False)
    else:
        monkeypatch.setenv("AI_REVIEW_ALLOW_PR", allow)
    posted = []

    def fake_gh(method, path, token, body=None):
        if path.endswith("/pulls/7"):
            return {"number": 7, "title": "t", "body": "", "head": {"sha": HEAD40, "repo": {"full_name": "o/r"}}}, {}
        if "/files" in path:
            return files, {}
        posted.append(body)
        return {}, {}
    monkeypatch.setattr(ar, "gh", fake_gh)
    monkeypatch.setattr(ar, "ask_claude", lambda *a, **k: {"summary": "s", "findings": []})
    return ar.main(), posted


def test_a_pr_that_adds_a_workflow_is_blocked_even_if_claude_finds_nothing(monkeypatch):
    files = [{"filename": "src/x.py", "status": "modified", "patch": PATCH},
             {"filename": ".github/workflows/sneaky.yml", "status": "added", "patch": "@@ -0,0 +1 @@\n+on: push"}]
    code, posted = _gate_run(monkeypatch, files)
    assert code == 1
    assert "Changes the merge gate" in posted[0]["body"] and ".github/workflows/sneaky.yml" in posted[0]["body"]


def test_deleting_or_renaming_away_a_gate_file_is_blocked_too(monkeypatch):
    files = [{"filename": "old/ai_review.py", "previous_filename": ".github/scripts/ai_review.py",
              "status": "renamed", "additions": 0, "deletions": 0, "changes": 0}]
    code, posted = _gate_run(monkeypatch, files)
    assert code == 1 and ".github/scripts/ai_review.py" in posted[0]["body"]


def test_the_owner_approves_one_gate_change_at_one_commit(monkeypatch):
    files = [{"filename": ".github/scripts/ai_review.py", "status": "modified", "patch": PATCH}]
    assert _gate_run(monkeypatch, files, allow=f"7@{HEAD40}")[0] == 0
    assert _gate_run(monkeypatch, files, allow=f"#7@{HEAD40.upper()}")[0] == 0
    assert _gate_run(monkeypatch, files, allow="7")[0] == 1               # a bare number would cover later pushes
    assert _gate_run(monkeypatch, files, allow=f"7@{HEAD40[:39]}0")[0] == 1  # a different (later) commit
    assert _gate_run(monkeypatch, files, allow=f"7@{HEAD40[:7]}")[0] == 1    # a prefix can be brute-forced
    assert _gate_run(monkeypatch, files, allow=f"8@{HEAD40}")[0] == 1        # another PR
    assert _gate_run(monkeypatch, files, allow="")[0] == 1


def test_the_block_message_tells_the_owner_the_exact_value_to_set(monkeypatch):
    files = [{"filename": ".github/workflows/x.yml", "status": "added", "patch": "@@ -0,0 +1 @@\n+on: push"}]
    code, posted = _gate_run(monkeypatch, files)
    assert code == 1 and f"`7@{HEAD40}`" in posted[0]["body"]


@pytest.mark.parametrize("path, gated", [
    (".github/workflows/tests.yml", True), (".github/actions/x/action.yml", True),
    (".github/scripts/ai_review.py", True), ("CODEOWNERS", True), (".github/CODEOWNERS", True),
    ("bots/ctrader/REVIEW.md", False), ("ci/workflows.py", False), ("docs/x.md", False)])
def test_gate_file_patterns(path, gated):
    assert bool(ar.gate_findings([{"filename": path}], 7, "")) is gated


def test_workflow_reruns_on_retarget_and_passes_the_override():
    text = (_PATH.parents[1] / "workflows" / "ai-review.yml").read_text()
    assert "types: [opened, synchronize, reopened, ready_for_review, edited]" in text
    assert "AI_REVIEW_ALLOW_PR: ${{ vars.AI_REVIEW_ALLOW_PR }}" in text
