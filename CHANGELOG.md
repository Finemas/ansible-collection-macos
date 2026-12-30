# Changelog

## 0.1.0 (unreleased)

- Needs ansible-core 2.18, as `community.general` 13 does.
- Collection scaffold, integration test harness (`tests/run.sh`, `tests/vm.sh`) and CI.
- Role `homebrew`.
- Role `users`. Deleting an account works also where `sysadminctl -deleteUser -keepHome` does not exist, takes the account out of its groups and refuses one that can unlock FileVault. With `users_absent_keep_home: false` the home is removed only when it is `/Users/<name>`, belongs to the account and has no disk mounted in it. A kept `/Users/<name>` goes to `root` with mode `0700`, so that a later account with the same number (UID) cannot read it. An account that is logged in or has running processes is refused, and a home where another account has its own home stays as it is. When the role runs as root (pull mode), it deletes no account and removes no admin rights, also of an account without `admin: true`, until `users_guard_accounts` names the administrator.
- Accounts made by the role `users` have their own passwords: `users_passwords` (by name) replaces `users_initial_password`. Homes are closed to other accounts, also of accounts that exist already and also when an access list (ACL) lets somebody in; `private_home: false` leaves one as it is. An account is not created over a home that is already there.
- Rules for code review (`REVIEW.md`), a reviewing agent and a check for passwords in CI.
