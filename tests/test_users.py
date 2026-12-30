"""Tests of what the role `users` reads from the commands of macOS. Start: python tests/test_users.py"""
import pathlib
import unittest

import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.template import Templar, trust_as_template

init_plugin_loader()
TASKS = pathlib.Path(__file__).resolve().parent.parent / "roles/users/tasks"
DELETE = yaml.safe_load((TASKS / "delete.yml").read_text())
MAIN = yaml.safe_load((TASKS / "main.yml").read_text())
MEMBERS = "GroupMembership = (\n    root,\n    bob\n)\n"
IDS = 'GroupMembers = (\n    "AAAA-1111"\n)\n'


def value(text, **var):
    return Templar(loader=DataLoader(), variables=var).template(trust_as_template(text))


def fact(name, **var):
    return value(next(task["ansible.builtin.set_fact"][name] for task in DELETE if name in task.get("ansible.builtin.set_fact", {})), **var)


def place(text):
    return next(i for i, task in enumerate(DELETE) if text in str(task))


class Names(unittest.TestCase):
    """`dscl . -delete /Users/` without a name deletes every account of the Mac."""

    def refused(self, absent=(), accounts=()):
        task = MAIN[0]
        self.assertIn("not a name of an account", task["ansible.builtin.fail"]["msg"])
        lists = {"users_absent": list(absent), "users_accounts": [{"name": name} for name in accounts]}
        pattern = task["vars"]["users_name_pattern"]
        names = value(task["vars"]["users_names_refused"], users_name_pattern=pattern, **lists)
        return value("{{ " + task["when"] + " }}", users_names_refused=names)

    def test_refuses_what_is_not_a_name(self):
        for name in ("", " ", "a b", "/", "a/b", "../Groups/admin", ".", "..", "-delete", "bob\n", "bob\npasswd", "*"):
            with self.subTest(name=name):
                self.assertTrue(self.refused(absent=["bob", name]))
                self.assertTrue(self.refused(accounts=["bob", name]))

    def test_takes_names(self):
        self.assertFalse(self.refused(absent=["bob", "vm-dev", "_x", "j.doe", "Alice2"], accounts=["ci"]))
        self.assertFalse(self.refused())


class Records(unittest.TestCase):
    """The last look before deleting: at the record itself, not at the name somebody wrote."""

    def stops(self, text, **var):
        at = place(text)
        self.assertLess(at, next(i for i, task in enumerate(DELETE) if task.get("changed_when") is True))
        return value("{{ " + DELETE[at]["when"] + " }}", **var)

    def test_an_account_of_the_system(self):
        for uid, stops in (("0", True), ("-2", True), ("1", True), ("", True), ("499", True), ("500", False), ("501", False)):
            with self.subTest(uid=uid):
                self.assertEqual(self.stops("belongs to the system", users_uid=uid, users_uid_min=500), stops)

    def test_a_guarded_account_under_another_name(self):
        for names, stops in (("RecordName: admin com.apple.idms.appleid.prd.1", True), ("RecordName:\n admin\n Old Admin", True), ("RecordName: bob admin2", False)):
            with self.subTest(names=names):
                found = fact("users_record_names", users_record={"stdout": f"GeneratedUID: AAAA\n{names}\nUniqueID: 501"})
                self.assertEqual(self.stops("is the guarded account", users_record_names=found, users_guarded=["Admin"]), stops)


class Groups(unittest.TestCase):
    """The groups a deleted account leaves. One that is missed would be inherited by a later account of the same name."""

    def found(self, by_name, by_id=""):
        return {"results": [{"stdout": by_name}, {"stdout": by_id}]}

    def names(self, output):
        return fact("users_group_names", users_groups=self.found(output))

    def test_the_name_ends_at_a_tab_or_at_spaces(self):
        for gap in ("\t\t", "\t", " ", "              "):
            with self.subTest(gap=gap):
                self.assertEqual(self.names(f"admin{gap}{MEMBERS}_developer{gap}{MEMBERS}"), ["admin", "_developer"])

    def test_a_name_with_a_space_stays_whole(self):
        self.assertEqual(self.names(f"Old Friends\t\t{MEMBERS}"), ["Old Friends"])

    def test_no_group(self):
        self.assertEqual(self.names(""), [])

    def test_a_group_can_hold_the_account_only_by_its_id(self):
        groups = self.found("", f"Old Friends\t\t{IDS}")
        self.assertEqual(fact("users_group_names", users_groups=groups), [])
        self.assertEqual(fact("users_group_ids", users_groups=groups), ["Old Friends"])

    def test_an_account_without_an_id(self):
        self.assertEqual(fact("users_group_ids", users_groups={"results": [{"stdout": ""}]}), [])

    def test_stops_when_it_cannot_read_them(self):
        stop = DELETE[place("cannot read the groups")]["when"]
        good, odd = f"admin\t\t{MEMBERS}", "something new\n"
        for by_name, by_id, stops in ((odd, "", True), ("", odd, True), (good, odd, True), ("", "", False), (good, f"admin\t\t{IDS}", False)):
            with self.subTest(by_name=by_name, by_id=by_id):
                groups = self.found(by_name, by_id)
                names = {name: fact(name, users_groups=groups) for name in ("users_group_names", "users_group_ids")}
                self.assertEqual(value("{{ " + stop + " }}", users_groups=groups, **names), stops)
        self.assertLess(place("cannot read the groups"), next(i for i, task in enumerate(DELETE) if task.get("changed_when") is True))

    def test_the_name_is_one_argument(self):
        self.assertEqual(DELETE[place("dseditgroup")]["ansible.builtin.command"]["argv"][-1], "{{ item }}")
        self.assertIn("/Groups/{{ item }}", DELETE[place("'/Groups/")]["ansible.builtin.command"]["argv"])


class Home(unittest.TestCase):
    """Removing a home goes through everything in it, also through another disk mounted there."""

    def removable(self, mounts):
        stat = {"exists": True, "isdir": True, "islnk": False, "uid": 555}
        pattern = value(DELETE[place("users_home_removable")]["vars"]["users_mounted_in_home"], users_name="bob")
        return fact("users_home_removable", users_mounted_in_home=pattern, users_name="bob", users_uid="555", users_home_path="/Users/bob", users_home_stat={"stat": stat}, users_mounts={"stdout": mounts})

    def test_a_mounted_disk_keeps_it(self):
        for path in ("/Users/bob", "/Users/bob/disk", "/Users/bob/My (old) disk", "/System/Volumes/Data/Users/bob/disk", "/users/Bob"):
            with self.subTest(path=path):
                self.assertFalse(self.removable(f"/dev/disk3s1 on / (apfs, local)\n/dev/disk9s1 on {path} (apfs, local)\n"))

    def test_disks_elsewhere_do_not(self):
        for path in ("/Volumes/bob", "/Users/bobby", "/Users/alice/Users/bob"):
            with self.subTest(path=path):
                self.assertTrue(self.removable(f"/dev/disk9s1 on {path} (apfs, local)\n"))


if __name__ == "__main__":
    unittest.main()
