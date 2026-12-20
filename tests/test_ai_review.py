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


ENV = {"ANTHROPIC_API_KEY": "k", "BASE_SHA": "b", "HEAD_SHA": "h", "REVIEW_RULES": "rules", "PR_TITLE": "t"}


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


def test_workflow_cannot_be_skipped_past_and_uses_base_branch_rules():
    wf = (ROOT / ".github/workflows/claude-review.yml").read_text()
    job = wf.split("jobs:", 1)[1]
    assert "name: AI review" in job
    assert "\n    if:" not in job                      # a skipped job would count as a passed required check
    assert 'git show "$BASE_SHA:.github/REVIEW_RULES.md"' in wf and 'git show "$BASE_SHA:ci/ai_review.py"' in wf
    assert "pull_request_target" not in wf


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
    pages = {"/pulls/1/comments": [{"body": "x <!-- ai-review-fp:aaaaaaaaaaaa -->"}],
             "/pulls/1/reviews": [{"body": "fallback <!-- ai-review-fp:bbbbbbbbbbbb -->"}, {"body": None}]}
    gh._pages = lambda path: pages[path]
    assert gh.posted_fingerprints() == {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}


def test_a_pr_with_only_skipped_files_says_it_was_not_reviewed():
    gh = FakeGH()
    code = ar.run(ENV, client=FakeClient({}), gh=gh,
                  gather_fn=lambda b, h: ("", {}, ["changed but not shown (generated or binary): data.db"], ""))
    assert code == 0 and "not reviewed" in gh.summaries[0] and "data.db" in gh.summaries[0]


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
