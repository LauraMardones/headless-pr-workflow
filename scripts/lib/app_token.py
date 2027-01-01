#!/usr/bin/env python3
"""The App installation token of the dispatch job, renewed before it expires (issue #666, ADR-016, ADR-017)."""

from __future__ import annotations

# The rest of the original module docstring, kept below the description.
_DOC_REST = """

An installation token lives 60 minutes; the dispatch job may run 3 hours. The
broker holds the App's private key for the whole job and hands out a token
that is never older than ``RENEW_AFTER_SECONDS`` (50 minutes, issue #666 →
Decisions), so a session, a ``gh`` call or a ``git push`` that starts late in
the job, or late inside a long session, still authenticates.

    serve --socket <path>   the broker: reads the private key from stdin, then
                            answers ``get`` on the Unix socket until it is
                            stopped or ``HPW_APP_TOKEN_MAX_SECONDS`` (default
                            21600) have passed. ``GH_TOKEN``, when set, is the
                            first token (``actions/create-github-app-token``),
                            counted as issued when the broker starts.
    get [--socket <path>]   prints a valid token (renewed first when it is due);
                            the socket defaults to ``HPW_APP_TOKEN_SOCKET``.
                            Exit 1 with one line on stderr when no token can
                            be had; the line never holds a token or the key.
    mint                    the default token source: reads the private key
                            from stdin, signs a JWT for ``APP_ID`` with
                            ``openssl`` and asks GitHub for an installation
                            token of ``HPW_APP_TOKEN_REPO`` (``owner/repo``).

The key reaches the broker on stdin only, never through its environment, a
file or the command line, and a session's environment never holds it
(``scripts/lib/claude-session.sh``). The broker runs as the same OS user as
the sessions; that residual limit is named in docs/DISPATCHER-CONFIG.md →
GitHub App.

Test seams: ``HPW_APP_TOKEN_SOURCE`` is a command that prints one token (the
key on its stdin) instead of ``mint``, and ``HPW_APP_TOKEN_CLOCK_FILE`` holds
the current Unix time instead of the system clock. Both are read once, when
the broker starts; a running broker cannot be redirected.
"""

import argparse
import base64
import json
import os
import shlex
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

RENEW_AFTER_SECONDS = 50 * 60
MAX_SECONDS_DEFAULT = 6 * 60 * 60
API_DEFAULT = "https://api.github.com"


class TokenError(Exception):
    """No token could be had; the message names the step, never a secret."""


# ── the default source: a JWT signed with openssl, then the installation token ──


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _pem(key: str) -> str:
    # A secret pasted with literal "\n" instead of line breaks still works.
    return key.replace("\\n", "\n") if "\n" not in key.strip() else key


def app_jwt(app_id: str, key: str, now: float) -> str:
    """An RS256 JWT for the App, valid 9 minutes, signed by ``openssl`` with the key on a pipe."""

    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = _b64(json.dumps({"iat": int(now) - 60, "exp": int(now) + 540, "iss": app_id},
                             separators=(",", ":")).encode())  # fmt: skip
    signing_input = f"{header}.{claims}".encode()
    read_fd, write_fd = os.pipe()
    try:
        with subprocess.Popen(["openssl", "dgst", "-sha256", "-sign", f"/dev/fd/{read_fd}"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              pass_fds=(read_fd,)) as proc:  # fmt: skip
            os.close(read_fd)
            read_fd = -1
            with os.fdopen(write_fd, "w", encoding="utf-8") as pipe:
                write_fd = -1
                pipe.write(_pem(key))
            signature, _ = proc.communicate(signing_input)
    except FileNotFoundError:
        raise TokenError("sign the App JWT: openssl is not installed") from None
    finally:
        for fd in (read_fd, write_fd):
            if fd >= 0:
                os.close(fd)
    if proc.returncode != 0 or not signature:
        raise TokenError("sign the App JWT: openssl refused APP_PRIVATE_KEY (not an RSA private key in PEM form)")
    return f"{signing_input.decode()}.{_b64(signature)}"


def _api(method: str, url: str, jwt: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {jwt}",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "hpw-app-token"})  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        raise TokenError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise TokenError(f"no answer ({type(exc).__name__})") from None
    return payload if isinstance(payload, dict) else {}


def mint(app_id: str, key: str, repo: str, *, api: str = API_DEFAULT, now: float | None = None) -> str:
    """A new installation token for ``repo``; raises ``TokenError`` naming the refused step."""

    if not app_id.strip():
        raise TokenError("APP_ID is not set")
    if not key.strip():
        raise TokenError("APP_PRIVATE_KEY is empty")
    if "/" not in repo:
        raise TokenError("HPW_APP_TOKEN_REPO <owner/repo> is not set")
    jwt = app_jwt(app_id.strip(), key, time.time() if now is None else now)
    try:
        installation = _api("GET", f"{api}/repos/{repo}/installation", jwt)
    except TokenError as exc:
        raise TokenError(f"read the App installation of {repo}: {exc}") from None
    if not isinstance(installation.get("id"), int):
        raise TokenError(f"read the App installation of {repo}: no installation id")
    try:
        created = _api("POST", f"{api}/app/installations/{installation['id']}/access_tokens", jwt,
                       {"repositories": [repo.split("/", 1)[1]]})  # fmt: skip
    except TokenError as exc:
        raise TokenError(f"create the installation token: {exc}") from None
    token = created.get("token")
    if not isinstance(token, str) or not token:
        raise TokenError("create the installation token: GitHub returned no token")
    return token


# ── the broker ───────────────────────────────────────────────────────────────


class Broker:
    """One cached token, renewed by ``source`` when it is ``RENEW_AFTER_SECONDS`` old."""

    def __init__(self, key: str, *, source: list[str] | None, clock, seed: str = "") -> None:
        self._key = key
        self._source = source
        self._clock = clock
        self._token = seed.strip()
        self._issued = clock() if self._token else 0.0

    def token(self) -> str:
        if not self._token or self._clock() - self._issued >= RENEW_AFTER_SECONDS:
            self._token, self._issued = "", 0.0
            token = self._renew()
            self._token, self._issued = token, self._clock()
        return self._token

    def _renew(self) -> str:
        if self._source is None:
            return mint(os.environ.get("APP_ID", ""), self._key,
                        os.environ.get("HPW_APP_TOKEN_REPO", ""),
                        api=os.environ.get("GITHUB_API_URL", API_DEFAULT) or API_DEFAULT)  # fmt: skip
        try:
            done = subprocess.run(self._source, input=self._key, capture_output=True, encoding="utf-8",
                                  errors="replace", check=False, timeout=60)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TokenError(f"the token source did not run ({type(exc).__name__})") from None
        token = (done.stdout or "").strip()
        # The source's own output is never repeated: it could echo the key.
        if done.returncode != 0 or not token or any(c.isspace() for c in token):
            raise TokenError(f"the token source refused (exit {done.returncode})")
        return token


def _clock(path: str):
    if not path:
        return time.time

    def read() -> float:
        with open(path, encoding="utf-8") as handle:
            return float(handle.read().strip())

    return read


def serve(socket_path: str) -> int:
    key = sys.stdin.read()
    sys.stdin.close()
    source_text = os.environ.get("HPW_APP_TOKEN_SOURCE", "").strip()
    broker = Broker(key, source=shlex.split(source_text) if source_text else None,
                    clock=_clock(os.environ.get("HPW_APP_TOKEN_CLOCK_FILE", "")),
                    seed=os.environ.get("GH_TOKEN", ""))  # fmt: skip
    del key
    deadline = time.monotonic() + float(os.environ.get("HPW_APP_TOKEN_MAX_SECONDS") or MAX_SECONDS_DEFAULT)
    old = os.umask(0o177)  # the socket is the owner's only
    try:
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(socket_path)
    finally:
        os.umask(old)
    server.listen(16)
    server.settimeout(1.0)
    try:
        while time.monotonic() < deadline:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(5.0)
                try:
                    request = conn.recv(64).decode("ascii", "replace").strip()
                except OSError:
                    continue
                if request != "get":
                    answer = "error unknown request"
                else:
                    try:
                        answer = f"ok {broker.token()}"
                    except TokenError as exc:
                        answer = f"error renewing the App installation token failed: {exc}"
                try:
                    conn.sendall((answer + "\n").encode("utf-8"))
                except OSError:
                    pass
    finally:
        server.close()
        try:
            os.unlink(socket_path)
        except OSError:
            pass
    return 0


def get(socket_path: str) -> int:
    if not socket_path:
        print("app-token: HPW_APP_TOKEN_SOCKET is not set; the App token broker was not started", file=sys.stderr)
        return 1
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(120.0)
            conn.connect(socket_path)
            conn.sendall(b"get\n")
            chunks = []
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
    except OSError as exc:
        print(f"app-token: the App token broker is not reachable ({type(exc).__name__})", file=sys.stderr)
        return 1
    answer = b"".join(chunks).decode("utf-8", "replace").strip()
    if answer.startswith("ok ") and answer[3:].strip():
        print(answer[3:].strip())
        return 0
    message = answer[6:] if answer.startswith("error ") else "the App token broker gave no answer"
    print(f"app-token: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app_token.py")
    sub = parser.add_subparsers(dest="command", required=True)
    serve_parser = sub.add_parser("serve")
    serve_parser.add_argument("--socket", required=True)
    get_parser = sub.add_parser("get")
    get_parser.add_argument("--socket", default=os.environ.get("HPW_APP_TOKEN_SOCKET", ""))
    sub.add_parser("mint")
    args = parser.parse_args(argv)
    if args.command == "serve":
        return serve(args.socket)
    if args.command == "get":
        return get(args.socket)
    try:
        print(mint(os.environ.get("APP_ID", ""), sys.stdin.read(), os.environ.get("HPW_APP_TOKEN_REPO", ""),
                   api=os.environ.get("GITHUB_API_URL", API_DEFAULT) or API_DEFAULT))  # fmt: skip
    except TokenError as exc:
        print(f"app-token: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
