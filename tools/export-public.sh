#!/usr/bin/env bash
# Build the public tree of Agent-Hub from a tag or branch of the full repository: the source, the installer and the
# README, without tests, project documents, history or anything that names a person. The full repository stays the
# place of work; this tree is what is published (and what an update installs, later signed).
#
#   tools/export-public.sh <ref> <target folder> [--repo <owner/name>] [--commit]
#
# The target is missing, empty, or a clone of the public repository with nothing uncommitted: then its files are
# replaced by the new tree and --commit adds one commit on top, so each version follows the one before. --repo puts the address of the new public repository (GitHub, owner/name) in
# place of the old one (installer, update source, footer link, README). --commit commits the tree (a neutral author),
# in a new repository if the target is none yet; nothing is pushed here. The script checks the tree before it touches
# the target and stops with a list of what is wrong. Dates and references to documents that are not published are
# counted and listed as notes: they do not stop the export.
set -euo pipefail
die() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }
USAGE="Usage: tools/export-public.sh <ref> <target folder> [--repo <owner/name>] [--commit]"
REF=${1:?"$USAGE"}
OUT=${2:?"$USAGE"}
shift 2
COMMIT=0; REPO=""
while [ $# -gt 0 ]; do
  case "$1" in
    --commit) COMMIT=1; shift ;;
    --repo) REPO=${2:?"--repo needs owner/name"}; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
OLD_REPO="JanisWal/agent-hub"
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(git -C "$HERE" rev-parse --show-toplevel)

if [ -d "$OUT/.git" ]; then
  [ -z "$(git -C "$OUT" status --porcelain)" ] || die "$OUT has uncommitted changes"
elif [ -e "$OUT" ] && [ -n "$(ls -A "$OUT" 2> /dev/null)" ]; then
  die "$OUT is neither empty nor a Git repository"
fi
git -C "$ROOT" rev-parse --verify --quiet "$REF^{commit}" > /dev/null || die "unknown ref: $REF"
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
TARGET=$OUT                       # the tree is built and checked apart, the target changes only when it is clean
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
git -C "$ROOT" archive "$REF" | tar -x -C "$OUT"

# 1. take away what is not published
while read -r pattern; do
  case "$pattern" in ''|'#'*) continue ;; esac
  # shellcheck disable=SC2086
  (cd "$OUT" && rm -rf $pattern)
done < <(git -C "$ROOT" show "$REF:tools/export-exclude.txt")
find "$OUT" -type f -name '*.md' ! -path "$OUT/README.md" -delete
find "$OUT" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$OUT" -type f \( -name '*.pyc' -o -name '.DS_Store' \) -delete
find "$OUT" -type d -empty -delete

# 1b. the address of the new public repository
if [ -n "$REPO" ]; then
  [[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must look like owner/name"
  while IFS= read -r file; do
    sed -i.bak "s#$OLD_REPO#$REPO#g" "$file" && rm -f "$file.bak"
  done < <(grep -rIl "$OLD_REPO" "$OUT" || true)
fi

# 2. check the result
problems=()
[ -f "$OUT/README.md" ] || problems+=("README.md is missing")
[ -f "$OUT/LICENSE" ] && grep -q "GNU AFFERO GENERAL PUBLIC LICENSE" "$OUT/LICENSE" || problems+=("LICENSE (AGPL-3.0) is missing")
[ -f "$OUT/install.sh" ] || problems+=("install.sh is missing")
extra=$(find "$OUT" -type f \( -name 'test_*.py' -o -name '*_test.py' -o -name 'preview_*' -o -path '*/tests/*' \) | sed "s|$OUT/||")
[ -z "$extra" ] || problems+=("tests or previews are still in: $(echo "$extra" | head -5 | tr '\n' ' ')")
docs=$(find "$OUT" -type f -name '*.md' ! -path "$OUT/README.md" | sed "s|$OUT/||")
[ -z "$docs" ] || problems+=("documents are still in: $docs")
# Names of people: only the address of the project on GitHub may stay (installer, update source, footer link).
names=$(grep -rIn -i -E "janis|walczyk" "$OUT" | grep -v -E "$OLD_REPO" | sed "s|$OUT/||" || true)
[ -z "$names" ] || problems+=("a name is still in: $(echo "$names" | head -5 | cut -c1-120 | tr '\n' '|')")
# a real key file has the BEGIN line alone on its line; the same words inside a sentence or a placeholder are texts
secrets=$(grep -rIl -E "BEGIN [A-Z ]*PRIVATE KEY-----$|re_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{40,}" "$OUT" | sed "s|$OUT/||" || true)
[ -z "$secrets" ] || problems+=("something that looks like a key or token is in: $secrets")
leftovers=$(find "$OUT" -type f \( -name '.env' -o -name '*.pem' -o -name '*.key' -o -name 'id_*' -o -name '*.db' \) | sed "s|$OUT/||")
[ -z "$leftovers" ] || problems+=("files that must not be published: $leftovers")
python3 -m compileall -q "$OUT/web" "$OUT/runner" "$OUT/broker" > /dev/null 2>&1 || problems+=("a Python file does not compile")
find "$OUT" -type d -name '__pycache__' -prune -exec rm -rf {} +
while IFS= read -r script; do bash -n "$script" 2> /dev/null || problems+=("shell syntax: ${script#$OUT/}"); done < <(find "$OUT" -type f -name '*.sh')
if [ "${#problems[@]}" -gt 0 ]; then printf 'The export has problems:\n'; printf '  - %s\n' "${problems[@]}"; exit 1; fi

# notes: history in comments that a reader of the published tree cannot follow
UNSHIPPED="PROJEKT|PROTOKOLL|DESIGN|NORMEN|KONZEPT-AGENTEN|KONZEPT-SCHLANK|MAILS|CLAUDE|BETA|DURCHSICHT|CHAT-ZUSAMMENFASSUNG|TESTLISTE-JANIS|SKIN-PROMPT|ANLEITUNG-MISTRAL"
dated=$(grep -rIn -E "\b[0-9]{1,2}\.[0-9]{1,2}\.20[0-9]{2}\b" "$OUT" | sed "s|$OUT/||" || true)
linked=$(grep -rIn -E "\b($UNSHIPPED)\.md\b|\b($UNSHIPPED) [0-9]" "$OUT" | sed "s|$OUT/||" || true)
for note in dated linked; do
  lines=${!note}
  [ -z "$lines" ] && continue
  printf 'Note: %s lines %s, first: %s\n' "$(printf '%s\n' "$lines" | wc -l | tr -d ' ')" \
    "$([ "$note" = dated ] && echo "carry a date" || echo "point to documents that are not published")" \
    "$(printf '%s\n' "$lines" | head -3 | cut -d: -f1,2 | tr '\n' ' ')"
done

# 3. the target: its files become the new tree, its history (if any) stays
find "$TARGET" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
cp -a "$OUT/." "$TARGET/"
files=$(find "$OUT" -type f | wc -l | tr -d ' ')
size=$(du -sk "$OUT" | cut -f1)
echo "Exported $REF to $TARGET: $files files, $((size / 1024)) MB"
(cd "$TARGET" && ls -1 | sed 's/^/  /')

# 4. a commit with a neutral author: the first of a new repository or the next one on top
if [ "$COMMIT" = 1 ]; then
  [ -d "$TARGET/.git" ] || git -C "$TARGET" init -q -b main
  git -C "$TARGET" add -A
  if git -C "$TARGET" diff --cached --quiet; then
    echo "Nothing changed since the last commit"
  else
    git -C "$TARGET" -c user.name="Agent-Hub" -c user.email="noreply@example.invalid" commit -q \
      -m "Agent-Hub $(git -C "$ROOT" rev-parse --short "$REF")" -m "Published tree of the Agent-Hub source."
    echo "Committed: $(git -C "$TARGET" log --oneline -1)"
  fi
fi
