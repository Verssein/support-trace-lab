#!/usr/bin/env bash
# Runs the evaluation on a Mac with a key from the Keychain. The key is read into this process only: it is not
# printed, written to a file, or passed on a command line.
#
#   bin/evaluate.sh go  check         one small request
#   bin/evaluate.sh go  development   10 tickets, once, to see whether everything works
#   bin/evaluate.sh go  full          39 tickets, three times
#   bin/evaluate.sh go  all           the three above in order, then pushes the recordings to a branch
#
# Set OUT to record into another directory, for example after changing a prompt.
# The first word is the OpenCode plan that pays: go or zen. KEYCHAIN_ITEM names the item that holds the key.
set -euo pipefail
cd "$(dirname "$0")/.."

plan=${1:-} what=${2:-}
model=${MODEL:-deepseek-v4.1-flash}

case $plan in
    go) url=https://opencode.ai/inference/go/openai/v1 ;;
    zen) url=https://opencode.ai/inference/openai/v1 ;;
    *) sed -n '5,8s/^# *//p' "$0"; exit 2 ;;
esac

python=
for candidate in python3 python3.14 python3.13 python3.12; do
    if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        python=$candidate
        break
    fi
done
[[ $python ]] || { echo "Python 3.12 or later is needed: brew install python@3.13"; exit 1; }

item=${KEYCHAIN_ITEM:-opencode-go-api-key}
# The name may be the item's service or its label.
MODEL_API_KEY=$(security find-generic-password -s "$item" -w 2>/dev/null ||
    security find-generic-password -l "$item" -w 2>/dev/null) ||
    { echo "No item called \"$item\" could be read from the Keychain."; exit 1; }
export MODEL_API_KEY

provider=(--base-url "$url" --model "$model" --session-header x-opencode-session)
# List prices without discounts, so the estimate errs on the high side.
limits=(--max-usd "${MAX_USD:-2}" --input-usd 0.30 --output-usd 1.20)

check() {
    "$python" -m trace_lab check "${provider[@]}"
}

# Plays the tickets, scores them, and fails if something is still missing.
evaluate() { # directory, options...
    local out=$1 complete=yes awake=()
    shift
    # Keeps the Mac awake while it runs.
    if command -v caffeinate >/dev/null; then awake=(caffeinate -i); fi
    ${awake[@]+"${awake[@]}"} "$python" -m trace_lab run "$out" "${provider[@]}" "${limits[@]}" "$@" || complete=no
    [[ -s $out/episodes.jsonl ]] || exit 1
    "$python" -m trace_lab report "$out"
    echo "Report: $out/report.html"
    if [[ $complete = no ]]; then
        echo "Not every episode was recorded. Run the same command again to continue."
        exit 1
    fi
}

development() { evaluate "${OUT:-results/development}" --split development --repeats 1; }
full() { evaluate "${OUT:-results/full}" --repeats 3; }

case $what in
    check | development | full) "$what" ;;
    all)
        unset OUT
        check
        development
        # A trial in which the agent rarely finishes a ticket means that something is broken.
        "$python" -m trace_lab healthy results/development
        full
        unset MODEL_API_KEY
        branch=results-$(date +%Y%m%d-%H%M%S)
        git switch --quiet --create "$branch"
        git add results
        git commit --quiet --message "docs: add the recordings of the first evaluation"
        git push --quiet --set-upstream origin "$branch"
        echo "Done. The recordings are on the branch $branch."
        ;;
    *) echo "Say check, development, full or all."; exit 2 ;;
esac
