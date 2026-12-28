"""Store the GitHub token that lets Supabase start the NBA Edge workflow on time.

Run from the project folder:  .venv\\Scripts\\python.exe scripts\\set_dispatch_token.py
The token is typed at a hidden prompt, checked against GitHub, and saved only in Supabase Vault
(the database DATABASE_URL points to). It is never printed or written to disk.
"""
import sys
from getpass import getpass
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from nba_research.config import load_settings  # noqa: E402

REPO = "UltimateJatt/nba-edge"
NAME = "nba_gh_dispatch"


def main():
    if not sys.stdin.isatty():
        sys.exit("Use an interactive terminal.")
    token = getpass("Paste the GitHub token (hidden), then press Enter: ").strip()
    if not token.startswith(("github_pat_", "ghp_")):
        sys.exit("That doesn't look like a GitHub token (it should start with github_pat_). Nothing saved.")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "nba-edge-setup"}
    url = f"https://api.github.com/repos/{REPO}/actions/workflows/nba.yml"
    check = requests.get(url, headers=headers, timeout=15)
    if check.status_code != 200:
        sys.exit(f"GitHub refused the token for {REPO} (HTTP {check.status_code}). "
                 "Check that it has access to nba-edge with Actions: Read and write. Nothing saved.")
    with psycopg.connect(load_settings().database_url) as conn:
        found = conn.execute("select id from vault.secrets where name=%s", (NAME,)).fetchone()
        if found:
            conn.execute("select vault.update_secret(%s, %s)", (found[0], token))
        else:
            conn.execute("select vault.create_secret(%s, %s)", (token, NAME))
        request = conn.execute("select nba.dispatch(true)").fetchone()[0]
    print("Saved to Supabase Vault.", "Test run requested; it should appear on GitHub within a minute."
          if request else "But the test dispatch did not start.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Token setup failed. Check GitHub and Vault access.")
