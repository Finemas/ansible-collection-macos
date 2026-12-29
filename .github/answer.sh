#!/bin/bash
# Turns the reviewer's answer into a review on GitHub. Without a clear answer nothing is approved and the check is red.
# What somebody else wrote is never approved, only commented: their text could have talked the agent into it.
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
if [ "$(jq -r .verdict "$1")" = approve ] && [ "${4:-}" = true ]; then
  post "$2" "$3" APPROVE
elif [ "$(jq -r .verdict "$1")" = approve ]; then
  { printf '**Nothing to repair found.** This is advice, not an approval: the owner decides.\n\n'; jq -r .text "$1"; } >"$text"
  post "$2" "$3" COMMENT
else
  post "$2" "$3" REQUEST_CHANGES
  exit 1
fi
