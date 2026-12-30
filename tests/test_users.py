"""Tests of what the role `users` reads from the commands of macOS. Start: python tests/test_users.py"""
import pathlib
import unittest

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.template import Templar, trust_as_template

init_plugin_loader()
DELETE = yaml.safe_load((pathlib.Path(__file__).resolve().parent.parent / "roles/users/tasks/delete.yml").read_text())
MEMBERS = "GroupMembership = (\n    root,\n    bob\n)\n"


def value(text, **var):
    return Templar(loader=DataLoader(), variables=var).template(trust_as_template(text))


class Groups(unittest.TestCase):
    """The groups a deleted account leaves. One that is missed would be inherited by a later account of the same name."""

    def names(self, output):
        text = next(task["ansible.builtin.set_fact"]["users_group_names"] for task in DELETE if "users_group_names" in str(task.get("ansible.builtin.set_fact")))
        return value(text, users_groups={"stdout": output, "stdout_lines": output.splitlines()})

    def test_the_name_ends_at_a_tab_or_at_spaces(self):
        for gap in ("\t\t", "\t", " ", "              "):
            with self.subTest(gap=gap):
                self.assertEqual(self.names(f"admin{gap}{MEMBERS}_developer{gap}{MEMBERS}"), ["admin", "_developer"])

    def test_a_name_with_a_space_stays_whole(self):
        self.assertEqual(self.names(f"Old Friends\t\t{MEMBERS}"), ["Old Friends"])

    def test_no_group(self):
        self.assertEqual(self.names(""), [])

    def test_stops_when_it_cannot_read_them(self):
        stop = next(task["when"] for task in DELETE if "cannot read the groups" in str(task.get("ansible.builtin.fail")))
        for output, names, stops in (("something new\n", [], True), ("", [], False), (f"admin\t\t{MEMBERS}", ["admin"], False)):
            with self.subTest(output=output):
                self.assertEqual(value("{{ " + stop + " }}", users_groups={"stdout": output}, users_group_names=names), stops)
        first_change = next(i for i, task in enumerate(DELETE) if task.get("changed_when") is True)
        self.assertLess(next(i for i, task in enumerate(DELETE) if "cannot read the groups" in str(task)), first_change)

    def test_the_name_is_one_argument(self):
        leave = next(task for task in DELETE if "dseditgroup" in str(task))
        self.assertEqual(leave["ansible.builtin.command"]["argv"][-1], "{{ item }}")


if __name__ == "__main__":
    unittest.main()
