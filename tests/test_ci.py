"""Tests which Mac of GitHub runs which scenario, so that none gets lost. Start: python tests/test_ci.py"""
import json
import pathlib
import subprocess
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
JOBS = CI["jobs"]


class Scenarios(unittest.TestCase):
    def test_a_new_push_stops_the_older_tests_of_the_same_merge_request_only(self):
        self.assertEqual(CI["concurrency"], {"group": "ci-${{ github.event.pull_request.number || github.sha }}", "cancel-in-progress": True})

    def matrix(self, folder):
        """What the job `scenarios` hands over for the scenarios in this folder."""
        step = next(step for step in JOBS["scenarios"]["steps"] if step.get("id") == "find")
        with tempfile.NamedTemporaryFile("r") as output:
            subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], check=True, cwd=folder,
                           env={"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "GITHUB_OUTPUT": output.name})
            return json.loads(output.read().removeprefix("matrix="))["include"]

    def test_every_scenario_runs_exactly_once(self):
        scenarios = [path.parent for path in ROOT.glob("tests/integration/[!_]*/*/converge.yml")]
        wanted = sorted((path.parent.name, path.name) for path in scenarios if not (path / "vm-only").exists())
        self.assertEqual(sorted((mac["role"], name) for mac in self.matrix(ROOT) for name in mac["scenarios"].split()), wanted)

    def test_a_role_shares_one_mac_unless_a_scenario_needs_its_own(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in ("users/a", "users/b", "brew/a", "brew/b", "brew/c", "_selftest/x"):
                (pathlib.Path(tmp) / "tests/integration" / path).mkdir(parents=True)
            for path in ("brew/a/own-mac", "brew/b/own-mac", "brew/c/vm-only"):
                (pathlib.Path(tmp) / "tests/integration" / path).touch()
            self.assertEqual(self.matrix(tmp), [{"role": "brew", "scenarios": "a"}, {"role": "brew", "scenarios": "b"}, {"role": "users", "scenarios": "a b"}])

    def run_on_a_mac(self, broken=""):
        """Runs the scenarios `a b c` with a pretended tests/run.sh; returns whether it is green, what was started and what it said."""
        step = next(step for step in JOBS["integration"]["steps"] if "tests/run.sh" in step.get("run", ""))
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "tests").mkdir()
            (root / "tests/run.sh").write_text(f'#!/bin/bash\necho "$*" >>"{root}/calls"\n[ "$2" = "{broken}" ] && echo "fatal: reason of $2"\nseq 100\n[ "$2" != "{broken}" ]\n')
            (root / "tests/run.sh").chmod(0o755)
            job = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=root, capture_output=True, text=True,
                                 env={"PATH": "/usr/bin:/bin", "ROLE": "users", "SCENARIOS": "a b c", "RUNNER_TEMP": tmp})
            return job.returncode == 0, (root / "calls").read_text().splitlines(), job.stdout

    def test_a_failed_scenario_is_red_and_the_others_still_run(self):
        calls = [f"users {name} --inventory localhost" for name in "abc"]
        self.assertEqual(self.run_on_a_mac()[:2], (True, calls))
        for broken in "abc":
            with self.subTest(broken=broken):
                green, started, said = self.run_on_a_mac(broken)
                self.assertEqual((green, started), (False, calls))
                self.assertIn(f"fatal: reason of {broken}", said.splitlines()[-20:])  # the other scenarios would bury it


if __name__ == "__main__":
    unittest.main()
