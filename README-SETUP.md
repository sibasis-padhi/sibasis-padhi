# Historical all-branch contribution graphs

This project creates a separate yearly contribution heatmap for every year represented in the commits authored by the configured GitHub account and reachable from current branch tips.

## What it counts
- All history reachable from every current branch in each repository visible to the configured token.
- Public and private repositories the token can access.
- Commits whose author email matches a verified account email or a standard GitHub noreply address.
- A commit is counted once per repository in the all-time total, even if multiple branches contain it.

## Important limitations
- This does not modify GitHub's official contribution graph.
- It cannot recover commits that are no longer reachable from any current branch (for example, history removed by force-push or deleted branches).
- It does not include repositories outside the authenticated account's accessible repository list.
- Organizations may require SSO authorization for the token.
- Private repository names, branch names, messages and source code are not published; aggregate counts are public.
- Branch category counts can overlap because a commit may be reachable from multiple branches.
- The collector aborts if any listed repository fails to scan, rather than publishing partial totals.

## Setup
1. Use the public profile repository named exactly `sibasis-padhi`.
2. Reuse your existing classic PAT if it has `repo`, `read:user`, and `user:email` scopes and access to the intended repositories. Otherwise create or update a token.
3. In the profile repository, open Settings → Secrets and variables → Actions → New repository secret.
4. Name the secret `ALL_REPOS_TOKEN`; paste the existing token as its value. Do not put it in a file.
5. Ensure Actions are enabled and workflow permissions allow contents write.
6. Upload the `.github`, `scripts`, `requirements.txt`, `docs` and `assets` directories from this package to the repository.
7. Run Actions → Update historical all-branch contribution graphs → Run workflow.
8. Add the snippet below to the root README.
9. Enable GitHub Pages: Settings → Pages → Deploy from a branch → your default branch → `/docs`.

## Profile README snippet
```md
## Historical all-branch contributions

![All historical yearly contribution graphs](./assets/all-years-contributions.svg)

[Open the interactive yearly contribution dashboard](https://sibasis-padhi.github.io/sibasis-padhi/dashboard/)
```

## Local run
Install requirements, set `GH_USER`, `ALL_REPOS_TOKEN`, and `PROFILE_REPO`, then run:
`python scripts/collect.py`

The generated `stats.json`, `assets/all-years-contributions.svg`, and `assets/years/YYYY.svg` files are created by the collector.
