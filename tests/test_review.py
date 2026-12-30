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

    def posts(self, answer, github_works=True, owners="true"):
        """What was sent to GitHub for this answer, and whether the check is green. The log is in self.log."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "gh").write_text(f'#!/bin/bash\necho "$*" >>"{root}/calls"\nlast="${{@: -1}}"\ncat "${{last#body=@}}" >>"{root}/calls"\nexit {int(not github_works)}\n')
            (root / "gh").chmod(0o755)
            (root / "calls").touch()
            (root / "answer.json").write_text(answer if isinstance(answer, str) else json.dumps(answer))
            job = subprocess.run(["/bin/bash", str(GITHUB / "answer.sh"), str(root / "answer.json"), "7", "abc123", owners], capture_output=True, text=True,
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

    def test_on_the_request_of_somebody_else_it_only_comments(self):
        for owners in ("false", "", "null"):  # their text could have talked the agent into it
            with self.subTest(owners=owners):
                for verdict, first in (("approve", "Nothing to repair found."), ("request_changes", "Something has to be repaired.")):
                    sent, green = self.posts(self.answer(verdict), owners=owners)
                    self.assertIn("event=COMMENT", sent)  # a request for changes would block the repaired change too
                    self.assertIn(first, sent)
                    self.assertIn("Adds a role.", sent)
                    self.assertTrue(green)  # started by hand, the check stands on main and not on the change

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
        folders = {step["with"]["path"]: step["with"].get("ref") for step in self.job["steps"] if "checkout" in step.get("uses", "")}
        self.assertEqual(folders, {"main": None, "change": "${{ steps.request.outputs.commit }}"})  # without `ref` it is main

    def test_the_agent_can_only_read(self):
        command = next(step["run"] for step in self.job["steps"] if "claude -p" in step.get("run", ""))
        self.assertIn('--tools "Read,Grep,Glob" --disallowedTools "Read(//proc/**)"', command)  # /proc holds the token
        self.assertIn("--safe-mode --setting-sources user", command)  # no settings and no instructions from the change
        self.assertEqual(self.job["permissions"], {"contents": "read", "pull-requests": "write"})
        self.assertEqual(list(WORKFLOWS["review.yml"]["jobs"]), ["review"])

    def test_a_stranger_cannot_stop_the_review_the_owner_started(self):
        self.assertIn("github.event_name", WORKFLOWS["review.yml"]["concurrency"]["group"])

    def test_the_change_cannot_hide_its_lines(self):
        for name, attributes, start in (("attributes", "* -diff\n", b""), ("zero character", "", b"# \0\n")):  # git takes both for a binary file
            with self.subTest(name):
                diff = self.read_by_the_agent(attributes, start + b"a dangerous line\n")
                self.assertIn("+a dangerous line", diff)
                self.assertNotIn("\0", diff)  # the agent might refuse to open it

    def test_the_change_cannot_hide_a_submodule(self):
        diff = self.read_by_the_agent("", b"", submodule="roles/hidden")
        self.assertIn("diff --git a/roles/hidden b/roles/hidden", diff)

    def read_by_the_agent(self, attributes, content, submodule=None):
        step = next(step for step in self.job["steps"] if "change.diff" in step.get("run", "") and "claude" not in step["run"])
        with tempfile.TemporaryDirectory() as tmp:
            change = pathlib.Path(tmp) / "change"
            git = ["git", "-C", str(change), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null"]
            subprocess.run(["git", "init", "-q", str(change)], check=True)
            subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
            base = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
            (change / ".gitattributes").write_text(attributes)
            (change / "role.yml").write_bytes(content)
            if submodule:
                (change / ".gitmodules").write_text(f'[submodule "x"]\n\tpath = {submodule}\n\turl = https://example.com/x\n\tignore = all\n')
            subprocess.run([*git, "add", "-A"], check=True)
            if submodule:
                subprocess.run([*git, "update-index", "--add", "--cacheinfo", f"160000,{base},{submodule}"], check=True)
            subprocess.run([*git, "commit", "-q", "-m", "change"], check=True)
            (pathlib.Path(tmp) / "request.json").write_text(json.dumps({"user": {"login": "stranger"}, "title": "T", "body": None}))
            subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], check=True, cwd=tmp,
                           env={"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "HOME": tmp, "RUNNER_TEMP": tmp, "BASE": base})
            return (pathlib.Path(tmp) / "change.diff").read_text()

    def find(self, number, author="o", repo="o/r"):
        step = next(step for step in self.job["steps"] if step.get("id") == "request")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            request = {"number": 7, "user": {"login": author}, "head": {"sha": "abc", "repo": repo and {"full_name": repo}}, "base": {"sha": "def"},
                       "title": "T", "body": "x\ncommit=evil"}
            (root / "request").write_text(json.dumps(request))
            (root / "gh").write_text(f'#!/bin/bash\necho "$*" >>"{root}/calls"\ncat "{root}/request"\n')
            (root / "gh").chmod(0o755)
            (root / "calls").touch()
            (root / "output").touch()
            job = subprocess.run(["/bin/bash", "-eo", "pipefail", "-c", step["run"]], cwd=root, capture_output=True, text=True,
                                 env={"PATH": f"{root}:/opt/homebrew/bin:/usr/bin:/bin", "NUMBER": number, "GH_REPO": "o/r", "GITHUB_REPOSITORY_OWNER": "o", "RUNNER_TEMP": tmp,
                                      "GITHUB_OUTPUT": str(root / "output")})
            return job.returncode == 0, (root / "calls").read_text(), (root / "output").read_text()

    def test_reads_the_commit_and_its_base(self):
        self.assertEqual(self.find("7"), (True, "api repos/o/r/pulls/7\n", "number=7\ncommit=abc\nbase=def\nowners=true\n"))

    def test_knows_whose_the_change_is(self):
        for author, repo in (("stranger", "o/r"), ("o", "stranger/r"), ("stranger", "stranger/r"), ("stranger", None)):
            with self.subTest(author=author, repo=repo):
                self.assertIn("\nowners=false\n", self.find("7", author, repo)[2])
        answer = next(step for step in self.job["steps"] if "answer.sh" in step.get("run", ""))
        self.assertEqual(answer["env"]["OWNERS"], "${{ steps.request.outputs.owners }}")
        self.assertTrue(answer["run"].endswith('"$COMMIT" "$OWNERS"'))

    def test_refuses_what_is_not_a_number(self):
        for number in ("", "7/merge", "../../x", "7 -X DELETE"):
            with self.subTest(number=number):
                self.assertEqual(self.find(number), (False, "", ""))


if __name__ == "__main__":
    unittest.main()
