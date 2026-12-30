#!/bin/bash
# Turns the reviewer's answer into a review on GitHub. Without a clear answer nothing is approved and the check is red.
# A merge request of somebody else gets only a comment: their text could have talked the agent into an approval, and a request
# for changes would still block it after the repair. The check stays green then, it stands on main and not on the change.
# Use: answer.sh <answer.json> <number of the merge request> <commit that was read> <true when it is the owner's>
set -euo pipefail

if ! jq -es 'length == 1 and (.[0] | (.verdict | IN("approve", "request_changes")) and (.text | type == "string" and . != ""))' "$1" >/dev/null; then
  echo "The reviewer gave no clear answer:" >&2
  head -c 2000 "$1" >&2
  exit 1
fi

text="$(mktemp)"
jq -r .text "$1" >"$text"
sed 's/^/| /' "$text" # the log says why the check is red; without the prefix a line could be a command for GitHub
post() { # `gh pr review` would take the newest commit, which nobody may have read yet
  gh api -X POST "repos/{owner}/{repo}/pulls/$1/reviews" --silent -f commit_id="$2" -f event="$3" -F body=@"$text"
}
verdict="$(jq -r .verdict "$1")"
if [ "${4:-}" != true ]; then
  found='Something has to be repaired.'
  if [ "$verdict" = approve ]; then found='Nothing to repair found.'; fi
  { printf '**%s** This is advice, the owner decides.\n\n' "$found"; jq -r .text "$1"; } >"$text"
  post "$2" "$3" COMMENT
elif [ "$verdict" = approve ]; then
  post "$2" "$3" APPROVE
else
  post "$2" "$3" REQUEST_CHANGES
  exit 1
fi
