#!/usr/bin/env bash
# Runs the evaluation on this computer.
#
#   bin/evaluate.sh free check         one ticket
#   bin/evaluate.sh free development   10 tickets, once, to see whether everything works
#   bin/evaluate.sh free full          39 tickets, three times
#   bin/evaluate.sh free all           the three above in order, then pushes the recordings to a branch
#   bin/evaluate.sh free hard          the 20 hard tickets, three times, then pushes the recordings to a branch
#
# The first word says who answers:
#   free     a free model of OpenCode. They are only offered to OpenCode itself, so OpenCode is installed in .tools
#            and holds the conversation. Needs npm. No key is used.
#   claude   the Claude API, called directly.
#   zen, go  the paid plans of OpenCode, called directly.
#
# The paid ones take the key from the macOS Keychain, from the item named in KEYCHAIN_ITEM or a usual name. It is read
# into this process only: not printed, not written to a file, not on a command line.
#
# WORKSPACE_ID names the workspace for a Claude key that is not limited to one.
# Set OUT to record into another directory, for example after changing a prompt.
set -euo pipefail
cd "$(dirname "$0")/.."

plan=${1:-} what=${2:-}
opencode_version=1.19.6

# Address, model, names the key may have in the Keychain, how the key starts, and list prices without discounts for a
# million tokens in and out.
extra=()
case $plan in
    free) ;;
    claude)
        url=https://api.anthropic.com/v1 model=claude-haiku-5-5 starts=sk-ant- input_usd=0.10 output_usd=0.50
        # Only needed for a key that is not limited to one workspace.
        [[ -z ${WORKSPACE_ID:-} ]] || extra=(--header "anthropic-workspace-id=$WORKSPACE_ID")
        items=(claude-api-key anthropic-api-key claude_api_key anthropic_api_key CLAUDE_API_KEY ANTHROPIC_API_KEY)
        ;;
    go | zen)
        url=https://opencode.ai/inference/openai/v1 model=deepseek-v4.1-flash starts='' input_usd=0.30 output_usd=1.20
        [[ $plan = zen ]] || url=https://opencode.ai/inference/go/openai/v1
        items=(opencode-go-api-key opencode-api-key)
        extra=(--session-header x-opencode-session)
        ;;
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
    [[ -z ${KEYCHAIN_ITEM:-} ]] || items=("$KEYCHAIN_ITEM")
    MODEL_API_KEY=
    for item in "${items[@]}"; do
        [[ -z $MODEL_API_KEY ]] || break
        # The name may be the item's service or its label.
        for by in -s -l; do
            [[ $MODEL_API_KEY ]] || MODEL_API_KEY=$(security find-generic-password "$by" "$item" -w 2>/dev/null || true)
        done
    done
    if [[ -z $MODEL_API_KEY ]]; then
        echo "No key found in the Keychain under: ${items[*]}"
        # Without -d, this prints names and dates but no secrets.
        names=$(security dump-keychain 2>/dev/null | sed -nE 's/^ +("svce"|0x00000007 )<blob>="(.*)"$/  \2/p' |
            grep -iE 'claude|anthropic|opencode' | sort -u || true)
        [[ -z $names ]] || printf 'Items with a similar name:\n%s\n' "$names"
        echo "Run it again with the right one: KEYCHAIN_ITEM='name' $0 $plan $what"
        exit 1
    fi
    # The Keychain returns text with line breaks as hexadecimal, and people store more than the bare key.
    if [[ $MODEL_API_KEY =~ ^([0-9a-f][0-9a-f])+$ ]]; then
        MODEL_API_KEY=$(printf '%s' "$MODEL_API_KEY" |
            "$python" -c 'import sys; print(bytes.fromhex(sys.stdin.read()).decode(errors="replace"))')
    fi
    if [[ $starts ]]; then
        [[ ! $MODEL_API_KEY =~ ${starts}[A-Za-z0-9_-]+ ]] || MODEL_API_KEY=${BASH_REMATCH[0]}
        case $MODEL_API_KEY in
            # Sign-ins of other programs and keys that only manage an account.
            "$starts"oat* | "$starts"ort* | "$starts"sid* | "$starts"admin*) wrong="a sign-in or an admin key" ;;
            "$starts"*) wrong= ;;
            *) wrong="${#MODEL_API_KEY} characters without a known form" ;;
        esac
        [[ -z $wrong ]] || { echo "\"$item\" holds no API key that can call a model, but $wrong."; exit 1; }
    fi
    export MODEL_API_KEY
    provider=(--base-url "$url" --model "${MODEL:-$model}" ${extra[@]+"${extra[@]}"})
    provider+=(--max-usd "${MAX_USD:-2}" --input-usd "$input_usd" --output-usd "$output_usd")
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

publish() { # directory
    local branch
    unset MODEL_API_KEY
    branch=results-$(date +%Y%m%d-%H%M%S)
    git switch --quiet --create "$branch"
    git add "$1"
    git commit --quiet --message "docs: add the recordings of an evaluation"
    git push --quiet --set-upstream origin "$branch"
    echo "Done. The recordings are on the branch $branch."
}

case $what in
    check | development | full) "$what" ;;
    all)
        unset OUT
        check
        development
        # A trial in which the agent rarely finishes a ticket means that something is broken.
        "$python" -m trace_lab healthy results/development
        full
        publish results
        ;;
    hard)
        unset OUT
        check
        evaluate results/hard --split hard --repeats 3
        publish results/hard
        ;;
    *) echo "Say check, development, full, hard or all."; exit 2 ;;
esac
