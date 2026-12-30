# finemas.macos

Ansible collection that sets up an Apple Silicon Mac: Homebrew packages, macOS defaults, dotfiles and a launchd-driven `ansible-pull`.

Target: Apple Silicon (arm64), macOS 15 or newer, Homebrew in `/opt/homebrew`. Requires ansible-core 2.18 or newer.

## Install

Install from a git tag (not published on Galaxy yet):

```yaml
# requirements.yml
collections:
  - name: https://github.com/Finemas/ansible-collection-macos.git
    type: git
    version: v0.1.0
```

```sh
ansible-galaxy collection install -r requirements.yml
```

## Roles

| Role | Purpose | Status |
|------|---------|--------|
| `homebrew` | Install Homebrew, taps, formulae, casks and Mac App Store apps | ready |
| `users` | Create accounts, set their admin rights and SSH keys, delete the listed ones | ready |
| `defaults` | Apply macOS `defaults` settings | planned |
| `dotfiles` | Link dotfiles into the home directory | planned |
| `pull` | Run `ansible-pull` periodically via launchd | planned |

### Accounts

```yaml
users_accounts:
  - name: builder
    hidden: true
users_passwords: # only for accounts that do not exist or have no password yet
  builder: "{{ vault_builder_password }}"
```

Each account has its own password and a home nobody else can look into. The password never shows up in the log or among the arguments of a command. An account that already has a password keeps it, but its home is closed too; `private_home: false` leaves the home as it is, for example when it shares `~/Public`. When an account is deleted and its home stays, `/Users/<name>` goes to `root`, because macOS can give the number of the account to the next one. A home in another place, one that is a disk of its own, or one where another account has its home, is left as it is with a warning, close it yourself. An account that is logged in or has running processes is refused.

A password with a quote, a backslash, a tab or a new line is refused before anything is created. An account made by the role cannot unlock a disk encrypted with FileVault: after a restart, somebody who can has to do it first.

## Testing

```sh
tests/run.sh <role> [scenario] [--inventory localhost|vm]
```

Runs `tests/integration/<role>/<scenario>/converge.yml` twice (the second run must report `changed=0`), then `verify.yml`. `tests/vm.sh up|down` manages a disposable [Tart](https://tart.run) macOS VM for the `vm` inventory. The scenarios create and delete accounts and programs, so run them only on a Mac you can throw away.

In CI the scenarios of a role run one after another on one Mac. A scenario that installs or removes the same things as another one gets its own with an empty file `own-mac`; CI leaves out one with `vm-only`: run it by hand with `--inventory vm`.

## Contributing

Issues and merge requests are welcome.

```mermaid
flowchart LR
  A["Merge request"] --> B["GitHub tries the roles<br/>on a clean Mac and looks<br/>for passwords and holes"]
  B --> C["The owner starts<br/>the review by an agent<br/>and decides"]
  C --> D["Merge"]
  C -. "something to repair" .-> A
```

What a change has to keep is in [REVIEW.md](REVIEW.md), how to describe it in [AGENTS.md](AGENTS.md). The agent only reads the change and starts nothing from it; its answer is advice, and on a merge request of somebody else it only comments. There the check `review` counts as skipped, so look for the review itself. A new role or option needs a scenario in `tests/integration`.

## Credits

Inspired by [geerlingguy/ansible-collection-mac](https://github.com/geerlingguy/ansible-collection-mac) (MIT).

## License

MIT, see [LICENSE](LICENSE).
