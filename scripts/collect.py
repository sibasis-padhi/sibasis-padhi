#!/usr/bin/env python3
"""Collect all-time commits authored by the configured GitHub user from all accessible branches."""
import os, sys, json, calendar, subprocess, tempfile, html
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import quote
import requests

API = "https://api.github.com"
USER = os.environ["GH_USER"].strip()
TOKEN = os.environ["ALL_REPOS_TOKEN"].strip()
PROFILE_REPO = os.environ.get("PROFILE_REPO", f"{USER}/{USER}").lower()
OUT = Path(os.environ.get("OUTPUT_DIR", "."))
if not USER or not TOKEN:
    sys.exit("GH_USER and ALL_REPOS_TOKEN are required.")

session = requests.Session()
session.headers.update({
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {TOKEN}",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "all-branch-historical-contribution-graph"
})

def get(url, params=None):
    response = session.get(url, params=params, timeout=60)
    if response.status_code >= 400:
        raise RuntimeError(f"GitHub API returned HTTP {response.status_code}: {response.text[:250]}")
    return response

def pages(url, params=None):
    items = []
    while url:
        response = get(url, params)
        data = response.json()
        if not isinstance(data, list):
            raise RuntimeError("Expected a paginated GitHub API list.")
        items.extend(data)
        url = response.links.get("next", {}).get("url")
        params = None
    return items

account = get(f"{API}/user").json()
if account["login"].lower() != USER.lower():
    sys.exit(f"The token belongs to {account['login']}, not {USER}.")
login = account["login"].lower()

# Attribute commits to verified account emails and both standard noreply formats.
emails = {
    item["email"].strip().lower()
    for item in pages(f"{API}/user/emails")
    if item.get("verified") and item.get("email")
}
emails.update({
    f"{account['id']}+{login}@users.noreply.github.com",
    f"{login}@users.noreply.github.com",
})

# These are repositories visible to this authenticated user via the GitHub API.
repos = pages(f"{API}/user/repos", {
    "visibility": "all",
    "affiliation": "owner,collaborator,organization_member",
    "per_page": 100,
    "sort": "full_name",
})
repos = [
    repo for repo in repos
    if f"{repo['owner']['login']}/{repo['name']}".lower() != PROFILE_REPO
]

# Use Git's full mirror clone so every current branch tip and its reachable history
# is available. Token is injected into process environment and never written to disk.
git_env = os.environ.copy()
git_env.update({
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "url.https://x-access-token:" + quote(TOKEN, safe="") + "@github.com/.insteadOf",
    "GIT_CONFIG_VALUE_0": "https://github.com/",
})

unique = {}                       # (repository, SHA) -> UTC author date
branch_groups = defaultdict(set) # categories may overlap
repo_count = branch_count = 0
failed = []

def branch_category(name):
    name = name.lower()
    if name in {"main", "master"}: return "main / master"
    if name in {"dev", "develop", "development"}: return "development"
    if name.startswith(("feature/", "feature-", "feat/")): return "feature"
    if name.startswith(("release/", "release-")): return "release"
    if name.startswith(("hotfix/", "hotfix-")): return "hotfix"
    return "other branches"

with tempfile.TemporaryDirectory(prefix="all-branch-history-") as temp:
    base = Path(temp)
    for index, repo in enumerate(repos, 1):
        full_name = f"{repo['owner']['login']}/{repo['name']}"
        mirror = base / f"repo-{index}.git"
        try:
            subprocess.run(
                ["git", "clone", "--mirror", "--quiet",
                 f"https://github.com/{full_name}.git", str(mirror)],
                env=git_env, check=True, capture_output=True, text=True, timeout=900
            )
            refs = subprocess.run(
                ["git", "--git-dir", str(mirror), "for-each-ref",
                 "--format=%(refname)", "refs/heads/"],
                check=True, capture_output=True, text=True, timeout=120
            ).stdout.splitlines()
            repo_count += 1
            for ref in refs:
                branch_count += 1
                branch_name = ref.removeprefix("refs/heads/")
                log = subprocess.run(
                    ["git", "--git-dir", str(mirror), "log", ref,
                     "--format=%H%x1f%aI%x1f%ae"],
                    check=True, capture_output=True, text=True, timeout=900
                ).stdout
                category = branch_category(branch_name)
                for line in log.splitlines():
                    fields = line.split("\x1f")
                    if len(fields) != 3:
                        continue
                    sha, author_date, author_email = fields
                    if author_email.strip().lower() not in emails:
                        continue
                    try:
                        day = datetime.fromisoformat(
                            author_date.replace("Z", "+00:00")
                        ).astimezone(timezone.utc).date().isoformat()
                    except ValueError:
                        continue
                    key = (full_name.lower(), sha)
                    unique[key] = day
                    branch_groups[category].add(key)
        except Exception:
            # Do not expose exception text because Git can include credential URLs.
            failed.append(full_name)
            print("A repository failed to scan; details withheld to protect credentials.", file=sys.stderr)

if failed:
    sys.exit(
        f"Aborting: {len(failed)} repositories failed to scan. "
        "Check token access, organization SSO approval and repository availability. "
        "No partial result will be published."
    )

daily = Counter(unique.values())
years = sorted({date[:4] for date in daily})
if not years:
    years = [str(datetime.now(timezone.utc).year)]

stats = {
    "username": login,
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "period": "all available history reachable from current branch tips",
    "total_unique_commits": len(unique),
    "repositories_scanned": repo_count,
    "branches_scanned": branch_count,
    "active_days_all_time": len(daily),
    "daily": dict(sorted(daily.items())),
    "yearly_totals": {
        year: sum(count for date, count in daily.items() if date.startswith(year))
        for year in years
    },
    "branch_categories": {
        category: len(commits) for category, commits in sorted(branch_groups.items())
    },
    "years": years,
}
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")

# A separate SVG heatmap for each historical year, Monday-first.
def make_year_svg(year):
    year_num = int(year)
    start = datetime(year_num, 1, 1).date()
    end = datetime(year_num, 12, 31).date()
    start_ordinal = start.toordinal() - start.weekday()
    end_ordinal = end.toordinal() + (6 - end.weekday())
    days = [datetime.fromordinal(n).date()
            for n in range(start_ordinal, end_ordinal + 1)]
    values = {
        date: count for date, count in daily.items()
        if date.startswith(year)
    }
    max_count = max(values.values(), default=0)
    cell, gap, left, top = 11, 3, 36, 24
    week_count = len(days) // 7
    width = left + week_count * (cell + gap) + 8
    height = top + 7 * (cell + gap) + 30
    palette = ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]

    def level(count):
        if count <= 0: return 0
        if max_count <= 1: return 4
        ratio = count / max_count
        if ratio <= .25: return 1
        if ratio <= .50: return 2
        if ratio <= .75: return 3
        return 4

    rects = []
    for index, day in enumerate(days):
        if day.year != year_num:
            continue
        count = values.get(day.isoformat(), 0)
        x = left + (index // 7) * (cell + gap)
        y = top + day.weekday() * (cell + gap)
        label = html.escape(f"{count} commits on {day.isoformat()}")
        rects.append(
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
            f'fill="{palette[level(count)]}"><title>{label}</title></rect>'
        )

    month_labels = []
    for month in range(1, 13):
        first_day = datetime(year_num, month, 1).date()
        week = (first_day.toordinal() - start_ordinal) // 7
        month_labels.append(
            f'<text x="{left + week * (cell + gap)}" y="13" '
            f'font-size="10" fill="#57606a">{calendar.month_abbr[month]}</text>'
        )
    total = sum(values.values())
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" rx="8" fill="#ffffff"/>'
        '<g font-family="Arial,sans-serif">' + "".join(month_labels) +
        f'<text x="0" y="{top+9}" font-size="9" fill="#57606a">Mon</text>'
        f'<text x="0" y="{top+3*(cell+gap)+9}" font-size="9" fill="#57606a">Wed</text>'
        f'<text x="0" y="{top+5*(cell+gap)+9}" font-size="9" fill="#57606a">Fri</text>'
        + "".join(rects) +
        f'<text x="{left}" y="{height-5}" font-size="10" fill="#57606a">'
        f'{total} commits · {year_num} · all branches</text>'
        '</g></svg>'
    )

year_dir = OUT / "assets" / "years"
year_dir.mkdir(parents=True, exist_ok=True)
for year in years:
    (year_dir / f"{year}.svg").write_text(make_year_svg(year), encoding="utf-8")

# Combined overview for a single image in the GitHub profile README.
combined = []
for year in years:
    combined.append(
        f'<text x="0" y="18" font-family="Arial,sans-serif" font-size="14" '
        f'font-weight="bold" fill="#24292f">{year} · '
        f'{stats["yearly_totals"][year]} commits</text>'
    )
    # Embed each year's vector group by referencing its SVG image.
    combined.append(
        f'<image href="years/{year}.svg" x="0" y="{(len(combined)//2)*170+24}" '
        f'width="720" height="140" preserveAspectRatio="xMinYMin meet"/>'
    )
# The profile README can embed this overview SVG; dashboard links individual years.
overview_height = max(180, len(years) * 170 + 20)
overview = (
    f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    f'width="760" height="{overview_height}" viewBox="0 0 760 {overview_height}">'
    '<rect width="100%" height="100%" rx="8" fill="#ffffff"/>'
    + "".join(
        f'<text x="0" y="{i*170+16}" font-family="Arial,sans-serif" font-size="14" '
        f'font-weight="bold" fill="#24292f">{year} · {stats["yearly_totals"][year]} commits</text>'
        f'<image x="0" y="{i*170+22}" width="760" height="140" '
        f'xlink:href="years/{year}.svg" preserveAspectRatio="xMinYMin meet"/>'
        for i, year in enumerate(years)
    )
    + '</svg>'
)
(OUT / "assets/all-years-contributions.svg").write_text(overview, encoding="utf-8")
print(
    f"Collected {len(unique)} unique commits from {repo_count} repositories "
    f"and {branch_count} branches; generated {len(years)} yearly graphs."
)
