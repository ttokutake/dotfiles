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

    def test_flyer_unused_secret_and_double_deploy_guard(self):
        self.data["/actions/secrets"] = ["ACCESS_ALLOWED_EMAILS_JSON"]
        path = "/contents/.github/workflows/ci.yml"
        self.data[path] = workflow(base64.b64decode(self.data[path]["content"]).decode()
                                   + "    steps: [{name: Reject overlapping Workers Builds, run: test}]\n")
        diff = str(check.compare("supermarket-flyers", self.get)[1])
        self.assertIn("不要候補 repo secret ACCESS_ALLOWED_EMAILS_JSON", diff)
        self.assertNotIn("legacy ci.yml", diff)
        self.assertNotIn("不要候補", str(check.compare("shared-shopping-list", self.get)[1]))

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
        self.assertTrue(check.workflow_diff("photo-backup", "access-audit.yml", events, audit))
        self.assertTrue(check.workflow_diff("supermarket-flyers", "access-audit.yml", events, audit))
        self.assertFalse(check.workflow_diff("supermarket-flyers", "access-audit.yml",
                                             {"workflow_dispatch": "", "schedule": [{"cron": "0 0 * * *"}]}, audit))

    def test_shopping_drops_post_pr_audit(self):
        events = {"workflow_dispatch": "", "schedule": [{"cron": "37 22 * * *"}]}
        jobs = {"preflight": {}, "inspect": {}}
        self.assertFalse(check.workflow_diff("shared-shopping-list", "access-audit.yml", events, jobs))
        events["workflow_run"] = {"workflows": ["CI"], "types": ["completed"]}
        self.assertIn("移行差分 workflow_run", str(check.workflow_diff(
            "shared-shopping-list", "access-audit.yml", events, jobs)))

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


class PhotoReadiness(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.data["/contents/.github/workflows"].append("access-audit.yml")
        self.data["/actions/workflows"].append(
            [".github/workflows/access-audit.yml", "Production Access audit", "active"])
        self.data["/contents/.github/workflows/ci.yml"] = workflow("""
name: CI
on: {pull_request: '', push: {branches: [main]}}
jobs:
  verify: {}
  audit:
    needs: verify
    uses: ./.github/workflows/access-audit.yml
    if: &production github.event_name == 'push' && github.ref == 'refs/heads/main' && github.ref_protected && vars.PHOTO_BACKUP_MODE == 'publish'
  publish:
    needs: [verify, audit]
    environment: cloudflare-production
    if: *production
    env:
      ACCOUNT: ${{ vars.CLOUDFLARE_ACCOUNT_ID }}
      TOKEN: ${{ secrets.CLOUDFLARE_DEPLOY_TOKEN }}
      TARGET: ${{ secrets.PHOTO_BACKUP_TARGET }}
      PIN: ${{ vars.PHOTO_BACKUP_PIN }}
      AUTH: ${{ secrets.ACCESS_ALLOWED_EMAILS_JSON }}
""")
        self.data["/contents/.github/workflows/access-audit.yml"] = workflow("""
name: Production Access audit
on: {workflow_dispatch: {}, workflow_call: {}, schedule: [{cron: '0 0 * * *'}]}
jobs:
  audit:
    environment: cloudflare-read
    if: >-
      github.ref == 'refs/heads/main' && github.ref_protected &&
      (github.event_name != 'schedule' || (vars.PHOTO_BACKUP_MODE == 'publish' &&
      vars.PHOTO_BACKUP_PIN != '' && vars.CLOUDFLARE_ACCOUNT_ID != ''))
    steps: [{run: 'node infra/access.mjs'}]
    env:
      ACCOUNT: ${{ vars.CLOUDFLARE_ACCOUNT_ID }}
      TOKEN: ${{ secrets.CLOUDFLARE_READ_TOKEN }}
      TARGET: ${{ secrets.PHOTO_BACKUP_TARGET }}
      PIN: ${{ vars.PHOTO_BACKUP_PIN }}
""")
        self.data["/environments"].append({"name": check.READ, "deployment_branch_policy": {"custom_branch_policies": True}})
        self.data["/environments/cloudflare-read/deployment-branch-policies"] = [["branch", "main"]]
        self.data["/environments/cloudflare-read/variables"] = []
        self.data["/environments/cloudflare-read/secrets"] = self.audit = []
        self.data["/environments/cloudflare-production/secrets"] = self.prod = []
        self.data["/actions/variables"] = self.variables = []

    def compare(self):
        def get(repo, path, *args, **kwargs):
            if path.startswith("/actions/variables/"):
                self.assertEqual(path, "/actions/variables/PHOTO_BACKUP_MODE")
                self.assertEqual(args, ('[.value == "publish", .value == "OFF"]',))
            value = self.data[path.split("?")[0]]
            if isinstance(value, Exception):
                raise value
            return value
        return check.compare("photo-backup", get)[1:4]

    def test_off_unconfigured(self):
        diff, unknown, uses = self.compare()
        self.assertEqual((diff, unknown), ([], []))
        self.assertIn("PHOTO_BACKUP_MODE OFF (unconfigured)", uses)

    def test_production_email_registered_before_target(self):
        self.prod.append("ACCESS_ALLOWED_EMAILS_JSON")
        diff, unknown, uses = self.compare()
        self.assertEqual((diff, unknown), ([], []))
        self.assertIn("PHOTO_BACKUP_MODE OFF (unconfigured)", uses)
        self.assertIn("cloudflare-production 登録済み ACCESS_ALLOWED_EMAILS_JSON", uses)

    def test_photo_old_main_is_not_a_pass_even_when_off(self):
        self.prod.append(check.EMAILS)
        path = "/contents/.github/workflows/ci.yml"
        source = base64.b64decode(self.data[path]["content"]).decode()
        self.data[path] = workflow(source.replace(check.EMAILS, "MEMBERS"))
        diff, unknown, uses = self.compare()
        self.assertIn("移行差分 ci.yml/publish@cloudflare-production secrets.MEMBERS", diff)
        self.assertIn("missing use ci.yml@cloudflare-production ACCESS_ALLOWED_EMAILS_JSON", diff)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(check.report({"photo-backup": ("abc", diff, unknown, uses, {})}))

    def test_old_members_registration_is_extra(self):
        self.prod.append("MEMBERS")
        self.assertIn("cloudflare-production secrets extra MEMBERS", self.compare()[0])

    def test_schedule_needs_publish_and_settings_even_when_currently_off(self):
        path = "/contents/.github/workflows/access-audit.yml"
        source = base64.b64decode(self.data[path]["content"]).decode()
        for key in ["vars.PHOTO_BACKUP_MODE", "vars.PHOTO_BACKUP_PIN", "vars.CLOUDFLARE_ACCOUNT_ID"]:
            self.data[path] = workflow(source.replace(key, "true"))
            self.assertIn("check schedule guard", str(self.compare()[0]))

    def test_off_before_first_pin(self):
        self.variables.extend([check.ACCOUNT, check.MODE])
        self.data["/actions/variables/" + check.MODE] = [False, True]
        self.audit.extend([check.AUDIT, check.TARGET])
        self.prod.append(check.TARGET)
        diff, unknown, uses = self.compare()
        self.assertEqual((diff, unknown), ([], []))
        self.assertIn("PHOTO_BACKUP_MODE OFF (awaiting pin)", uses)

    def test_off_pinned(self):
        self.variables.extend([check.ACCOUNT, check.PIN])
        self.audit.extend([check.AUDIT, check.TARGET])
        self.prod.append(check.TARGET)
        diff, unknown, uses = self.compare()
        self.assertEqual((diff, unknown), ([], []))
        self.assertIn("PHOTO_BACKUP_MODE OFF (pinned)", uses)

    def test_partial_target_and_legacy_variable(self):
        self.variables.extend([check.ACCOUNT, check.TARGET])
        self.audit.extend([check.AUDIT, check.TARGET])
        diff, _, _ = self.compare()
        self.assertIn("repo variables extra PHOTO_BACKUP_TARGET", diff)
        self.assertIn("cloudflare-production secrets missing PHOTO_BACKUP_TARGET", diff)
        self.audit.remove(check.TARGET)
        self.prod.append(check.TARGET)
        self.assertIn("cloudflare-read secrets missing PHOTO_BACKUP_TARGET", self.compare()[0])

    def test_publish_requires_all_settings(self):
        self.variables.append(check.MODE)
        self.data["/actions/variables/" + check.MODE] = [True, False]
        diff, unknown, _ = self.compare()
        self.assertFalse(unknown)
        self.assertEqual(len(diff), 7)
        for key in [check.ACCOUNT, check.PIN, check.TARGET, check.EMAILS, check.DEPLOY, check.AUDIT]:
            self.assertIn("missing " + key, str(diff))
        self.variables.extend([check.ACCOUNT, check.PIN])
        self.audit.extend([check.TARGET, check.AUDIT])
        self.prod.extend([check.TARGET, check.DEPLOY, check.EMAILS])
        self.assertEqual(self.compare()[:2], ([], []))

    def test_daily_and_fail_closed(self):
        self.variables.append(check.MODE)
        self.data["/actions/variables/" + check.MODE] = [True, False]
        path = "/contents/.github/workflows/access-audit.yml"
        source = base64.b64decode(self.data[path]["content"]).decode()
        self.data[path] = workflow(source.replace(", schedule: [{cron: '0 0 * * *'}]", "")
                                   .replace("    steps:", "    continue-on-error: true\n    steps:")
                                   + "\npermissions: {statuses: write}\n")
        diff = str(self.compare()[0])
        for label in ["daily own binding", "continue-on-error", "PR status write"]:
            self.assertIn(label, diff)

    def test_wrong_secret_is_not_optional(self):
        self.prod.append("MEMBER_TYPO")
        self.audit.append(check.EMAILS)
        diff, _, _ = self.compare()
        self.assertIn("cloudflare-production secrets extra MEMBER_TYPO", diff)
        self.assertIn("cloudflare-read secrets extra " + check.EMAILS, diff)

    def test_mode_denied_or_invalid_never_counts_as_off(self):
        self.variables.append(check.MODE)
        self.data["/actions/variables/" + check.MODE] = OSError("403")
        _, unknown, uses = self.compare()
        self.assertIn("403", str(unknown))
        self.assertNotIn("MODE OFF", str(uses))
        self.data["/actions/variables/" + check.MODE] = [False, False]
        self.assertIn("invalid PHOTO_BACKUP_MODE", self.compare()[0])


if __name__ == "__main__":
    unittest.main()
