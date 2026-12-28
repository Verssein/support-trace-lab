#!/usr/bin/env bash
# Runs the evaluation on this computer.
#
#   bin/evaluate.sh free check         one ticket
#   bin/evaluate.sh free development   10 tickets, once, to see whether everything works
#   bin/evaluate.sh free full          39 tickets, three times
#   bin/evaluate.sh free all           the three above in order, then pushes the recordings to a branch
#
# The first word says who answers:
#   free     a free model of OpenCode. They are only offered to OpenCode itself, so OpenCode is installed in .tools
#            and holds the conversation. Needs npm. No key is used.
#   zen, go  the paid plans of OpenCode, called directly. The key comes from the macOS Keychain, from the item named in
#            KEYCHAIN_ITEM. It is read into this process only: not printed, not written to a file, not on a command line.
#
# Set OUT to record into another directory, for example after changing a prompt.
set -euo pipefail
cd "$(dirname "$0")/.."

plan=${1:-} what=${2:-}
opencode_version=1.19.6

case $plan in
    free) url= ;;
    go) url=https://opencode.ai/inference/go/openai/v1 ;;
    zen) url=https://opencode.ai/inference/openai/v1 ;;
    *) sed -n '4,7s/^# *//p' "$0"; exit 2 ;;
esac

python=
for candidate in python3 python3.14 python3.13 python3.12; do
    if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        python=$candidate
        break
    fi
done
[[ $python ]] || { echo "Python 3.12 or later is needed: brew install python@3.13"; exit 1; }

if [[ $plan = free ]]; then
    program=.tools/node_modules/.bin/opencode
    if [[ $("$program" --version 2>/dev/null) != "$opencode_version" ]]; then
        echo "Installing OpenCode $opencode_version in .tools"
        npm install --silent --no-fund --no-audit --prefix .tools "opencode-ai@$opencode_version"
    fi
    provider=(--opencode "$program" --model "${MODEL:-opencode/deepseek-v4.1-flash-free}")
    speed=(--workers 2)
else
    item=${KEYCHAIN_ITEM:-opencode-go-api-key}
    # The name may be the item's service or its label.
    MODEL_API_KEY=$(security find-generic-password -s "$item" -w 2>/dev/null ||
        security find-generic-password -l "$item" -w 2>/dev/null) ||
        { echo "No item called \"$item\" could be read from the Keychain."; exit 1; }
    export MODEL_API_KEY
    provider=(--base-url "$url" --model "${MODEL:-deepseek-v4.1-flash}" --session-header x-opencode-session)
    # List prices without discounts, so the estimate errs on the high side.
    provider+=(--max-usd "${MAX_USD:-2}" --input-usd 0.30 --output-usd 1.20)
    speed=(--workers 4)
fi

check() {
    "$python" -m trace_lab check "${provider[@]}"
}

# Plays the tickets, scores them, and fails if something is still missing.
evaluate() { # directory, options...
    local out=$1 complete=yes awake=()
    shift
    # Keeps the Mac awake while it runs.
    if command -v caffeinate >/dev/null; then awake=(caffeinate -i); fi
    ${awake[@]+"${awake[@]}"} "$python" -m trace_lab run "$out" "${provider[@]}" "${speed[@]}" "$@" || complete=no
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
