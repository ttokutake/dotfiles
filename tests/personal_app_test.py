"""Synthetic GitHub responses. No network, credentials or real member data."""
import base64
import io
from contextlib import redirect_stdout
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/personal-app-bootstrap"))
import check


def workflow(text):
    return {"content": base64.b64encode(text.encode()).decode()}


def fixture():
    return {
        "": dict(check.MERGE, security_and_analysis={
            key: {"status": "enabled"} for key in ("secret_scanning", "secret_scanning_push_protection")}),
        "/contents/renovate.json": workflow('{"extends":["config:recommended"],"automerge":true}'),
        "/branches/main": {"protected": True, "sha": "abc"},
        "/contents/.github/workflows": ["ci.yml"],
        "/contents/.github/workflows/ci.yml": workflow("""
name: CI
on:
  pull_request:
  push: {branches: [main]}
jobs:
  checks: {runs-on: ubuntu-latest}
  e2e: {runs-on: ubuntu-latest}
  verify: {needs: [checks, e2e]}
  publish:
    needs: verify
    environment: cloudflare-production
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    env:
      ACCOUNT: ${{ vars.CLOUDFLARE_ACCOUNT_ID }}
      TOKEN: ${{ secrets.CLOUDFLARE_DEPLOY_TOKEN }}
"""),
        "/actions/workflows": [[".github/workflows/ci.yml", "CI", "active"]],
        "/code-scanning/default-setup": {"state": "configured", "schedule": "weekly",
                                         "languages": ["javascript-typescript", "actions"]},
        "/vulnerability-alerts": True,
        "/automated-security-fixes": False,
        "/rulesets": [{"name": "main", "id": 42}],
        "/rulesets/42": {
            "target": "branch", "enforcement": "active", "bypass": 0,
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
            "rules": [
                {"type": "deletion"}, {"type": "non_fast_forward"},
                {"type": "pull_request", "parameters": {
                    "allowed_merge_methods": ["merge"], "required_approving_review_count": 0,
                    "require_extra_approval_for_unattributed_changes": True}},
                {"type": "code_scanning", "parameters": {"code_scanning_tools": [check.CODEQL]}},
                {"type": "required_status_checks", "parameters": {
                    "strict_required_status_checks_policy": True, "do_not_enforce_on_create": False,
                    "required_status_checks": [{"context": "verify", "integration_id": 15368}]}},
            ],
        },
        "/environments": [{"name": check.PROD, "deployment_branch_policy": {"custom_branch_policies": True}}],
        "/environments/cloudflare-production/deployment-branch-policies": [["branch", "main"]],
        "/environments/cloudflare-production/variables": [],
        "/environments/cloudflare-production/secrets": [check.DEPLOY],
        "/actions/variables": [check.ACCOUNT],
        "/actions/secrets": [],
    }


class Comparison(unittest.TestCase):
    def setUp(self):
        self.data = fixture()

    def get(self, repo, path, *args, **kwargs):
        value = self.data[path.split("?")[0]]
        if isinstance(value, Exception):
            raise value
        return value

    def test_clean(self):
        _, diff, unknown, uses, _ = check.compare("podcast-player", self.get)
        self.assertEqual((diff, unknown), ([], []))
        self.assertIn("ci.yml/publish@cloudflare-production secrets.CLOUDFLARE_DEPLOY_TOKEN", uses)

    def test_incomplete(self):
        self.data["/actions/secrets"] = OSError("403")
        del self.data["/rulesets/42"]["bypass"]
        _, diff, unknown, _, _ = check.compare("podcast-player", self.get)
        self.assertFalse(diff)
        self.assertIn("403", str(unknown))
        self.assertIn("bypass", unknown)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(check.report({"app": check.compare("podcast-player", self.get)}))

    def test_renovate_semantic_comparison(self):
        results = {repo: check.compare(repo, self.get) for repo in check.PUBLIC}
        self.data["/contents/renovate.json"] = workflow('{"automerge":true,"extends":["config:recommended"]}')
        results["reordered"] = check.compare("nba-scores", self.get)
        self.data["/contents/renovate.json"] = workflow('{"extends":["config:recommended"]}')
        results["simplified"] = check.compare("nba-scores", self.get)
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(check.report(results))
        self.assertIn("reordered abc 差分 0", output.getvalue())
        self.assertIn("simplified abc 差分 1", output.getvalue())
        self.assertIn("renovate.json automerge", output.getvalue())

    def test_job_trigger_and_active_registration(self):
        path = "/contents/.github/workflows/ci.yml"
        source = base64.b64decode(self.data[path]["content"]).decode()
        self.data[path] = workflow(source.replace("pull_request:", "workflow_dispatch:")
                                   .replace("  verify:", "  legacy:").replace("needs: verify", "needs: legacy"))
        self.data["/actions/workflows"] = [[".github/workflows/ci.yml", "Verify", "disabled_manually"]]
        diff = str(check.compare("podcast-player", self.get)[1])
        for key in ("triggers", "jobs mismatch", "publish needs", "disabled_manually", "Verify"):
            self.assertIn(key, diff)

    def test_registration_and_use_are_independent(self):
        self.data["/actions/variables"] = ["CLOUDFLARE_WORKER_TAG"]
        self.data["/environments/cloudflare-production/secrets"] = [check.DEPLOY, "OLD"]
        path = "/contents/.github/workflows/ci.yml"
        source = base64.b64decode(self.data[path]["content"]).decode()
        self.data[path] = workflow(source.replace(check.DEPLOY, "CLOUDFLARE_WRITE_TOKEN"))
        diff = str(check.compare("podcast-player", self.get)[1])
        for key in ("missing CLOUDFLARE_ACCOUNT_ID", "extra CLOUDFLARE_WORKER_TAG", "extra OLD",
                    "missing use ci.yml", "unexpected ci.yml/publish", "legacy ci.yml"):
            self.assertIn(key, diff)

    def test_missing_renovate_and_hidden_security_are_unknown(self):
        self.data["/contents/renovate.json"] = OSError("403")
        del self.data[""]["security_and_analysis"]
        _, diff, unknown, _, config = check.compare("podcast-player", self.get)
        self.assertFalse(diff)
        self.assertIsNone(config)
        self.assertIn("renovate.json?ref=abc (403)", str(unknown))
        self.assertIn("secret_scanning_push_protection", unknown)

    def test_name_only_and_403(self):
        with patch.object(check.subprocess, "run") as call:
            call.return_value.returncode = 1
            call.return_value.stderr = b"HTTP 403: response must stay private"
            with self.assertRaisesRegex(OSError, "^403$"):
                check.fetch("photo-backup", "/environments/cloudflare-production/variables")
            args = call.call_args[0][0]
            self.assertEqual(args[args.index("--json") + 1], "name")
            self.assertEqual(args[-2:], ["--env", check.PROD])

    def test_retired_drift_gate(self):
        self.data["/contents/.github/workflows"].append("access-drift.yml")
        self.data["/contents/.github/workflows/access-drift.yml"] = workflow("""
name: Production Access drift
jobs:
  report:
    steps: [{run: 'gh api -f context="Workers Builds / production drift"'}]
""")
        self.data["/rulesets/42"]["rules"][-1]["parameters"]["required_status_checks"].append(
            {"context": "Workers Builds / production drift", "integration_id": 15368})
        diff = str(check.compare("supermarket-flyers", self.get)[1])
        self.assertIn("workflow extra access-drift.yml", diff)
        self.assertIn("legacy access-drift.yml", diff)
        self.assertIn("required extra", diff)

    def test_audit_trigger_exceptions(self):
        audit = {"audit": {}}
        events = {"workflow_dispatch": "", "workflow_call": {}}
        self.assertFalse(check.workflow_diff("photo-backup", "access-audit.yml", events, audit))
        self.assertTrue(check.workflow_diff("supermarket-flyers", "access-audit.yml", events, audit))
        self.assertFalse(check.workflow_diff("supermarket-flyers", "access-audit.yml",
                                             {"workflow_dispatch": "", "schedule": [{"cron": "0 0 * * *"}]}, audit))

    def test_drift(self):
        self.data[""]["allow_squash_merge"] = True
        self.data["/rulesets/42"]["bypass"] = 1
        self.data["/rulesets/42"]["rules"][-1]["parameters"]["required_status_checks"] = []
        self.data["/actions/secrets"] = ["CLOUDFLARE_WRITE_TOKEN"]
        self.data["/environments/cloudflare-production/deployment-branch-policies"].append(["tag", "main"])
        self.data["/automated-security-fixes"] = True
        self.data["/actions/workflows"].append([".github/workflows/codeql.yml", "CodeQL", "disabled_manually"])
        diff = check.compare("shared-shopping-list", self.get)[1]
        for label in ["allow_squash_merge", "bypass", "verify", "CLOUDFLARE_WRITE_TOKEN", "tag",
                      "Dependabot", "codeql.yml", "access-audit.yml", "cloudflare-read", "ACCESS_ALLOWED_EMAILS_JSON"]:
            self.assertIn(label, str(diff))


if __name__ == "__main__":
    unittest.main()
