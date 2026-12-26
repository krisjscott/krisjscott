import json
import os
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

USER = "krisjscott"
PROFILE = f"{USER}/{USER}"
START = "<!-- CURRENT-PROJECT:START -->"
END = "<!-- CURRENT-PROJECT:END -->"


def api(path):
    # Token (if present) only raises the rate limit; the script still
    # publishes public repos only, checked explicitly below.
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "public-profile-updater",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request("https://api.github.com" + path, headers=headers)
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def latest_pushed():
    # The public events feed can lag or drop recent pushes for days at a time,
    # so select the project from the repos API instead: pushed_at advances on
    # every push to a public repo. Candidates are skipped unless both the repo
    # and a resolvable HEAD commit check out as public.
    repos = api(f"/users/{USER}/repos?type=owner&sort=pushed&direction=desc&per_page=20")
    if not isinstance(repos, list):
        raise ValueError("Invalid repos response")
    for repo in repos:
        name = repo.get("full_name", "")
        if name.lower() == PROFILE.lower():
            continue
        if repo.get("private") is not False:
            continue  # unauthenticated listing is public-only; verify anyway
        pushed_at = repo.get("pushed_at")
        if not pushed_at:
            continue  # created but never pushed to
        commits = api(f"/repos/{name}/commits?per_page=1")
        if not isinstance(commits, list) or not commits:
            continue  # empty repository; try the next one
        head = commits[0].get("sha", "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", head) or int(head, 16) == 0:
            continue
        message = commits[0]["commit"]["message"].splitlines()[0]
        date = datetime.strptime(pushed_at, "%Y-%m-%dT%H:%M:%SZ")
        return name, head, message, date
    return None


def safe_text(text):
    # Plain text, not Markdown/HTML, even for hostile commit messages.
    text = " ".join(text.split())
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C"))
    return "".join(c if c.isalnum() or c == " " else f"&#{ord(c)};"
                   for c in text[:180])


def update(path=Path("README.md")):
    original = path.read_text(encoding="utf-8")
    if (original.count(START) != 1 or original.count(END) != 1
            or original.index(START) >= original.index(END)):
        raise ValueError("README needs one ordered pair of CURRENT-PROJECT markers")
    latest = latest_pushed()
    if latest is None:
        print("No public push found; README unchanged.")
        return
    repo, head, message, when = latest
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid repository name")
    date = when.strftime("%d %b %Y, %H:%M UTC")
    block = (f'\n**Currently working on:** '
             f'[{safe_text(repo.split("/", 1)[1])}](https://github.com/{repo})\n\n'
             f'Latest public push: {date} | '
             f'[{head[:7]}](https://github.com/{repo}/commit/{head})\n\n'
             f'{safe_text(message)}\n')
    before, rest = original.split(START, 1)
    _, after = rest.split(END, 1)
    updated = before + START + block + END + after
    if updated != original:
        path.write_text(updated, encoding="utf-8")
        print("Updated current-project block.")
    else:
        print("Current-project block already up to date.")


if __name__ == "__main__":
    try:
        update()
    except HTTPError as e:
        print(f"GitHub API returned {e.code}; existing README preserved.",
              file=sys.stderr)
        sys.exit(0 if e.code in (403, 429) else 1)
    except Exception:
        print("Update failed; existing README preserved. Check API access and markers.",
              file=sys.stderr)
        sys.exit(1)
