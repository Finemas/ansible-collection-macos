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


def fact(name, tasks=DELETE, **var):
    return value(next(task["ansible.builtin.set_fact"][name] for task in tasks if name in task.get("ansible.builtin.set_fact", {})), **var)


def place(text, tasks=DELETE):
    return next(i for i, task in enumerate(tasks) if text in str(task))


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

    def test_refuses_the_same_account_twice(self):
        task = MAIN[1]
        self.assertIn("twice", task["ansible.builtin.fail"]["msg"])
        for absent, accounts, stops in ((["bob"], ["ci"], False), (["bob"], ["Bob"], True), (["bob", "bob"], [], True), ([], [], False)):
            with self.subTest(absent=absent, accounts=accounts):
                names = value(task["vars"]["users_names_listed"], users_absent=absent, users_accounts=[{"name": name} for name in accounts])
                self.assertEqual(value("{{ " + task["when"] + " }}", users_names_listed=names), stops)

    def test_takes_names(self):
        self.assertFalse(self.refused(absent=["bob", "vm-dev", "_x", "j.doe", "Alice2"], accounts=["ci"]))
        self.assertFalse(self.refused())


class Guards(unittest.TestCase):
    """The owner must not lose the rights of an administrator, however the list is written."""

    def stops(self, text, **var):
        return value("{{ " + str(MAIN[place(text, MAIN)]["when"]) + " }}", **var)

    def test_who_would_lose_admin(self):
        for admin, loses in ((False, True), ("false", True), ("no", True), (None, True), (True, False), ("true", False), ("yes", False)):
            with self.subTest(admin=admin):
                found = fact("users_nonadmin_names", MAIN, users_accounts=[{"name": "ci"}, {"name": "Admin", "admin": admin}])
                self.assertEqual(found, ["ci", "Admin"] if loses else ["ci"])

    def test_the_case_of_the_name_does_not_matter(self):
        guarded = fact("users_guarded", MAIN, users_guard_accounts=["Jan", ""], users_connection_user="Admin")
        self.assertEqual(guarded, ["jan", "admin"])
        for text in ("Refusing to remove admin from the connection user", "Refusing to remove admin from guarded account"):
            self.assertTrue(self.stops(text, users_connection_user="Admin", users_guarded=guarded, users_nonadmin_names=["aDmin"]))
        for text in ("Refusing to delete the connection user", "Refusing to delete guarded account"):
            self.assertTrue(self.stops(text, users_connection_user="Admin", users_guarded=guarded, users_absent=["aDmin"]))

    def test_an_alias(self):
        task = MAIN[place("written in another way", MAIN)]
        self.assertLess(place("written in another way", MAIN), place("dseditgroup -o edit", MAIN))
        for name, stops in (("boss", True), ("ci", False)):
            with self.subTest(name=name):
                results = [{"item": {"name": "boss"}, "stdout": "RecordName: admin boss\nUniqueID: 501"}, {"item": {"name": "ci"}, "stdout": "RecordName:\n ci\nUniqueID: 502"}]
                found = value(task["vars"]["users_demoted"], users_lookup={"results": results}, users_nonadmin_names=[name])
                self.assertEqual(value("{{ " + task["when"] + " }}", users_demoted=found, users_guarded=["admin"]), stops)

    def test_an_account_has_to_be_written_by_its_main_name(self):
        task = MAIN[place("is another name of", MAIN)]
        self.assertLess(place("is another name of", MAIN), place("dseditgroup -o edit", MAIN))
        for name, answer, stops in (("bob", "RecordName: bob bobby", False), ("bobby", "RecordName: bob bobby", True), ("Bob", "RecordName:\n bob\n Old Bob", True), ("new", None, False)):
            with self.subTest(name=name, answer=answer):
                results = [{"item": {"name": name}, "rc": 0 if answer else 56, "stdout": f"{answer}\nUniqueID: 501" if answer else ""}]
                names = {key: value(task["vars"][key], users_lookup={"results": results}) for key in ("users_names_written", "users_names_main")}
                self.assertEqual(value("{{ " + task["when"] + " }}", **names), stops)

    def test_root_has_to_name_the_administrator(self):
        for guarded, demoted, absent, stops in ((["root"], ["ci"], [], True), (["root"], [], ["bob"], True), (["root"], [], [], False), (["admin", "root"], ["ci"], ["bob"], False), (["admin"], ["ci"], [], False)):
            with self.subTest(guarded=guarded, demoted=demoted, absent=absent):
                self.assertEqual(self.stops("name the administrator", users_guarded=guarded, users_nonadmin_names=demoted, users_absent=absent), stops)


class Records(unittest.TestCase):
    """The last look before deleting: at the record itself, not at the name somebody wrote."""

    def stops(self, text, **var):
        at = place(text)
        self.assertLess(at, next(i for i, task in enumerate(DELETE) if task.get("changed_when") is True))
        return value("{{ " + DELETE[at]["when"] + " }}", **var)

    def test_an_answer_of_diskutil_nobody_understands(self):
        for rc, output, stops in ((0, "Cryptographic users for disk3s1s1 (9 found)", False), (0, "No cryptographic users for disk1s1", False), (0, "Cryptographic user for disk1s1 (1 found)", False), (0, "", True), (0, "Usage: diskutil", True), (1, "Cryptographic users for", True)):
            with self.subTest(rc=rc, output=output):
                self.assertEqual(self.stops("cannot list APFS", users_crypto={"rc": rc, "stdout": output}), stops)

    def test_an_account_of_the_system(self):
        for uid, stops in (("0", True), ("-2", True), ("1", True), ("", True), ("499", True), ("500", False), ("501", False)):
            with self.subTest(uid=uid):
                self.assertEqual(self.stops("belongs to the system", users_uid=uid, users_uid_min="500"), stops)

    def test_an_account_has_to_be_written_by_its_main_name(self):
        for name, stops in (("bob", False), ("bobby", True), ("BOB", True)):
            with self.subTest(name=name):
                found = fact("users_main_name", users_record={"stdout": "GeneratedUID: AAAA\nRecordName: bob bobby\nUniqueID: 501"})
                self.assertEqual(self.stops("is another name of", users_name=name, users_main_name=found), stops)

    def test_a_guarded_account_under_another_name(self):
        for names, stops in (("RecordName: admin com.apple.idms.appleid.prd.1", True), ("RecordName:\n admin\n Old Admin", True), ("RecordName: bob admin2", False)):
            with self.subTest(names=names):
                found = fact("users_record_names", users_record={"stdout": f"GeneratedUID: AAAA\n{names}\nUniqueID: 501"})
                self.assertEqual(self.stops("is the guarded account", users_record_names=found, users_guarded=["admin"]), stops)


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


class InUse(unittest.TestCase):
    def test_only_an_account_without_processes_is_deleted(self):
        at = place("it is logged in or something runs under it")
        self.assertLess(place("pgrep"), at)
        self.assertLess(at, place("Remove the GeneratedUID"))
        self.assertEqual(DELETE[place("pgrep")]["loop"], ["-U", "-u"])  # who started it, and whose rights it has now
        for codes, stops in (((1, 1), False), ((0, 1), True), ((1, 0), True), ((1, 2), True), ((3, 3), True)):  # 2 and 3: pgrep could not find out
            with self.subTest(codes=codes):
                self.assertEqual(value("{{ " + DELETE[at]["when"] + " }}", users_running={"results": [{"rc": code} for code in codes]}), stops)


class Home(unittest.TestCase):
    """Removing a home goes through everything in it, also through another disk mounted there."""

    def removable(self, mounts, root="/dev/disk3s1 on / (apfs, local)\n", homes="alice  /Users/alice", **other):
        mounts, stat = root + mounts, {"exists": True, "isdir": True, "islnk": False, "uid": 555} | other
        pattern = value(DELETE[place("users_mounted_in_home")]["vars"]["users_mounted_in_home"], users_name="bob")
        disk = value(DELETE[place("users_home_is_a_disk")]["vars"]["users_home_is_a_disk"], users_name="bob")
        inside = value(DELETE[place("users_home_of_others")]["vars"]["users_home_of_others"], users_name="bob")
        self.own = fact("users_home_own", users_home_is_a_disk=disk, users_home_of_others=inside, users_homes_all={"stdout": f"bob  /Users/bob\n{homes}\n"}, users_name="bob", users_uid="555", users_home_path="/Users/bob", users_home_stat={"stat": stat}, users_mounts={"stdout": mounts})
        return fact("users_home_removable", users_mounted_in_home=pattern, users_home_own=self.own, users_mounts={"stdout": mounts})

    def test_a_kept_home_goes_to_root(self):
        """macOS can give the number of a deleted account to the next one, which would own the old files."""
        at = place("Give the kept home to root")
        self.assertLess(at, place("dscl . -delete /Users/"))
        self.assertEqual(DELETE[at]["ansible.builtin.file"], {"path": "/Users/{{ users_name }}", "owner": "root", "mode": "0700", "follow": False})
        disk = "/dev/disk9s1 on /Users/bob/disk (apfs, local)\n"
        itself = "/dev/disk9s1 on /System/Volumes/Data/Users/bob (apfs, local)\n"
        for keep, mounts, other, closes in ((True, itself, {}, False), (False, itself, {}, False), (True, "", {}, True), ("true", disk, {}, True), (False, disk, {}, True), (False, "", {}, False),
                                            (True, "", {"uid": 0}, False), (True, "", {"islnk": True}, False), (True, "", {"exists": False}, False)):
            with self.subTest(keep=keep, mounts=mounts, other=other):
                removable = self.removable(mounts, **other)
                self.assertEqual(value("{{ " + DELETE[at]["when"] + " }}", users_absent_keep_home=keep, users_home_own=self.own, users_home_removable=removable), closes)

    def test_somebody_else_lives_in_it(self):
        for homes, stays in (("alice  /Users/bob/alice", True), ("alice  /users/Bob/alice", True), ("alice  /Users/bob", True), ("alice  /System/Volumes/Data/Users/bob", True), ("bobby  /Users/bob", True),
                             ("alice  /Users/bobby", False), ("alice  /Users/bobby/alice", False), ("alice  /Users/alice/Users/bob/x", False)):
            with self.subTest(homes=homes):
                self.assertEqual(self.removable("", homes=homes), not stays)
                self.assertEqual(self.own, not stays)  # root would close it for the other one too

    def test_says_which_home_stays_open(self):
        task = DELETE[place("WARNING")]
        disk = "/dev/disk9s1 on /Users/bob/disk (apfs, local)\n"
        for keep, path, mounts, other, warns in ((True, "/Users/bob", "", {}, False), (False, "/Users/bob", "", {}, False), (False, "/Users/bob", disk, {}, True), (True, "/Users/bob", disk, {}, False),
                                                 (True, "/Users/bob", "", {"uid": 0}, True), (True, "/Users/bob", "", {"exists": False}, False), (True, "/Users/old", "", {}, True), (True, "", "", {}, False)):
            with self.subTest(keep=keep, path=path, mounts=mounts, other=other):
                removable = self.removable(mounts, **other) and path == "/Users/bob"
                names = {"users_name": "bob", "users_home_path": path, "users_home_own": self.own and path == "/Users/bob", "users_home_removable": removable, "users_absent_keep_home": keep}
                self.assertEqual(value("{{ " + task["when"] + " }}", users_home_stat={"stat": {"exists": True} | other}, **names), warns)

    def test_a_mounted_disk_keeps_it(self):
        for path in ("/Users/bob", "/Users/bob/disk", "/Users/bob/My (old) disk", "/System/Volumes/Data/Users/bob/disk", "/users/Bob"):
            with self.subTest(path=path):
                self.assertFalse(self.removable(f"/dev/disk9s1 on {path} (apfs, local)\n"))

    def test_an_answer_of_mount_nobody_understands_keeps_it(self):
        self.assertTrue(self.removable(""))
        self.assertFalse(self.removable("", root=""))

    def test_a_home_of_somebody_else_stays(self):
        for other in ({"uid": 0}, {"isdir": False}, {"islnk": True}, {"exists": False}):
            with self.subTest(other=other):
                self.assertFalse(self.removable("", **other))

    def test_disks_elsewhere_do_not(self):
        for path in ("/Volumes/bob", "/Users/bobby", "/Users/alice/Users/bob"):
            with self.subTest(path=path):
                self.assertTrue(self.removable(f"/dev/disk9s1 on {path} (apfs, local)\n"))


class Passwords(unittest.TestCase):
    """dscl splits its input into words in its own way: a quote always ends a word and a backslash is never kept."""

    def refused(self, password):
        at, task = next((i, task) for i, task in enumerate(MAIN) if "cannot be used" in str(task.get("ansible.builtin.fail")))
        self.assertLess(at, next(i for i, task in enumerate(MAIN) if "ansible.builtin.user" in task))
        names = value(task["vars"]["users_passwords_refused"], users_passwords_pattern=task["vars"]["users_passwords_pattern"], users_passwords={"fine": "Own-Pass", "bob": password})
        self.assertIn(names, ([], ["bob"]))
        return names == ["bob"]

    def test_refuses_what_would_end_up_as_another_password(self):
        for password in ("", "it's", 'say"x', "a\\b", "ends\\", "two\nlines", "ends\n", "tab\there", "\x00", "\x7f", 1234, True, None):
            with self.subTest(password=password):
                self.assertTrue(self.refused(password))

    def test_the_rest_goes_to_dscl_as_one_word(self):
        send = next(task for task in MAIN if "passwd /Users/" in str(task.get("ansible.builtin.command")))
        for password in ("Own-Pass", "with spaces", "-dash", "$HOME", "100% #1; *", "{ [ ( ` ~", "p\u0159\u00edli\u0161"):
            with self.subTest(password=password):
                self.assertFalse(self.refused(password))
                line = value(send["ansible.builtin.command"]["stdin"], item={"name": "bob"}, users_passwords={"bob": password})
                self.assertEqual(line, f'passwd /Users/bob "{password}"')

    def test_who_has_none(self):
        for output, none in (("Password: *", True), ("", True), ("Password: ********", False), ("Password: x", False)):
            with self.subTest(output=output):
                found = fact("users_without_password", MAIN, users_password_set={"results": [{"item": {"name": "bob"}, "stdout": output}]})
                self.assertEqual(found, [{"name": "bob"}] if none else [])


class Hidden(unittest.TestCase):
    def test_an_account_that_was_never_hidden(self):
        """dscl has nothing to say about it: the exit code is 0 and the output empty."""
        for name in ("Reconcile hidden flags", "Report pending hidden changes (check mode)"):
            task = next(task for task in MAIN if task["name"] == name)
            for output, rc, hidden, changes in (("", 0, False, False), ("", 0, True, True), ("", 56, False, False), ("dsAttrTypeNative:IsHidden: 1", 0, False, True),
                                                ("IsHidden: 1", 0, True, False), ("IsHidden: 0", 0, False, False), ("IsHidden: 0", 0, True, True)):
                with self.subTest(name=name, output=output, rc=rc, hidden=hidden):
                    item = {"rc": rc, "stdout": output, "item": {"name": "bob", "hidden": hidden}}
                    self.assertEqual(value("{{ " + task["when"] + " }}", item=item, ansible_check_mode=True), changes)


class Homes(unittest.TestCase):
    def test_an_access_list_that_lets_somebody_in(self):
        """It opens the home whatever the mode says. What macOS puts there itself only forbids."""
        [argv] = [task["ansible.builtin.command"]["argv"] for task in MAIN if task.get("register") == "users_homes_access"]
        self.assertEqual(argv[:2], ["ls", "-ldeH"])  # H: of the folder, when the home is only a link to it
        own = "drwx------+ 5 bob  staff  160 Dec 30 18:00 /Users/bob\n"
        for entries, opened in (("", False), (" 0: group:everyone deny delete\n", False), (" 0: group:everyone deny delete\n 1: user:alice allow list,search\n", True),
                                (" 0: user:alice inherited allow list\n", True)):
            with self.subTest(entries=entries):
                found = fact("users_homes_opened", MAIN, users_homes_access={"results": [{"stdout": own + entries, "item": "home"}, {"skipped": True, "item": "other"}]})
                self.assertEqual(found, ["home"] if opened else [])

    def test_an_account_without_a_home_is_left_alone(self):
        look = next(task for task in MAIN if task["name"] == "Look up which homes exist")
        homes = [{"item": {"name": "bob"}, "stdout": "NFSHomeDirectory: /Users/bob"}, {"item": {"name": "erin"}, "stdout": ""}]
        self.assertEqual([home["item"]["name"] for home in value(look["loop"], users_homes={"results": homes})], ["bob"])

    def test_a_home_of_somebody_else_is_left_alone(self):
        close = next(task for task in MAIN if task["name"] == "Close homes")
        for owner, private, closes in (("bob", True, True), ("root", True, False), ("bob", False, False)):
            with self.subTest(owner=owner, private=private):
                item = {"item": {"item": {"name": "bob", "private_home": private}}, "stat": {"exists": True, "pw_name": owner}}
                self.assertEqual(all(value("{{ " + when + " }}", item=item) for when in close["when"]), closes)

    def test_an_account_is_not_created_over_an_old_home(self):
        stop = MAIN[place("exists, move it away first", MAIN)]
        self.assertLess(place("exists, move it away first", MAIN), next(i for i, task in enumerate(MAIN) if "ansible.builtin.user" in task))
        for exists in (True, False):
            with self.subTest(exists=exists):
                found = value(stop["vars"]["users_over_home"], users_old_homes={"results": [{"item": {"name": "bob"}, "stat": {"exists": exists}}]})
                self.assertEqual(value("{{ " + stop["when"] + " }}", users_over_home=found), exists)

    def test_a_home_that_does_not_exist_is_left_alone(self):
        close = next(task for task in MAIN if task["name"] == "Close homes")
        there, gone = ({"item": {"item": {"name": name}}, "stat": {"exists": exists}} for name, exists in (("here", True), ("gone", False)))
        self.assertEqual([home["item"]["item"]["name"] for home in value(close["loop"], users_homes_found={"results": [there, gone]})], ["here"])


if __name__ == "__main__":
    unittest.main()
