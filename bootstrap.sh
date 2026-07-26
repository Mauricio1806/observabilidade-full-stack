#!/usr/bin/env bash
# One-shot bootstrap: initialise git, add remote, first commit, push to main.
# Requires: a personal access token (fine-grained, repo scope) exported as GH_TOKEN,
# or an already-configured `gh auth login`.

set -euo pipefail

REMOTE="https://github.com/Mauricio1806/observabilidade-full-stack.git"

if [[ ! -d .git ]]; then
    git init -b main
fi

if ! git remote get-url origin &>/dev/null; then
    git remote add origin "$REMOTE"
else
    git remote set-url origin "$REMOTE"
fi

git add -A
git commit -m "feat: initial commit — medallion + observability + features + agent + AWS IaC" \
    --allow-empty

git push -u origin main --force
echo "Pushed to $REMOTE"
