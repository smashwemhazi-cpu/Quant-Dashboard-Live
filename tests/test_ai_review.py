"""The AI review gate (ci/ai_review.py): what blocks a merge, what is only shown, and that it fails closed."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ai_review", ROOT / "ci" / "ai_review.py")
ar = importlib.util.module_from_spec(spec)
sys.modules["ai_review"] = ar          # dataclasses look the module up while the file loads
spec.loader.exec_module(ar)

DIFF = """diff --git a/app/db.py b/app/db.py
index 111..222 100644
--- a/app/db.py
+++ b/app/db.py
@@ -10,4 +10,6 @@ def load(c):
     rows = c.execute("SELECT id FROM t").fetchall()
-    return rows
+    for r in rows:
+        c.execute(f"SELECT * FROM u WHERE id = {r[0]}")
+++ counter
     return rows
diff --git a/new.py b/new.py
new file mode 100644
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+x = 1
+y = 2
"""


def finding(sev, line=12, path="app/db.py", title="SQL built from row data", cat="sql_injection"):
    return {"severity": sev, "category": cat, "path": path, "line": line, "title": title,
            "problem": "p", "failure_scenario": "s", "fix": "f"}


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    def __init__(self, data=None, stop="end_turn", text=None):
        body = text if text is not None else json.dumps(data)
        self.msg = SimpleNamespace(stop_reason=stop, stop_details=None,
                                   content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=body)])
        self.kwargs = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kw):
        self.kwargs = kw
        return FakeStream(self.msg)


class FakeGH:
    def __init__(self, seen=()):
        self.seen, self.summaries, self.reviews = set(seen), [], []

    def posted_fingerprints(self):
        return self.seen

    def upsert_summary(self, body):
        self.summaries.append(body)

    def post_review(self, commit, body, comments):
        self.reviews.append((commit, comments))


ENV = {"ANTHROPIC_API_KEY": "k", "BASE_SHA": "b", "HEAD_SHA": "h", "REVIEW_RULES": "rules", "PR_TITLE": "t",
       "PR_NUMBER": "7"}


@pytest.fixture(autouse=True)
def _no_gate_files(monkeypatch):
    """By default the fake PR changes one ordinary file (tests that need gate files override this)."""
    monkeypatch.setattr(ar, "changed_paths", lambda b, h: ["app/db.py"])


def run(data=None, env=None, gh=None, client=None, diff=DIFF):
    gh = gh or FakeGH()
    client = client or FakeClient(data)
    code = ar.run({**ENV, **(env or {})}, client=client, gh=gh, gather_fn=lambda b, h: (diff, {"app/db.py": "x"}, [], diff))
    return code, gh, client


def test_commentable_lines_follow_the_new_file_and_ignore_headers():
    lines = ar.commentable_lines(DIFF)
    assert lines["app/db.py"] == {10, 11, 12, 13, 14}   # context 10, added 11-13 ('+++ counter' is code), context 14
    assert lines["new.py"] == {1, 2}


def test_a_critical_finding_fails_the_check_and_is_posted_inline():
    code, gh, client = run({"summary": "s", "sensitive_areas": [], "findings": [finding("critical")]})
    assert code == 1
    (commit, comments), = gh.reviews
    assert commit == "h" and comments[0]["line"] == 12 and comments[0]["side"] == "RIGHT"
    assert "CRITICAL" in comments[0]["body"] and "Blocked" in gh.summaries[0]
    kw = client.kwargs   # the request: structured JSON, adaptive thinking, fallbacks on
    assert kw["output_config"]["format"]["type"] == "json_schema" and kw["thinking"] == {"type": "adaptive"}
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"


def test_warnings_and_info_are_shown_but_do_not_block():
    data = {"summary": "s", "findings": [finding("warning"), finding("info", line=13, title="other")],
            "sensitive_areas": [{"area": "data", "path": "app/db.py", "note": "reads every user row"}]}
    code, gh, _ = run(data)
    assert code == 0 and len(gh.reviews[0][1]) == 2
    assert "Passed" in gh.summaries[0] and "Touches sensitive areas" in gh.summaries[0]


def test_block_threshold_can_be_raised_to_warnings():
    code, _, _ = run({"summary": "s", "sensitive_areas": [], "findings": [finding("warning")]},
                     env={"AI_REVIEW_BLOCK_ON": "warning"})
    assert code == 1


def test_findings_off_the_diff_go_in_the_summary_and_still_count():
    code, gh, _ = run({"summary": "s", "sensitive_areas": [], "findings": [finding("critical", line=99)]})
    assert code == 1 and not gh.reviews and "Findings outside the changed lines" in gh.summaries[0]


def test_the_same_finding_is_not_posted_twice_on_a_later_push():
    f = ar.parse_findings({"findings": [finding("warning")]})[0]
    code, gh, _ = run({"summary": "s", "sensitive_areas": [], "findings": [finding("warning", line=13)]},
                      gh=FakeGH(seen={f.fingerprint}))
    assert code == 0 and not gh.reviews        # same file, category and title: already on the PR


@pytest.mark.parametrize("client, why", [
    (FakeClient(stop="refusal", text=""), "declined"),
    (FakeClient(stop="max_tokens", text='{"summ'), "cut off"),
    (FakeClient(text="not json"), "not valid JSON"),
])
def test_an_unfinished_review_fails_closed(client, why):
    code, gh, _ = run(client=client)
    assert code == 1 and why in gh.summaries[0] and "Review not completed" in gh.summaries[0]


def test_no_api_key_fails_closed():
    gh = FakeGH()
    assert ar.run({**ENV, "ANTHROPIC_API_KEY": ""}, gh=gh, gather_fn=lambda b, h: (DIFF, {}, [], DIFF)) == 1
    assert "ANTHROPIC_API_KEY" in gh.summaries[0]


def test_a_huge_pr_fails_closed_instead_of_being_truncated(monkeypatch):
    monkeypatch.setattr(ar, "MAX_PROMPT_CHARS", 500)
    code, gh, _ = run({"summary": "s", "sensitive_areas": [], "findings": []})
    assert code == 1 and "too large" in gh.summaries[0]


def test_invalid_findings_are_dropped_not_trusted():
    out = ar.parse_findings({"findings": [finding("CRITICAL"), finding("urgent"), {"severity": "critical"}]})
    assert [f.severity for f in out] == ["critical"]


def test_workflow_cannot_be_skipped_past_and_runs_only_base_branch_code():
    wf = (ROOT / ".github/workflows/claude-review.yml").read_text()
    on = wf.split("\non:", 1)[1].split("\npermissions:", 1)[0]
    job = wf.split("jobs:", 1)[1]
    assert "name: ai-review " in job                  # exactly the required check on main
    assert "\n    if:" not in job                      # a skipped job would count as a passed required check
    # the workflow, reviewer and rules come from the base branch: a PR cannot edit its way past the gate
    assert "pull_request_target:" in on and "pull_request:" not in on.replace("pull_request_target:", "")
    assert "edited]" in on                              # a retarget to main re-runs the review
    assert "\npermissions: {}" in wf and "persist-credentials: false" in job
    # the PR's commits are fetched as data, never checked out (no `ref:` on checkout) or run
    assert "ref:" not in job and "head.ref" not in job
    assert "run: python ci/ai_review.py" in job and "REVIEW_RULES_FILE: .github/REVIEW_RULES.md" in job
    assert "AI_REVIEW_ALLOW_PR: ${{ vars.AI_REVIEW_ALLOW_PR }}" in job


def test_a_pr_that_changes_the_gate_is_blocked_even_if_claude_finds_nothing(monkeypatch):
    monkeypatch.setattr(ar, "changed_paths", lambda b, h: ["app/db.py", ".github/workflows/sneaky.yml"])
    code, gh, _ = run({"summary": "s", "sensitive_areas": [], "findings": []})
    assert code == 1
    assert "Changes the merge gate" in gh.summaries[0] and ".github/workflows/sneaky.yml" in gh.summaries[0]


def test_the_owner_can_allow_one_gate_change_by_pr_number(monkeypatch):
    monkeypatch.setattr(ar, "changed_paths", lambda b, h: ["ci/ai_review.py", ".github/REVIEW_RULES.md"])
    empty = {"summary": "s", "sensitive_areas": [], "findings": []}
    assert run(empty, env={"AI_REVIEW_ALLOW_PR": ENV["PR_NUMBER"]})[0] == 0
    assert run(empty, env={"AI_REVIEW_ALLOW_PR": "999999"})[0] == 1      # another PR's number
    assert run(empty, env={"AI_REVIEW_ALLOW_PR": ""})[0] == 1


@pytest.mark.parametrize("path, gate", [
    (".github/workflows/tests.yml", True), (".github/actions/x/action.yml", True), ("ci/ai_review.py", True),
    (".github/REVIEW_RULES.md", True), ("CODEOWNERS", True), (".github/CODEOWNERS", True),
    ("ci/other.py", False), ("docs/REVIEW_RULES.md", False), ("app/workflows/x.py", False)])
def test_gate_files(path, gate):
    assert bool(ar.GATE_FILES.search(path)) is gate


def test_gather_hides_lockfiles_and_anchors_on_githubs_3_line_context(tmp_path, monkeypatch):
    import subprocess as sp

    def git(*a):
        sp.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t"), git("config", "user.name", "t")
    (tmp_path / "a.py").write_text("".join(f"line{i}\n" for i in range(1, 21)))
    (tmp_path / "poetry.lock").write_text("old\n")
    git("add", "."), git("commit", "-qm", "base")
    (tmp_path / "a.py").write_text("".join(("CHANGED\n" if i == 10 else f"line{i}\n") for i in range(1, 21)))
    (tmp_path / "poetry.lock").write_text("new\n" * 1000)
    git("commit", "-qam", "head")
    monkeypatch.chdir(tmp_path)
    diff, files, notes, anchor_diff = ar.gather("HEAD~1", "HEAD")
    assert "poetry.lock" not in diff and "poetry.lock" not in anchor_diff and "poetry.lock" in notes[-1]
    assert list(files) == ["a.py"]
    assert ar.commentable_lines(anchor_diff)["a.py"] == set(range(7, 14))    # 3 lines either side of line 10
    assert ar.commentable_lines(diff)["a.py"] == set(range(5, 16))           # Claude sees 5


def test_fingerprints_are_read_from_review_bodies_too():
    gh = ar.GitHub.__new__(ar.GitHub)
    gh.pr = 1
    bot = {"login": "github-actions[bot]"}
    pages = {"/pulls/1/comments": [{"body": "x <!-- ai-review-fp:aaaaaaaaaaaa -->", "user": bot}],
             "/pulls/1/reviews": [{"body": "fallback <!-- ai-review-fp:bbbbbbbbbbbb -->", "user": bot},
                                  {"body": None, "user": bot}]}
    gh._pages = lambda path: pages[path]
    assert gh.posted_fingerprints() == {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}


def test_a_pr_with_only_generated_files_passes_and_says_it_was_not_reviewed(monkeypatch):
    monkeypatch.setattr(ar, "changed_paths", lambda b, h: ["poetry.lock"])
    gh = FakeGH()
    code = ar.run(ENV, client=FakeClient({}), gh=gh,
                  gather_fn=lambda b, h: ("", {}, ["changed but not shown (generated or binary): poetry.lock"], ""))
    assert code == 0 and "not reviewed" in gh.summaries[0] and "poetry.lock" in gh.summaries[0]


def test_a_pr_that_only_changes_a_database_or_pickle_is_blocked_without_calling_claude(monkeypatch):
    monkeypatch.setattr(ar, "changed_paths", lambda b, h: ["donna_data/donna_central.db", "models/m.pkl"])
    gh, client = FakeGH(), FakeClient(text="must not be called")
    code = ar.run(ENV, client=client, gh=gh, gather_fn=lambda b, h: ("", {}, ["changed but not shown: x"], ""))
    assert code == 1 and client.kwargs is None
    assert "donna_central.db" in gh.summaries[0] and "m.pkl" in gh.summaries[0]
    allowed = ar.run({**ENV, "AI_REVIEW_ALLOW_PR": "7"}, client=client, gh=FakeGH(),
                     gather_fn=lambda b, h: ("", {}, [], ""))
    assert allowed == 0


@pytest.mark.parametrize("path, opaque", [("a/b.db", True), ("m.PKL", True), ("x.min.js", True), ("d.parquet", True),
                                          ("poetry.lock", False), ("img.png", False), ("app.py", False)])
def test_opaque_files(path, opaque):
    assert bool(ar.OPAQUE_FILES.search(path)) is opaque
    assert bool(ar.SKIP_FILES.search(path)) is (opaque or path in ("poetry.lock", "img.png"))


def test_only_the_bots_own_comments_are_read_back():
    gh = ar.GitHub.__new__(ar.GitHub)
    gh.pr, gh.bot, calls = 1, "github-actions[bot]", []
    forged = {"id": 1, "body": ar.MARKER + "\n✅ Passed", "user": {"login": "someone"}}
    real = {"id": 2, "body": ar.MARKER + "\nold", "user": {"login": "github-actions[bot]"}}
    pages = {"/issues/1/comments": [real, forged],
             "/pulls/1/comments": [{"body": "<!-- ai-review-fp:cccccccccccc -->", "user": {"login": "someone"}}],
             "/pulls/1/reviews": []}
    gh._pages = lambda path: pages[path]
    gh._call = lambda method, path, **kw: calls.append((method, path))
    gh.upsert_summary("new")
    assert calls == [("PATCH", "/issues/comments/2")]       # the bot's comment, not the forged later one
    assert gh.posted_fingerprints() == set()                  # a forged fingerprint cannot hide a finding


def test_a_failed_summary_post_does_not_stop_the_inline_comments():
    class Flaky(FakeGH):
        def upsert_summary(self, body):
            raise RuntimeError("403")
    gh = Flaky()
    code, _, _ = run({"summary": "s", "sensitive_areas": [], "findings": [finding("warning")]}, gh=gh)
    assert code == 0 and len(gh.reviews) == 1


def test_non_utf8_files_do_not_crash_the_review(tmp_path, monkeypatch):
    import subprocess as sp

    def git(*a):
        sp.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t"), git("config", "user.name", "t")
    (tmp_path / "x.txt").write_text("a\n")
    git("add", "."), git("commit", "-qm", "base")
    (tmp_path / "x.txt").write_bytes("caf\xe9 cr\xe8me\n".encode("latin-1"))
    git("commit", "-qam", "head")
    monkeypatch.chdir(tmp_path)
    _, files, _, _ = ar.gather("HEAD~1", "HEAD")
    assert "x.txt" in files and "\ufffd" in files["x.txt"]


REAL_CHANGED_PATHS = ar.changed_paths   # saved at import, before the autouse fixture replaces it


def test_changed_paths_sees_renames_and_deletes_of_gate_files(tmp_path, monkeypatch):
    import subprocess as sp

    def git(*a):
        sp.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t"), git("config", "user.name", "t")
    (tmp_path / ".github/workflows").mkdir(parents=True)
    (tmp_path / ".github/workflows/claude-review.yml").write_text("name: x\n")
    (tmp_path / ".github/workflows/tests.yml").write_text("name: y\n")
    git("add", "."), git("commit", "-qm", "base")
    (tmp_path / "docs").mkdir()
    git("mv", ".github/workflows/claude-review.yml", "docs/old-review.yml")    # moved out of the way
    git("rm", "-q", ".github/workflows/tests.yml")
    git("commit", "-qm", "head")
    monkeypatch.chdir(tmp_path)
    paths = REAL_CHANGED_PATHS("HEAD~1", "HEAD")
    gates = {f.path for f in ar.gate_findings(paths, "7", "")}
    assert gates == {".github/workflows/claude-review.yml", ".github/workflows/tests.yml"}
