import json
from pathlib import Path
import runpy
import unittest


MODULE = runpy.run_path(str(Path(__file__).with_name("prune-actions-artifacts.py")))


def sha(n):
    return f"{n:040x}"


def archive(n, **overrides):
    return {
        "id": n, "name": f"production-{sha(n)}", "expired": False,
        "created_at": f"2026-12-29T08:00:{n:02d}Z",
        "workflow_run": {
            "id": n, "head_branch": "main", "head_sha": sha(n),
            "repository_id": 25, "head_repository_id": 25,
        },
        **overrides,
    }


def run(n, **overrides):
    return {
        "head_sha": sha(n), "status": "completed", "conclusion": "success",
        "path": ".github/workflows/deploy.yml", **overrides,
    }


class ArtifactPolicyTest(unittest.TestCase):
    def test_selects_completed_artifacts_and_preserves_a_live_and_rollback_copy(self):
        rows = [archive(n) for n in range(1, 10)]
        rows += [archive(10, name="signed-proof"), archive(11, expired=True), archive(4)]
        rule = MODULE["Rule"](r"production-[0-9a-f]{40}", "deploy.yml", 5, True, True)

        def lookup(n):
            if n == 9:
                return run(n, status="in_progress")
            if n == 8:
                return run(n, path=".github/workflows/other.yml")
            return run(n, conclusion="failure" if n in (6, 7) else "success")

        completed = MODULE["completed_group"](rule, rows, 25, lookup)
        self.assertEqual(MODULE["obsolete"](completed, 5, [sha(1), sha(7)]), [2, 3])

    def test_dry_run_and_release_change_never_delete(self):
        rows = [archive(n) for n in range(1, 8)]
        rule = MODULE["Rule"](r"production-[0-9a-f]{40}", "deploy.yml", 5, True, True)
        deleted = []

        def api(*args):
            if args[0] == "--paginate":
                return json.dumps([{"artifacts": rows[:4]}, {"artifacts": rows[4:]}]).encode()
            if "ref/heads/main" in args[0]:
                return sha(7).encode()
            if args[0] == "--method":
                deleted.append(int(args[2].rsplit("/", 1)[1]))
                return b""
            return json.dumps(run(int(args[0].rsplit("/", 1)[1]))).encode()

        prune = MODULE["prune"]
        policy = prune.__globals__
        originals = policy["RULES"]
        self.addCleanup(policy.__setitem__, "RULES", originals)
        policy["RULES"] = (rule,)
        self.assertEqual(prune(False, 25, api, lambda _: sha(7)), 2)
        releases = iter([sha(7), sha(1)])
        with self.assertRaisesRegex(ValueError, "changed"):
            prune(True, 25, api, lambda _: next(releases))
        self.assertEqual(deleted, [])


if __name__ == "__main__":
    unittest.main()
