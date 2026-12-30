# Changelog

## 0.1.0 (unreleased)

- Needs ansible-core 2.18, as `community.general` 13 does.
- Collection scaffold, integration test harness (`tests/run.sh`, `tests/vm.sh`) and CI.
- Role `homebrew`.
- Role `users`. Deleting an account works also where `sysadminctl -deleteUser -keepHome` does not exist, takes the account out of its groups and refuses one that can unlock FileVault. With `users_absent_keep_home: false` the home is removed only when it is `/Users/<name>` and belongs to the account.
- Rules for code review (`REVIEW.md`), a reviewing agent and a check for passwords in CI.
