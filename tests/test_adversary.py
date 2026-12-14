import io
import json
from pathlib import Path

import adversary as adv

FIX = Path(__file__).parent / "fixtures"


def test_superlite_plan_detected_and_extracted():
    text = (FIX / "superlite_plan.md").read_text()
    assert adv.is_superlite_plan(text)
    items = adv.items_from_superlite(text)
    kinds = [(i["kind"], i["text"]) for i in items]
    assert kinds[0] == ("goal", "`widget export` writes every widget as CSV.")
    assert ("constraint", "Stdlib only.") in kinds and ("constraint", "No network calls.") in kinds
    t1 = next(i for i in items if i["text"] == "T1 csv writer")
    assert "Produces: csv_out.write(rows: list[dict], path: str) -> int" in t1["detail"]
    assert "Owns: src/csv_out.py, tests/test_csv_out.py" in t1["detail"]
    assert any(i["text"] == "T2 cli command" for i in items)


def test_document_criteria_only_under_criteria_headings_plus_checkboxes():
    text = (FIX / "ticket.md").read_text()
    assert not adv.is_superlite_plan(text)
    got = [i["text"] for i in adv.items_from_text(text)]
    assert got == ["A reset link is emailed within 1 minute", "The link expires after 30 minutes",
                   "Old sessions are signed out", "Audit log entry on reset"]


def test_document_without_criteria_falls_back_to_all_bullets():
    got = [i["text"] for i in adv.items_from_text("# x\n\n- one\n- two\n")]
    assert got == ["one", "two"]


def test_contract_from_stdin_writes_contract_and_source(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ADVERSARY_DIR", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.StringIO((FIX / "ticket.md").read_text()))
    assert adv.main(["contract", "-"]) == 0
    c = (tmp_path / "contract.md").read_text()
    assert "# Contract: PROJ-42 Password reset" in c
    assert "- [ ] C2 (criterion) The link expires after 30 minutes" in c
    assert (tmp_path / "source.md").exists() and (tmp_path / ".gitignore").read_text() == "*\n"
    assert "4 items (document)" in capsys.readouterr().out


def test_contract_from_github_issue(fake_gh, tmp_path, capsys):
    (fake_gh / "issue.json").write_text(json.dumps(
        {"title": "Bug", "url": "https://github.com/o/r/issues/3", "body": "## Done when\n- it works",
         "comments": [{"body": "- [ ] also docs"}]}))
    assert adv.main(["contract", "o/r#3"]) == 0
    c = (tmp_path / "state" / "contract.md").read_text()
    assert "C1 (criterion) it works" in c and "C2 (criterion) also docs" in c
    calls = (fake_gh / "calls.log").read_text()
    assert '"--repo", "o/r"' in calls


def test_state_lists_new_feedback_excluding_self_and_empty_reviews(fake_gh, capsys):
    assert adv.main(["state", "--pr", "7"]) == 0
    s = json.loads(capsys.readouterr().out)
    ids = sorted(f["id"] for f in s["new_feedback"])
    assert ids == ["C1", "C2", "IC1", "R1"]  # R2 has no body; IC1 is by the user, unmarked
    assert [t["id"] for t in s["unresolved_threads"]] == ["T1"]
    assert [c["name"] for c in s["checks"]["failing"]] == ["test"]
    assert s["changed_since_mark"] is True


def test_mark_then_state_has_nothing_new(fake_gh, capsys):
    adv.main(["mark", "--pr", "7"])
    capsys.readouterr()
    adv.main(["state", "--pr", "7"])
    s = json.loads(capsys.readouterr().out)
    assert s["new_feedback"] == [] and s["changed_since_mark"] is False


def test_pending_checks_exit_code_tolerated(fake_gh, monkeypatch, capsys):
    (fake_gh / "checks.json").write_text(json.dumps([{"name": "test", "bucket": "pending"}]))
    monkeypatch.setenv("FAKE_CHECKS_EXIT", "8")
    assert adv.main(["state", "--pr", "7"]) == 0
    assert json.loads(capsys.readouterr().out)["checks"]["pending"] == ["test"]


def _wait(argv):
    a = adv.argparse.Namespace(pr="7", interval=1, max=argv)
    return a


def test_wait_returns_on_new_review_comment(fake_gh, capsys):
    adv.main(["mark", "--pr", "7"])
    threads = json.loads((fake_gh / "threads.json").read_text())
    threads["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"][0]["comments"]["nodes"].append(
        {"id": "C9", "author": {"login": "human"}, "body": "and here", "createdAt": "x", "url": "u9"})
    (fake_gh / "threads.1.json").write_text(json.dumps(threads))
    (fake_gh / "advance").write_text("")
    sleeps = []
    rc = adv.cmd_wait(_wait(100), sleep=sleeps.append, clock=lambda: 0)
    out = capsys.readouterr().out
    assert rc == adv.EXIT_CHANGED and "1 new review item" in out


def test_wait_ignores_check_churn_while_ci_runs_then_times_out(fake_gh, capsys):
    (fake_gh / "checks.json").write_text(json.dumps([{"name": "test", "bucket": "pending"}]))
    adv.main(["mark", "--pr", "7"])
    (fake_gh / "checks.1.json").write_text(json.dumps([{"name": "test", "bucket": "pending"},
                                                       {"name": "lint", "bucket": "pass"}]))
    (fake_gh / "advance").write_text("")
    t = iter([0, 0, 5, 5, 10, 10])
    rc = adv.cmd_wait(_wait(4), sleep=lambda s: None, clock=lambda: next(t))
    assert rc == adv.EXIT_TIMEOUT


def test_wait_reports_closed(fake_gh, capsys):
    view = json.loads((fake_gh / "view.json").read_text())
    view["state"] = "MERGED"
    (fake_gh / "view.json").write_text(json.dumps(view))
    rc = adv.cmd_wait(_wait(100), sleep=lambda s: None, clock=lambda: 0)
    assert rc == adv.EXIT_CLOSED


def test_reply_to_thread_and_pr(fake_gh, capsys, monkeypatch):
    real = adv.gh_json
    monkeypatch.setattr(adv, "gh_json", lambda args, ok_codes=(0,): {
        "data": {"addPullRequestReviewThreadReply": {"comment": {"url": "https://x"}}}}
        if "thread=T1" in args else real(args, ok_codes))
    assert adv.main(["reply", "--pr", "7", "--to", "T1", "--body", "Fixed in abc"]) == 0
    assert adv.main(["reply", "--pr", "7", "--to", "pr", "--body", "summary"]) == 0
    assert '"pr", "comment", "7"' in (fake_gh / "calls.log").read_text()


def test_log_appends(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVERSARY_DIR", str(tmp_path))
    adv.main(["log", "--event", "pass", "--data", '{"pr": 7}'])
    adv.main(["log", "--event", "stop"])
    lines = [json.loads(l) for l in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert [l["event"] for l in lines] == ["pass", "stop"] and lines[0]["data"] == {"pr": 7}


def test_own_marked_comments_are_not_feedback_but_user_comments_are(fake_gh, capsys):
    view = json.loads((fake_gh / "view.json").read_text())
    view["comments"].append({"id": "IC2", "author": {"login": "adv-bot"},
                             "body": "Fixed in abc\n\n" + adv.MARKER, "url": "u"})
    (fake_gh / "view.json").write_text(json.dumps(view))
    adv.main(["state", "--pr", "7"])
    ids = [f["id"] for f in json.loads(capsys.readouterr().out)["new_feedback"]]
    assert "IC1" in ids and "IC2" not in ids


def test_edited_comment_is_new_again(fake_gh, capsys):
    adv.main(["mark", "--pr", "7"])
    threads = json.loads((fake_gh / "threads.json").read_text())
    threads["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"][0]["comments"]["nodes"][0]["body"] = "edited"
    (fake_gh / "threads.json").write_text(json.dumps(threads))
    capsys.readouterr()
    adv.main(["state", "--pr", "7"])
    assert [f["id"] for f in json.loads(capsys.readouterr().out)["new_feedback"]] == ["C1"]


def test_truncated_threads_flagged(fake_gh, capsys):
    threads = json.loads((fake_gh / "threads.json").read_text())
    threads["data"]["repository"]["pullRequest"]["reviewThreads"]["pageInfo"] = {"hasNextPage": True}
    (fake_gh / "threads.json").write_text(json.dumps(threads))
    adv.main(["state", "--pr", "7"])
    assert json.loads(capsys.readouterr().out)["truncated"] is True


def test_wait_survives_transient_gh_failure(fake_gh, monkeypatch, capsys):
    adv.main(["mark", "--pr", "7"])
    real, calls = adv.fetch_raw, []
    def flaky(pr):
        calls.append(pr)
        if len(calls) == 1:
            raise RuntimeError("network down")
        raw = real(pr)
        raw["view"]["headRefOid"] = "bbb222"
        return raw
    monkeypatch.setattr(adv, "fetch_raw", flaky)
    assert adv.cmd_wait(_wait(100), sleep=lambda s: None, clock=lambda: 0) == adv.EXIT_CHANGED
    assert "new commits" in capsys.readouterr().out


def test_wait_gives_up_after_repeated_failures(fake_gh, monkeypatch, capsys):
    monkeypatch.setattr(adv, "fetch_raw", lambda pr: (_ for _ in ()).throw(RuntimeError("down")))
    assert adv.cmd_wait(_wait(10**6), sleep=lambda s: None, clock=lambda: 0) == adv.EXIT_ERROR


def test_graphql_owner_repo_sent_as_strings(fake_gh, capsys):
    adv.main(["state", "--pr", "7"])
    log = (fake_gh / "calls.log").read_text()
    assert '"-f", "owner=o", "-f", "repo=r", "-F", "n=7"' in log


def test_reply_body_carries_marker(fake_gh, capsys):
    adv.main(["reply", "--pr", "7", "--to", "pr", "--body", "summary"])
    assert adv.MARKER in (fake_gh / "calls.log").read_text()
