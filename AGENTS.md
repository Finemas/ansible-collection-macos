# Ansible collection that sets up a Mac

README.md says what it does. Every change comes as a merge request, GitHub tries the roles on a clean Mac.

This repository is public: no real names of machines or accounts, no addresses, nothing about anybody's home.

## How to write a merge request

In English, in plain words, in this order:

1. One sentence: what the change does.
2. A Mermaid diagram, when something moves or depends on something else.
3. What changes for somebody who uses the collection and what they have to do.
4. Technical details last, folded in `<details>`.

New behaviour starts with a scenario in `tests/integration` that fails for that reason. The README and `CHANGELOG.md` change in the same merge request.

## Code Review Rules

Before a review read `REVIEW.md` whole and follow all of it. It holds the rules, what stops a merge and how to write the review, in English. The same for every reviewer.
