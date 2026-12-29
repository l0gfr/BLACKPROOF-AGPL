"""Keep a bounded set of known, completed GitHub Actions artifacts."""

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
import os
import re
import subprocess


@dataclass(frozen=True)
class Rule:
    pattern: str
    workflow: str
    keep: int
    main: bool | None = None
    release: bool = False
    marker: tuple[str, str] | None = None


REPOSITORY = "l0gfr/BLACKPROOF-AGPL"
RULES = (
    Rule('blackproof-static-[0-9a-f]{40}', 'ci.yml', 5),
    Rule('blackproof-production-[0-9a-f]{40}', 'deploy-production.yml', 5, True, True, ('https://blackproof.fr/api/status.json', 'releaseCommit')),
)
SHA = re.compile(r"[0-9a-f]{40}")


def positive_int(value):
    return type(value) is int and value > 0


def completed_group(rule, rows, repository_id, get_run):
    known = {}
    for row in rows:
        run = row.get("workflow_run") or {}
        main = run.get("head_branch") == "main"
        if (
            row["expired"] is False
            and re.fullmatch(rule.pattern, row["name"])
            and positive_int(row["id"])
            and positive_int(run.get("id"))
            and run.get("repository_id") == repository_id
            and run.get("head_repository_id") == repository_id
            and (rule.main is None or rule.main == main)
        ):
            known[row["id"]] = row
    if len(known) <= rule.keep:
        return []
    completed = []
    for row in known.values():
        run = get_run(row["workflow_run"]["id"])
        if run["status"] != "completed" or run["path"] != f".github/workflows/{rule.workflow}":
            continue
        sha = run["head_sha"]
        if rule.release and (not SHA.fullmatch(sha) or not row["name"].endswith("-" + sha)):
            continue
        completed.append((row, run))
    return sorted(
        completed,
        key=lambda item: (datetime.fromisoformat(item[0]["created_at"]), item[0]["id"]),
        reverse=True,
    )


def obsolete(completed, keep, protected_revisions=()):
    protected = set(protected_revisions)
    if protected:
        verified = [
            run["head_sha"] for _, run in completed
            if run["conclusion"] == "success" and run["head_sha"] not in protected
        ]
        protected.update(list(dict.fromkeys(verified))[:2])
    ids = set()
    for row, run in completed:
        if run["head_sha"] in protected:
            ids.add(row["id"])
            protected.remove(run["head_sha"])
    for row, _ in completed:
        if len(ids) >= keep:
            break
        ids.add(row["id"])
    return [row["id"] for row, _ in reversed(completed) if row["id"] not in ids]


def github(*args):
    return subprocess.check_output(
        ["gh", "api", "--hostname", "github.com", *args], timeout=30
    )


def live_revision(rule):
    if rule.marker:
        url, field = rule.marker
        response = subprocess.check_output([
            "curl", "--fail", "--silent", "--show-error", "--max-time", "10",
            "--max-filesize", "16384", url,
        ], timeout=15)
        revision = json.loads(response)[field]
    else:
        revision = os.environ.get("VERIFIED_DEPLOY_SHA")
    if not isinstance(revision, str) or not SHA.fullmatch(revision):
        raise ValueError("Exact deployed revision unavailable")
    return revision


def prune(apply, repository_id, api=github, probe=live_revision):
    root = f"repos/{REPOSITORY}"
    pages = json.loads(api("--paginate", "--slurp", f"{root}/actions/artifacts?per_page=100"))
    rows = [row for page in pages for row in page["artifacts"]]
    runs_by_id = {}

    def get_run(run_id):
        if run_id not in runs_by_id:
            runs_by_id[run_id] = json.loads(api(f"{root}/actions/runs/{run_id}"))
        return runs_by_id[run_id]

    removed = 0
    for rule in RULES:
        completed = completed_group(rule, rows, repository_id, get_run)
        if len(completed) <= rule.keep:
            continue
        protected = []
        if rule.release:
            live = probe(rule)
            main = api(f"{root}/git/ref/heads/main", "--jq", ".object.sha").decode().strip()
            if not SHA.fullmatch(main):
                raise ValueError("Exact main revision unavailable")
            protected = [live, main]

        candidates = obsolete(completed, rule.keep, protected)
        if apply and candidates:
            if rule.release and probe(rule) != live:
                raise ValueError("Public release changed during inventory")
            for artifact_id in candidates:
                api("--method", "DELETE", f"{root}/actions/artifacts/{artifact_id}", "--silent")
        removed += len(candidates)
    print(f"{'Removed' if apply else 'Eligible'}: {removed} Actions archives")
    return removed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if os.environ.get("GITHUB_REPOSITORY") != REPOSITORY:
        raise ValueError("Unexpected repository")
    prune(args.apply, int(os.environ["GITHUB_REPOSITORY_ID"]))
