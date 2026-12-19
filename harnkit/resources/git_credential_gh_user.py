"""Git credential helper: restituisce il token gh di un account specifico.

Evita `gh auth switch` quando piu' account GitHub sono loggati in `gh`: il token
viene letto al volo da `gh auth token --user <user>` (keyring), mai salvato su file.
Installato da AI-KIT in `scripts/` quando `.ai-kit.json` ha `team_memory_gh_user`.

Config repo locale (path assoluto):
  git config --add credential.https://github.com.helper ""
  git config --add credential.https://github.com.helper "!python '<PROJECT>/scripts/git_credential_gh_user.py' --user <account>"

Config team-memory-mcp: generata da ai_kit_setup.py via env GIT_CONFIG_COUNT/KEY_n/VALUE_n.

Test:
  echo protocol=https | python scripts/git_credential_gh_user.py --user <account> get
"""
import argparse
import re
import subprocess
import sys

_USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", required=True, help="account GitHub loggato in gh")
    ap.add_argument("action", nargs="?", default="get", help="get|store|erase (passato da git)")
    a = ap.parse_args()
    if a.action != "get":
        return 0
    if not _USER_RE.match(a.user):
        sys.stderr.write("Invalid GitHub account name.\n")
        return 1
    sys.stdin.read() if not sys.stdin.isatty() else None
    try:
        r = subprocess.run(
            ["gh", "auth", "token", "--user", a.user],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"gh auth token --user {a.user} failed: {exc}\n")
        return 1
    if r.returncode != 0 or not r.stdout.strip():
        sys.stderr.write(f"gh auth token --user {a.user} fallito: {r.stderr.strip()}\n")
        return 1
    sys.stdout.write(f"username={a.user}\npassword={r.stdout.strip()}\n")
    return 0


if __name__ == "__main__":
    try:
        from pathlib import Path as _Path
        _here = str(_Path(__file__).resolve().parent)
        if _here not in sys.path:
            sys.path.insert(0, _here)
        from ai_kit_log import run_logged  # noqa: WPS433

        sys.exit(run_logged("git_credential_gh_user.py", main))
    except ImportError:
        try:
            sys.exit(main())
        except KeyboardInterrupt:
            sys.exit(130)
    except KeyboardInterrupt:
        sys.exit(130)
