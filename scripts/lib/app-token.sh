#!/usr/bin/env bash
# Starts and stops the App token broker and exports the App token for the dispatch job.
#
# The App installation token of the dispatch job (issue #666, ADR-016,
# ADR-017). Source it; it defines functions and two variables only.
#
#   app_token_start
#       The "Start the App token broker" step: starts scripts/lib/app_token.py
#       serve in the background with APP_PRIVATE_KEY on its stdin (never in
#       its environment), GH_TOKEN (the token of actions/create-github-app-token)
#       as the first token, and HPW_APP_TOKEN_REPO=$REPO. The broker outlives
#       the step and serves the later steps of the job. Writes
#       HPW_APP_TOKEN_SOCKET to $GITHUB_ENV once a token was read back. Returns
#       1, naming the missing or refused credential, when none can be had.
#
#   app_token_env <step>
#       For a step that calls GitHub: puts scripts/lib/app-token-bin first on
#       PATH (gh asks the broker at each call), keeps the real gh in
#       HPW_REAL_GH and sets GH_TOKEN to a fresh token. With
#       HPW_APP_TOKEN_MODE=app (the dispatch job) and no broker it fails
#       closed. Without either it changes nothing (a local run, a test).
#
#   app_token_require <what>
#       Before a session or a script-only phase starts: sets GH_TOKEN to a
#       fresh token, or returns 1 with a line naming <what> on the saved stderr
#       (APP_TOKEN_ERR_FD, default 2). No-op without a broker.
#
#   app_token_git_helper
#       Points git's credential helper for github.com at the shim, so a
#       `git push` reads a fresh token at call time, not a copy.
#
# No function prints a token or the key. Under GitHub Actions a token read
# here is masked (::add-mask::) before anything else could print it.

APP_TOKEN_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_TOKEN_BIN="$APP_TOKEN_LIB_DIR/app-token-bin"

_app_token_get() {  # prints a token, or returns 1 (the broker's reason on stderr)
    "${HPW_PYTHON:-python3}" -I "$APP_TOKEN_LIB_DIR/app_token.py" get
}

_app_token_mask() {
    [[ "${GITHUB_ACTIONS:-}" == "true" ]] && echo "::add-mask::$1" >&2
    return 0
}

app_token_start() {
    local dir sock token i
    [[ -n "${APP_ID:-}" ]] || { echo "app-token: APP_ID is not set (secret APP_ID); no App installation token" >&2; return 1; }
    [[ -n "${APP_PRIVATE_KEY:-}" ]] || { echo "app-token: APP_PRIVATE_KEY is not set (secret APP_PRIVATE_KEY); no App installation token" >&2; return 1; }
    [[ "${REPO:-}" == */* ]] || { echo "app-token: REPO <owner/repo> is required" >&2; return 1; }
    [[ -n "${GITHUB_ENV:-}" ]] || { echo "app-token: GITHUB_ENV is not set (the runner provides it)" >&2; return 1; }
    [[ -n "${GH_TOKEN:-}" ]] && _app_token_mask "$GH_TOKEN"
    dir=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/hpw-app-token.XXXXXX") || return 1
    chmod 700 "$dir"
    sock="$dir/broker.sock"
    # The key goes on a pipe (printf is a builtin: no argv, no temp file).
    printf '%s' "$APP_PRIVATE_KEY" \
        | env -u APP_PRIVATE_KEY HPW_APP_TOKEN_REPO="$REPO" \
            nohup "${HPW_PYTHON:-python3}" -I "$APP_TOKEN_LIB_DIR/app_token.py" serve --socket "$sock" \
            > "$dir/broker.log" 2>&1 &
    disown 2>/dev/null || true
    for (( i = 0; i < 100; i++ )); do
        [[ -S "$sock" ]] && break
        sleep 0.1
    done
    if [[ ! -S "$sock" ]]; then
        echo "app-token: the App token broker did not start" >&2
        sed 's/^/app-token broker: /' "$dir/broker.log" >&2 2>/dev/null || true
        return 1
    fi
    if ! token=$(HPW_APP_TOKEN_SOCKET="$sock" _app_token_get); then
        echo "app-token: the App installation token could not be created (APP_ID / APP_PRIVATE_KEY refused)" >&2
        return 1
    fi
    _app_token_mask "$token"
    echo "HPW_APP_TOKEN_SOCKET=$sock" >> "$GITHUB_ENV"
    echo "app-token: the App token broker is running; the token is renewed when it is 50 minutes old" >&2
}

app_token_env() {
    local step="$1" found
    if [[ -z "${HPW_APP_TOKEN_SOCKET:-}" ]]; then
        if [[ "${HPW_APP_TOKEN_MODE:-}" == "app" ]]; then
            echo "app-token: the $step step has no App installation token: the App token broker is not running (the step 'Start the App token broker' failed or did not run)" >&2
            return 1
        fi
        return 0
    fi
    if [[ -z "${HPW_REAL_GH:-}" ]]; then
        found=$(command -v gh 2>/dev/null || true)
        [[ -n "$found" && "$(cd "$(dirname "$found")" && pwd)" != "$APP_TOKEN_BIN" ]] && HPW_REAL_GH="$found"
        [[ -n "${HPW_REAL_GH:-}" ]] && export HPW_REAL_GH
    fi
    case ":$PATH:" in
        *":$APP_TOKEN_BIN:"*) ;;
        *) PATH="$APP_TOKEN_BIN:$PATH"; export PATH ;;
    esac
    app_token_require "the $step step"
}

app_token_require() {
    [[ -n "${HPW_APP_TOKEN_SOCKET:-}" ]] || return 0
    local token
    if ! token=$(_app_token_get 2>&"${APP_TOKEN_ERR_FD:-2}") || [[ -z "$token" ]]; then
        echo "[APP TOKEN] Error: no valid App installation token (renewal failed); $1 does not start" >&"${APP_TOKEN_ERR_FD:-2}"
        return 1
    fi
    _app_token_mask "$token" 2>&"${APP_TOKEN_ERR_FD:-2}"
    GH_TOKEN="$token"
    export GH_TOKEN
}

app_token_git_helper() {
    [[ -n "${HPW_APP_TOKEN_SOCKET:-}" ]] || return 0
    # gh auth setup-git wrote "!<gh> auth git-credential" after an empty reset
    # entry; only the gh entry is replaced, so no other helper is consulted.
    git config --global --replace-all credential.https://github.com.helper \
        "!'$APP_TOKEN_BIN/gh' auth git-credential" '^!'
}

#   board_gh <gh args...>
#       gh for a Projects v2 board read or write (ADR-017): with PROJECT_TOKEN
#       from HPW_BOARD_TOKEN, never the App's token, which cannot see the
#       board. Without HPW_BOARD_TOKEN it runs with GH_TOKEN as it is (a
#       local run, a board writer job); under the App broker it fails closed.
board_gh() {
    if [[ -n "${HPW_BOARD_TOKEN:-}" ]]; then
        HPW_BOARD_CALL=1 GH_TOKEN="$HPW_BOARD_TOKEN" gh "$@"
    elif [[ -n "${HPW_APP_TOKEN_SOCKET:-}" ]]; then
        echo "board: HPW_BOARD_TOKEN (PROJECT_TOKEN) is not set; the App's token cannot read the board" >&2
        return 1
    else
        HPW_BOARD_CALL=1 gh "$@"
    fi
}
