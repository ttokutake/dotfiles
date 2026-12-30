"""Read-only comparison of personal apps. Never print API bodies or workflow values."""
import base64
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

try:
    import yaml
except ImportError:
    sys.exit("未確認: Python に PyYAML が必要です。SKILL.md の定期点検を参照してください。")

PUBLIC = ("podcast-player", "rss-feed-reader", "weather-forecast", "nba-scores")
PRIVATE = ("supermarket-flyers", "shared-shopping-list", "photo-backup")
PROD, READ = "cloudflare-production", "cloudflare-read"
DEPLOY, AUDIT = "CLOUDFLARE_DEPLOY_TOKEN", "CLOUDFLARE_READ_TOKEN"
ACCOUNT = "CLOUDFLARE_ACCOUNT_ID"
MODE, PIN, TARGET = "PHOTO_BACKUP_MODE", "PHOTO_BACKUP_PIN", "PHOTO_BACKUP_TARGET"
EMAILS = "ACCESS_ALLOWED_EMAILS_JSON"
MERGE = dict(default_branch="main", allow_merge_commit=True, allow_squash_merge=False,
             allow_rebase_merge=False, allow_auto_merge=True, delete_branch_on_merge=True)
CODEQL = dict(tool="CodeQL", security_alerts_threshold="high_or_higher", alerts_threshold="errors")


def fetch(repo, path, query=".", *, disabled_on_404=False):
    # Accept only the name projection from gh, never a raw variable list.
    listing = re.fullmatch(r"/(?:actions|environments/([^/]+))/(variable|secret)s", path)
    if listing:
        env, kind = listing.groups()
        cmd = ["gh", kind, "list", "-R", f"ttokutake/{repo}", "--json", "name", "--jq", "[.[].name]"]
        if env:
            cmd.extend(["--env", env])
    else:
        cmd = ["gh", "api", f"repos/ttokutake/{repo}{path}", "--method", "GET", "--jq", query]
    result = subprocess.run(cmd, capture_output=True, timeout=30)
    if result.returncode:
        status = re.search(rb"HTTP (\d+)", result.stderr)
        code = status[1].decode() if status else "gh"
        if disabled_on_404 and code == "404":
            return False
        raise OSError(code)
    if path == "/vulnerability-alerts":
        return True  # 204
    return json.loads(result.stdout)


def daily(events):
    return any(re.fullmatch(r"\d+ \d+ \* \* \*", item.get("cron", ""))
               for item in events.get("schedule") or [])


def workflow_diff(repo, file, events, jobs):
    issues = []
    events = events if isinstance(events, dict) else {}
    if file == "ci.yml":
        if set(events) != {"pull_request", "push"} or events.get("push") != {"branches": ["main"]} or events.get("pull_request") not in ("", {"branches": ["main"]}):
            issues.append(file + " triggers (pull_request, push main)")
        expected = {"verify", "publish"}
        if repo in PRIVATE:
            expected.add("audit")
        if repo not in ("shared-shopping-list", "photo-backup"):
            expected.update(("checks", "e2e"))
        if jobs.get("verify", {}).get("name", "verify") != "verify":
            issues.append("verify job name")
        for job, gates in [("publish", {"verify", "audit"} & expected),
                           ("verify", {"checks", "e2e"} & expected), ("audit", {"verify"})]:
            if job in jobs:
                needs = jobs[job].get("needs", [])
                if gates - set([needs] if isinstance(needs, str) else needs):
                    issues.append(f"{file}/{job} needs {sorted(gates)}")
        if repo in PRIVATE:
            audit, publish = jobs.get("audit", {}), jobs.get("publish", {})
            if (not audit.get("if") or audit.get("if") != publish.get("if")
                    or re.search(r"\b(always|failure|cancelled)\s*\(", publish.get("if", ""))):
                issues.append("ci.yml audit/publish guard")
        if repo == "photo-backup" and jobs.get("audit", {}).get("uses") != "./.github/workflows/access-audit.yml":
            issues.append("ci.yml/audit must call access-audit.yml")
    else:
        expected = {"preflight", "inspect"} if repo == "shared-shopping-list" else {"audit"}
        triggers = {"workflow_dispatch", "schedule"}
        if repo == "photo-backup":
            triggers.add("workflow_call")
            guard = jobs.get("audit", {}).get("if", "")
            if not daily(events):
                issues.append(file + " 移行差分 daily own binding audit")
            elif not ("'schedule'" in guard and "vars.PHOTO_BACKUP_MODE == 'publish'" in guard
                      and all(f"vars.{key} != ''" in guard for key in (PIN, ACCOUNT))):
                issues.append(file + " check schedule guard (publish, PIN, account)")
        elif not daily(events):
            issues.append(file + " daily own binding audit")
        if "workflow_run" in events:
            issues.append(file + " 移行差分 workflow_run")
        if set(events) - {"workflow_run", "schedule"} != triggers - {"schedule"}:
            issues.append(file + " triggers " + str(sorted(triggers)))
    if set(jobs) != expected:
        issues.append(file + " jobs mismatch " + str(sorted(set(jobs) ^ expected)))
    return issues


def compare(repo, get=fetch):
    diff, unknown, uses = [], [], []

    def read(path, *args, **kwargs):
        try:
            value = get(repo, path, *args, **kwargs)
            if value is not None:
                if isinstance(value, list) and len(value) >= 100:
                    unknown.append(path + " check pagination")
                return value
            unknown.append(path + " missing")
        except OSError as error:
            unknown.append(f"{path} ({error})")
        except (ValueError, subprocess.TimeoutExpired):
            unknown.append(path + " invalid/timeout")

    def expect(label, actual, expected):
        if actual is None:
            unknown.append(label)
        elif actual != expected:
            diff.append(f"{label} {actual} → {expected}")

    def fields(data, expected):
        if data is not None:
            for key, value in expected.items():
                expect(key, data.get(key), value)

    def names(label, actual, wanted, optional=()):
        if actual is not None:
            for item in sorted(set(wanted).difference(actual, optional)):
                diff.append(f"{label} missing {item}")
            for item in sorted(set(actual) - wanted):
                diff.append(f"{label} extra {item}")

    private = repo in PRIVATE
    workflows = {"ci.yml": "CI"}
    if private:
        workflows["access-audit.yml"] = "Production Access audit"
    variables = {ACCOUNT}
    secrets = {"repo": set(), PROD: {DEPLOY}}
    if private:
        secrets[READ] = {AUDIT}
    if repo == "photo-backup":
        variables.update({MODE, PIN})
        secrets[PROD].add(TARGET)
        secrets[READ].add(TARGET)
    if repo in ("shared-shopping-list", "photo-backup"):
        secrets[PROD].add(EMAILS)

    settings = read("", "{" + ",".join(MERGE) + ",security_and_analysis}")
    fields(settings, MERGE)
    if settings:
        security = settings.get("security_and_analysis") or {}
        for feature in ("secret_scanning", "secret_scanning_push_protection"):
            expect(feature, (security.get(feature) or {}).get("status"), "enabled")
    branch = read("/branches/main", "{protected,sha:.commit.sha}") or {}
    expect("main protected", branch.get("protected"), True)
    sha = branch.get("sha")
    renovate = None
    if sha:
        config = read(f"/contents/renovate.json?ref={sha}")
        if config:
            try:
                renovate = json.loads(base64.b64decode(config["content"]))
                if not isinstance(renovate, dict):
                    raise ValueError
            except (KeyError, ValueError):
                renovate = None
                unknown.append("renovate.json invalid")
        elif config is not None:
            unknown.append("renovate.json empty")
        files = read(f"/contents/.github/workflows?ref={sha}", '[.[]|select(.name|test("[.]ya?ml$"))|.name]')
        names("workflow", files, workflows.keys())
        seen = set()
        complete = files is not None
        for file in files or []:
            blob = read(f"/contents/.github/workflows/{file}?ref={sha}")
            if not blob:
                complete = False
                continue
            source = base64.b64decode(blob["content"]).decode()
            # BaseLoader preserves Actions' "on" key and does not construct custom types.
            try:
                flow = yaml.load(source, Loader=yaml.BaseLoader)
                jobs = flow["jobs"]
                if not isinstance(jobs, dict):
                    raise TypeError
            except (yaml.YAMLError, KeyError, TypeError):
                unknown.append(file + " invalid jobs/YAML")
                complete = False
                continue
            if private:
                if re.search(r"statuses:\s*write|/statuses/|createCommitStatus|write-all", source):
                    diff.append(file + " PR status write")
                if file in workflows:
                    audit = jobs.get("audit", jobs.get("inspect", {}))
                    if any(step.get("continue-on-error", "false") != "false"
                           for step in [audit, *audit.get("steps", [])]):
                        diff.append(file + " audit continue-on-error")
                    if file == "access-audit.yml" or repo != "photo-backup":
                        guard = audit.get("if", "")
                        if (audit.get("environment") != READ or "github.ref_protected" not in guard
                                or "github.ref == 'refs/heads/main'" not in guard
                                or not any("infra/access" in step.get("run", "") for step in audit.get("steps", []))):
                            diff.append(file + " protected main own binding audit")
            if file in workflows:
                expect(file, flow.get("name", ""), workflows[file])
                diff.extend(workflow_diff(repo, file, flow.get("on"), jobs))
            for job, spec in [("workflow", {k: v for k, v in flow.items() if k != "jobs"}), *jobs.items()]:
                env = spec.get("environment", "repo")
                if isinstance(env, dict):
                    env = env["name"]
                where = f"{file}/{job}"
                if env != "repo" and env not in secrets:
                    diff.append(where + " unexpected environment " + env)
                if env == PROD:
                    guard = str(spec.get("if", ""))
                    if "github.ref == 'refs/heads/main'" not in guard or "github.event_name == 'push'" not in guard or "||" in guard:
                        diff.append(where + " check main push guard")
                if file == "access-audit.yml" and env != "repo":
                    expect(where, env, READ)
                if env in (PROD, READ):
                    for key in (ACCOUNT, DEPLOY if env == PROD else AUDIT):
                        if ("vars." if key == ACCOUNT else "secrets.") + key not in str(spec):
                            diff.append(where + " missing " + key)
                for kind, key in re.findall(r"\b(vars|secrets)\.([A-Z][A-Z0-9_]*)", json.dumps(spec)):
                    uses.append(f"{where}@{env} {kind}.{key}")
                    seen.add((file, env, kind, key))
                    allowed = variables if kind == "vars" else secrets.get(env, set())
                    if key not in allowed:
                        prefix = "移行差分 " if repo == "photo-backup" and key == "MEMBERS" else "unexpected "
                        diff.append(prefix + uses[-1])
            if re.search(r"\b(vars|secrets)\s*\[|toJSON\((vars|secrets)\)", source, re.I):
                unknown.append(file + " indirect references")
            for number, line in enumerate(source.splitlines(), 1):
                if re.search(r"Workers Builds\s*/|cloudflare-builds-|FLYERS_DIRECT_DEPLOY|CLOUDFLARE_(WORKER_TAG|WRITE_TOKEN)", line, re.I):
                    diff.append(f"legacy {file}:{number}")
        if complete:
            for scope, keys in secrets.items():
                for key in keys:
                    file = "access-audit.yml" if scope == READ else "ci.yml"
                    if (file, scope, "secrets", key) not in seen:
                        diff.append(f"missing use {file}@{scope} {key}")
            for key in variables:
                if not any(t[2:] == ("vars", key) for t in seen):
                    diff.append("missing use vars." + key)

    registered = read("/actions/workflows?per_page=100", '[.workflows[]|select(.path|startswith(".github/workflows/"))|[.path,.name,.state]]')
    if registered is not None:
        names("Actions", [path.split("/")[-1] for path, _, _ in registered], workflows.keys())
        for path, title, state in registered:
            expect(path, state, "active")
            file = path.split("/")[-1]
            if file in workflows:
                expect("Actions " + file, title, workflows[file])
    setup = read("/code-scanning/default-setup", "{state,schedule,languages}")
    fields(setup, {"state": "configured", "schedule": "weekly"})
    if setup is not None:
        expect("CodeQL languages", sorted(setup.get("languages") or []), ["actions", "javascript-typescript"])
    alerts = read("/vulnerability-alerts")
    # Without independent admin evidence a 404 may hide an inaccessible setting.
    fixes = read("/automated-security-fixes", ".enabled", disabled_on_404=alerts is True)
    if fixes is not None and "/vulnerability-alerts (404)" in unknown:
        unknown.remove("/vulnerability-alerts (404)")
        diff.append("Dependabot alerts disabled")
    if fixes is not None:
        expect("Dependabot updates", fixes, False)

    rulesets = read("/rulesets?includes_parents=true&per_page=100", "[.[]|{name,id}]")
    if rulesets is not None:
        names("ruleset", [r["name"] for r in rulesets], {"main"})
        expect("rulesets", len(rulesets), 1)
    for rule in rulesets or []:
        if rule["name"] != "main":
            continue
        data = read(f"/rulesets/{rule['id']}", '{target,enforcement,conditions,bypass:(if has("bypass_actors") then (.bypass_actors|length) else null end),rules}')
        if not data:
            continue
        fields(data, dict(target="branch", enforcement="active", bypass=0,
                          conditions={"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}))
        rules = {r["type"]: r.get("parameters", {}) for r in data["rules"]}
        names("rules", rules, {"deletion", "non_fast_forward", "pull_request", "required_status_checks", "code_scanning"})
        fields(rules.get("pull_request"), dict(allowed_merge_methods=["merge"], required_approving_review_count=0,
                                              require_extra_approval_for_unattributed_changes=True))
        fields(rules.get("code_scanning"), {"code_scanning_tools": [CODEQL]})
        checks = rules.get("required_status_checks", {})
        fields(checks, dict(strict_required_status_checks_policy=True, do_not_enforce_on_create=False))
        required = {("verify", 15368)}
        actual = {(c["context"], c.get("integration_id")) for c in checks.get("required_status_checks", [])}
        names("required", actual, required)

    envs = read("/environments?per_page=100", "[.environments[]|{name,deployment_branch_policy}]")
    if envs is not None:
        names("environment", [e["name"] for e in envs], set(secrets) - {"repo"})
    for env in envs or []:
        scope = env["name"]
        if scope not in secrets:
            continue
        if not (env["deployment_branch_policy"] or {}).get("custom_branch_policies"):
            diff.append(scope + " main-only policy missing")
        else:
            policies = read(f"/environments/{scope}/deployment-branch-policies?per_page=100", "[.branch_policies[]|[.type,.name]]")
            if policies is not None:
                expect(scope, policies, [["branch", "main"]])
    registrations = {}
    for scope in secrets:
        if scope != "repo" and envs is not None and scope not in [e["name"] for e in envs]:
            continue
        path = "/actions" if scope == "repo" else "/environments/" + scope
        for kind in ("variables", "secrets"):
            registrations[scope, kind] = read(f"{path}/{kind}")

    if (repo == "supermarket-flyers" and sha and complete
            and EMAILS in (registrations["repo", "secrets"] or [])
            and not any(t[2:] == ("secrets", EMAILS) for t in seen)):
        diff.append("不要候補 repo secret ACCESS_ALLOWED_EMAILS_JSON (workflow参照なし)")
        registrations["repo", "secrets"] = set(registrations["repo", "secrets"]) - {EMAILS}

    # Workflow references stay mandatory even before credentials are provisioned.
    optional = set()
    if repo == "photo-backup":
        registered = registrations.get(("repo", "variables"))
        prod = registrations.get((PROD, "secrets"))
        audit = registrations.get((READ, "secrets"))
        mode = None
        if registered is not None:
            mode = "OFF"
            if MODE in registered:
                # Only a pair of booleans may leave gh. Never pass through the value.
                flags = read("/actions/variables/" + MODE, '[.value == "publish", .value == "OFF"]')
                if flags == [True, False]:
                    mode = "publish"
                elif flags != [False, True]:
                    mode = None
                    if flags is not None:
                        diff.append("invalid " + MODE)
        optional.add(MODE)
        if mode != "publish":
            optional.update({PIN, EMAILS, DEPLOY})
            if PIN not in (registered or []) and not any(TARGET in (keys or []) for keys in (prod, audit)):
                optional.update({TARGET, ACCOUNT, AUDIT})
        if mode == "OFF" and prod is not None and audit is not None:
            if (TARGET in prod) != (TARGET in audit) or (TARGET not in prod and PIN in registered):
                stage = "incomplete"
            else:
                stage = "pinned" if PIN in registered else "awaiting pin" if TARGET in audit else "unconfigured"
            uses.append(f"{MODE} OFF ({stage})")
            if EMAILS in prod:
                uses.append("cloudflare-production 登録済み " + EMAILS)
        elif mode == "publish":
            uses.append(MODE + " publish requested")

    for (scope, kind), found in registrations.items():
        wanted = secrets[scope] if kind == "secrets" else variables if scope == "repo" else set()
        names(scope + " " + kind, found, wanted, optional)
    return sha, diff, unknown, uses, renovate


def inspect_repo(repo):
    try:
        return compare(repo)
    except Exception as error:
        # Exception text can include raw YAML or API data.
        return None, [], [type(error).__name__], [], None


def report(results):
    configs = [config for *_, config in results.values() if config is not None]
    common = max(configs, key=configs.count) if configs else None
    failed = False
    for repo, (sha, diff, unknown, uses, config) in results.items():
        if config is not None:
            if configs.count(common) <= len(results) // 2:
                unknown.append("renovate.json no majority")
            elif config != common:
                keys = [k for k in config.keys() | common.keys()
                        if k not in common or k not in config or config[k] != common[k]]
                diff.append("renovate.json " + ", ".join(sorted(keys)))
        print(f"{repo} {sha} 差分 {len(diff)} 未確認 {len(unknown)}")
        for label, items in [("差分", diff), ("未確認", unknown), ("参照", sorted(set(uses)))]:
            for item in items:
                print(" ", label, item)
        failed |= bool(diff or unknown)
    return failed


if __name__ == "__main__":
    repos = PUBLIC + PRIVATE
    with ThreadPoolExecutor(3) as pool:
        sys.exit(report(dict(zip(repos, pool.map(inspect_repo, repos)))))
