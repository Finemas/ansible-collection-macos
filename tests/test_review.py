"""Tests of the reviewer: who can reach its token and what it sends to GitHub. Start: python tests/test_review.py"""
import json
import pathlib
import subprocess
import tempfile
import unittest

import yaml

GITHUB = pathlib.Path(__file__).resolve().parent.parent / ".github"
WORKFLOWS = {path.name: yaml.safe_load(path.read_text()) for path in (GITHUB / "workflows").glob("*.yml")}


class Answer(unittest.TestCase):
    """answer.sh turns what the agent wrote into a review."""

    def posts(self, answer, github_works=True):
        """What was sent to GitHub for this answer, and whether the check is green. The log is in self.log."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "gh").write_text(f'#!/bin/bash\necho "$*" >>"{root}/calls"\nlast="${{@: -1}}"\ncat "${{last#body=@}}" >>"{root}/calls"\nexit {int(not github_works)}\n')
            (root / "gh").chmod(0o755)
            (root / "calls").touch()
            (root / "answer.json").write_text(answer if isinstance(answer, str) else json.dumps(answer))
            job = subprocess.run(["/bin/bash", str(GITHUB / "answer.sh"), str(root / "answer.json"), "7", "abc123"], capture_output=True, text=True,
                                 env={"PATH": f"{root}:/opt/homebrew/bin:/usr/bin:/bin", "TMPDIR": tmp})
            self.log = job.stdout
            return (root / "calls").read_text(), job.returncode == 0

    def answer(self, verdict, **extra):
        return {"verdict": verdict, "text": "Adds a role.", **extra}

    def test_approves(self):
        sent, green = self.posts(self.answer("approve"))
        self.assertIn("/pulls/7/reviews", sent)
        self.assertIn("event=APPROVE", sent)
        self.assertIn("commit_id=abc123", sent)  # the commit it read, a later push stays without approval
        self.assertIn("Adds a role.", sent)
        self.assertTrue(green)

    def test_asks_for_changes_and_is_red(self):
        sent, green = self.posts(self.answer("request_changes"))
        self.assertIn("event=REQUEST_CHANGES", sent)
        self.assertIn("commit_id=abc123", sent)
        self.assertFalse(green)
        self.assertIn("Adds a role.", self.log)  # who repairs a red check reads its log

    def test_no_clear_answer_never_approves(self):
        for answer in ("", "approve", "{}", "null", '"approve"', '["approve"]', self.answer("maybe"), self.answer(None), self.answer(["approve"]),
                       {"verdict": "approve"}, self.answer("approve", text=""), self.answer("approve", text=None),
                       json.dumps(self.answer("request_changes")) + json.dumps(self.answer("approve"))):
            with self.subTest(answer=answer):
                self.assertEqual(self.posts(answer), ("", False))

    def test_is_red_when_github_refuses_the_approval(self):
        self.assertFalse(self.posts(self.answer("approve"), github_works=False)[1])


class Token(unittest.TestCase):
    """Anybody may open a merge request here, so none may reach the token or approve itself."""

    def setUp(self):
        self.job = WORKFLOWS["review.yml"]["jobs"]["review"]

    def test_only_the_reviewer_has_a_secret_or_may_write(self):
        for name, workflow in WORKFLOWS.items():
            if name != "review.yml":
                with self.subTest(workflow=name):
                    self.assertEqual(workflow["permissions"], {"contents": "read"})
                    self.assertNotIn("secrets.", str(workflow))
                    self.assertFalse([job for job in workflow["jobs"].values() if "permissions" in job])

    def test_it_is_always_taken_from_main(self):
        self.assertEqual(set(WORKFLOWS["review.yml"][True]), {"pull_request_target", "workflow_dispatch"})  # YAML reads the key `on` as true
        self.assertEqual(self.job["environment"], {"name": "review", "deployment": False})  # GitHub gives this environment only to main

    def test_starts_by_itself_only_for_the_owner(self):
        self.assertEqual(" ".join(self.job["if"].split()),
                         "github.event_name == 'workflow_dispatch' || (github.event.pull_request.user.login == github.repository_owner"
                         " && github.event.pull_request.head.repo.full_name == github.repository)")

    def test_nothing_from_the_change_is_started(self):
        commands = "\n".join(step.get("run", "") for step in self.job["steps"])
        self.assertIn("main/.github/answer.sh", commands)
        self.assertNotIn("change/", commands)

    def find(self, number):
        step = next(step for step in self.job["steps"] if step.get("id") == "request")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            request = {"number": 7, "head": {"sha": "abc"}, "base": {"sha": "def"}, "title": "T", "body": "x\ncommit=evil"}
            (root / "request").write_text(json.dumps(request))
            (root / "gh").write_text(f'#!/bin/bash\necho "$*" >>"{root}/calls"\ncat "{root}/request"\n')
            (root / "gh").chmod(0o755)
            (root / "calls").touch()
            (root / "output").touch()
            job = subprocess.run(["/bin/bash", "-eo", "pipefail", "-c", step["run"]], cwd=root, capture_output=True, text=True,
                                 env={"PATH": f"{root}:/opt/homebrew/bin:/usr/bin:/bin", "NUMBER": number, "GH_REPO": "o/r", "RUNNER_TEMP": tmp,
                                      "GITHUB_OUTPUT": str(root / "output")})
            return job.returncode == 0, (root / "calls").read_text(), (root / "output").read_text()

    def test_reads_the_commit_and_its_base(self):
        self.assertEqual(self.find("7"), (True, "api repos/o/r/pulls/7\n", "number=7\ncommit=abc\nbase=def\n"))

    def test_refuses_what_is_not_a_number(self):
        for number in ("", "7/merge", "../../x", "7 -X DELETE"):
            with self.subTest(number=number):
                self.assertEqual(self.find(number), (False, "", ""))


if __name__ == "__main__":
    unittest.main()
