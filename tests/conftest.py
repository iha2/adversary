import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "adversary" / "scripts"))

VIEW = {"number": 7, "title": "Add thing", "state": "OPEN", "url": "https://github.com/o/r/pull/7",
        "isDraft": False, "headRefName": "feat", "headRefOid": "aaa111", "baseRefName": "main",
        "mergeable": "MERGEABLE", "reviewDecision": "REVIEW_REQUIRED",
        "reviews": [{"id": "R1", "author": {"login": "copilot-pull-request-reviewer"}, "state": "COMMENTED",
                     "body": "Overall looks fine, see comments"},
                    {"id": "R2", "author": {"login": "human"}, "state": "COMMENTED", "body": ""}],
        "comments": [{"id": "IC1", "author": {"login": "adv-bot"}, "body": "my own note", "url": "u"}]}
THREADS = {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [
    {"id": "T1", "isResolved": False, "isOutdated": False, "path": "src/a.py", "line": 3,
     "comments": {"nodes": [{"id": "C1", "author": {"login": "copilot-pull-request-reviewer"},
                             "body": "None is not handled", "createdAt": "x", "url": "u1"}]}},
    {"id": "T2", "isResolved": True, "isOutdated": False, "path": "src/b.py", "line": 9,
     "comments": {"nodes": [{"id": "C2", "author": {"login": "human"}, "body": "rename", "createdAt": "x",
                             "url": "u2"}]}}]}}}}}
CHECKS = [{"name": "test", "state": "FAILURE", "bucket": "fail", "link": "l"},
          {"name": "lint", "state": "SUCCESS", "bucket": "pass", "link": "l"}]


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    d = tmp_path / "gh"
    bindir = tmp_path / "bin"
    d.mkdir(); bindir.mkdir()
    for name, data in (("view", VIEW), ("threads", THREADS), ("checks", CHECKS)):
        (d / f"{name}.json").write_text(json.dumps(data))
    exe = bindir / "gh"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests' / 'fake_gh.py'} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_DIR", str(d))
    monkeypatch.setenv("ADVERSARY_DIR", str(tmp_path / "state"))
    return d
