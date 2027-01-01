"""CI as code: pinning, per-package jobs, the ruleset and provenance (SDD 12.4)."""

import importlib.util
import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github/workflows").glob("*.yml"))
PACKAGES = sorted(p.name for p in (REPO / "packages").iterdir() if p.is_dir())
EXPECTED_WORKFLOWS = {
    "pr", "integration", "nightly", "bench", "bench-runner", "pin-bump", "release", "docs",
    "weekly", "enroll", "results", "daily", "daily-sweep", "windows",
}  # fmt: skip


def jobs() -> list[tuple[str, str, dict]]:  # type: ignore[type-arg]
    out = []
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        out += [(path.stem, name, job) for name, job in data["jobs"].items()]
    return out


def test_the_workflows_of_the_design_exist() -> None:
    assert {p.stem for p in WORKFLOWS} == EXPECTED_WORKFLOWS


@pytest.mark.req("ADC-CI-003")
def test_every_third_party_action_is_pinned_by_commit_sha() -> None:
    uses = [
        (path.name, line.split("uses:", 1)[1].split("#")[0].strip())
        for path in WORKFLOWS
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith(("uses:", "- uses:"))
    ]
    assert uses
    unpinned = [u for u in uses if not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", u[1])]
    assert unpinned == []


#: Jobs on the self-hosted benchmark runner run on the host, because that runner may
#: be Linux, macOS or Windows, where a container is not available. They check
#: nothing about a change; they make result cards (docs/guides/bench-runner.md).
#: Jobs that cannot run in the Linux image: the self-hosted benchmark runner, and the
#: Windows check of gate scan (SDD-ADC-001, workflows), where no container runs.
ON_THE_HOST = {("bench-runner", "bench"), ("windows", "gate-scan")}


@pytest.mark.req("ADC-CI-003")
def test_every_job_runs_in_the_digest_pinned_reference_image() -> None:
    images = {
        (wf, name, str(job.get("container", "")))
        for wf, name, job in jobs()
        if (wf, name) not in ON_THE_HOST
    }
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for _, _, image in images), images
    assert len({image for _, _, image in images}) == 1, "one reference image for every job"


@pytest.mark.req("ADC-CI-003")
def test_every_install_uses_the_frozen_lock() -> None:
    text = "\n".join(p.read_text(encoding="utf-8") for p in WORKFLOWS)
    installs = re.findall(r"uv sync[^\n]*", text)
    assert installs and all("--frozen" in command for command in installs)


@pytest.mark.req("ADC-CI-003")
def test_workflow_tokens_are_read_only_unless_a_job_says_otherwise() -> None:
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert data.get("permissions") == {"contents": "read"}, path.name


def test_pull_requests_from_forks_get_no_secrets() -> None:
    text = (REPO / ".github/workflows/pr.yml").read_text(encoding="utf-8")
    assert "pull_request_target" not in text
    assert not re.search(r"\$\{\{\s*secrets\.", text)


def test_no_job_retries_a_failing_test() -> None:
    text = "\n".join(p.read_text(encoding="utf-8") for p in WORKFLOWS)
    assert "--reruns" not in text and "retry" not in text.lower()


@pytest.mark.req("ADC-CI-002")
def test_each_distribution_is_tested_alone_with_only_its_declared_dependencies() -> None:
    job = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text("utf-8"))["jobs"]["unit"]
    assert sorted(job["strategy"]["matrix"]["package"]) == [
        p for p in PACKAGES if p not in {"agentic-datacenter-remora", "agentic-datacenter-iec61850"}
    ]
    run = "\n".join(step.get("run", "") for step in job["steps"])
    assert "uv sync --frozen --package ${{ matrix.package }}" in run
    assert "--group test" in run


@pytest.mark.req("ADC-PIN-001")
def test_integration_runs_without_remora_and_without_the_iec61850_package() -> None:
    data = yaml.safe_load((REPO / ".github/workflows/integration.yml").read_text("utf-8"))
    assert {"without-remora", "without-iec61850", "cross-architecture"} <= set(data["jobs"])


@pytest.mark.req("ADC-CI-004")
def test_cross_architecture_job_compares_two_architectures() -> None:
    data = yaml.safe_load((REPO / ".github/workflows/integration.yml").read_text("utf-8"))
    runners = data["jobs"]["cross-architecture-run"]["strategy"]["matrix"]["runner"]
    assert len(runners) == 2 and any("arm" in r for r in runners)
    compare = "\n".join(s.get("run", "") for s in data["jobs"]["cross-architecture"]["steps"])
    assert "quantized" in compare


def pin_bump() -> dict:  # type: ignore[type-arg]
    data = yaml.safe_load((REPO / ".github/workflows/pin-bump.yml").read_text("utf-8"))
    assert data[True] == {"pull_request": {"paths": ["REMORA_PIN"]}}
    return data["jobs"]  # type: ignore[no-any-return]


@pytest.mark.req("ADC-PIN-004")
@pytest.mark.parametrize(
    ("changed", "allowed"),
    [
        (["REMORA_PIN", "uv.lock"], True),
        (["REMORA_PIN", "uv.lock", "packages/agentic-datacenter-remora/pyproject.toml"], True),
        (["REMORA_PIN", "uv.lock", "contracts/chw.yaml"], False),
        (["REMORA_PIN", "docs/uv.lock"], False),
        (["REMORA_PIN", "uv.lock", "packages/agentic-datacenter-governance/pyproject.toml"], False),
        (["REMORA_PIN", "uv.lock", ".github/workflows/pin-bump.yml"], False),
    ],
)
def test_a_pin_bump_that_changes_anything_but_the_pin_and_the_lock_fails(
    changed: list[str], allowed: bool
) -> None:
    """Runs the check of the workflow, as written, on a list of changed files."""
    import shutil
    import subprocess

    shell = shutil.which("sh")
    if shell is None:
        pytest.skip("needs a POSIX shell to run the workflow's own command")
    (step,) = [
        s for s in pin_bump()["only-pin-and-lock"]["steps"] if "may change" in s.get("name", "")
    ]
    lines = step["run"].strip().splitlines()
    assert 'git diff --name-only "origin/${{ github.base_ref }}...HEAD"' in lines[0]
    assert lines[-1].startswith('test -z "$(echo "$changed" | grep -v -x ')
    done = subprocess.run(
        [shell, "-c", lines[-1]], env={"changed": "\n".join(changed), "PATH": "/usr/bin:/bin"}
    )
    assert (done.returncode == 0) is allowed


@pytest.mark.req("ADC-PIN-004")
def test_a_pin_bump_carries_the_metric_difference_against_the_previous_pin() -> None:
    job = pin_bump()["metric-difference"]
    runs = [step["run"] for step in job["steps"] if "run" in step]
    old_tree = "build/pin-old-tree"
    # The same benchmark at both pins: the commands differ only in where they run and write.
    matrix = [r for r in runs if "agentic-datacenter bench run" in r]
    assert len(matrix) == 2 and all("--gate remora_governed" in r for r in matrix)
    new, old = (re.search(r"bench run (.*) --out (\S+?)\)?$", r) for r in matrix)
    assert new and old and new.group(1) == old.group(1)
    assert new.group(2) == "build/pin-new" and old.group(2) == "../pin-old"
    assert old_tree not in matrix[0] and matrix[1].startswith(f"(cd {old_tree} && ")
    # The old tree is the base of the pull request, with its own lock and environment,
    # and each tree is checked to hold the REMORA its own pin names.
    (base,) = [r for r in runs if "git worktree add" in r]
    assert f'git worktree add --detach {old_tree} "origin/${{{{ github.base_ref }}}}"' in base
    assert "UV_PROJECT_ENVIRONMENT=.venv uv sync --frozen --all-groups" in base
    assert sum("tools/check_pin.py" in r for r in runs) == 2 and "tools/check_pin.py" in base
    # The difference is made from the two cards and the two pins, fails the job when it
    # blocks the bump, and is on the pull request as the run's summary and an artifact.
    (diff,) = [r for r in runs if "tools/pin_diff.py" in r]
    for argument in (
        "--old-card build/pin-old/result_card.json", f"--old-pin {old_tree}/REMORA_PIN",
        "--new-card build/pin-new/result_card.json", "--new-pin REMORA_PIN",
        "--out build/pin-diff/pin-diff.md",
    ):  # fmt: skip
        assert argument in diff
    assert "|| status=$?" in diff and diff.strip().endswith('exit "$status"')
    assert 'cat build/pin-diff/pin-diff.md >> "${GITHUB_STEP_SUMMARY' in diff
    (upload,) = [s for s in job["steps"] if "upload-artifact" in s.get("uses", "")]
    assert upload["with"]["path"] == "build/pin-diff" and upload["if"] == "always()"
    assert upload["with"]["if-no-files-found"] == "error"


def test_no_job_that_calls_a_paid_model_api_starts_by_itself() -> None:
    data = yaml.safe_load((REPO / ".github/workflows/bench.yml").read_text("utf-8"))
    triggers = data[True] if True in data else data["on"]
    assert set(triggers) <= {"workflow_dispatch", "release"}


@pytest.mark.req("ADC-CI-005")
def test_ruleset_requires_a_pull_request_and_its_checks() -> None:
    ruleset = json.loads((REPO / ".github/rulesets/main.json").read_text(encoding="utf-8"))
    rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
    assert ruleset["enforcement"] == "active"
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert ruleset["bypass_actors"] == []
    assert "pull_request" in rules
    checks = {c["context"] for c in rules["required_status_checks"]["required_status_checks"]}
    jobs = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text("utf-8"))["jobs"]
    # A hosted run reports a matrix job once per leg, as ``job (value)``, and never
    # under its bare name, so a required check names the legs.
    reported = set()
    for name, job in jobs.items():
        matrix = job.get("strategy", {}).get("matrix", {})
        (values,) = matrix.values() if matrix else ([None],)
        reported |= {name if v is None else f"{name} ({v})" for v in values}
    assert checks and checks <= reported
    assert "unit" not in checks and {c for c in checks if c.startswith("unit (")} == {
        r for r in reported if r.startswith("unit (")
    }
    assert {"static", "traceability", "conformance"} <= checks
    assert "deletion" in rules and "non_fast_forward" in rules
    # A change is checked on top of the main branch as it is: no merge queue, which would
    # let no pull request of the maintainer's merge without a second reviewer (ADR 0057).
    assert "merge_queue" not in rules
    assert rules["required_status_checks"]["strict_required_status_checks_policy"] is True


@pytest.mark.req("ADC-CI-005")
def test_review_is_required_from_everyone_but_the_maintainer() -> None:
    """While there is one maintainer, only the admin role may merge without a review.

    The bypass is limited to pull requests, and the required checks are in the
    other ruleset, which nobody bypasses.
    """
    path = REPO / ".github/rulesets/main-review.json"
    ruleset = json.loads(path.read_text(encoding="utf-8"))
    assert ruleset["enforcement"] == "active"
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert ruleset["bypass_actors"] == [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
    ]
    (rule,) = ruleset["rules"]
    review = rule["parameters"]
    assert rule["type"] == "pull_request"
    assert review["required_approving_review_count"] >= 1
    assert review["require_code_owner_review"] is True


@pytest.mark.req("ADC-CI-005")
def test_release_tags_must_be_signed() -> None:
    ruleset = json.loads((REPO / ".github/rulesets/tags.json").read_text(encoding="utf-8"))
    assert ruleset["target"] == "tag"
    assert "required_signatures" in {rule["type"] for rule in ruleset["rules"]}


@pytest.mark.req("ADC-CI-005")
def test_benchmark_tags_cannot_be_moved_or_deleted() -> None:
    path = REPO / ".github/rulesets/benchmark-tags.json"
    ruleset = json.loads(path.read_text(encoding="utf-8"))
    assert ruleset["target"] == "tag" and ruleset["enforcement"] == "active"
    assert ruleset["conditions"]["ref_name"]["include"] == ["refs/tags/benchmark-*"]
    assert ruleset["bypass_actors"] == []
    assert {"deletion", "update", "non_fast_forward"} <= {r["type"] for r in ruleset["rules"]}


def test_every_ruleset_file_is_checked() -> None:
    checked = {"main.json", "main-review.json", "tags.json", "benchmark-tags.json"}
    assert {p.name for p in (REPO / ".github/rulesets").glob("*.json")} == checked


@pytest.mark.req("ADC-CI-005")
def test_code_owners_cover_interlocks_network_governance_and_the_design_document() -> None:
    owners = (REPO / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for path in (
        "interlocks.py",
        "packages/agentic-datacenter-net/",
        "packages/agentic-datacenter-governance/",
        "docs/design/SDD-ADC-001.md",
    ):
        assert path in owners


@pytest.mark.req("ADC-DOC-003")
def test_docstrings_are_required_on_every_public_object() -> None:
    lint = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))["tool"]["ruff"]["lint"]
    assert "D" in lint["select"]
    for pattern, ignored in lint["per-file-ignores"].items():
        if "D" in ignored:
            assert "tests" in pattern or pattern == "conftest.py", pattern


# --- provenance --------------------------------------------------------------


def _terms_tool() -> Any:
    spec = importlib.util.spec_from_file_location(
        "forbidden_terms", REPO / "tools/forbidden_terms.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_term_scan_finds_a_keyed_term_of_one_to_three_words() -> None:
    tool = _terms_tool()
    forbidden = tool.digest(b"k", "acme tower project")
    assert forbidden in tool.hashed_words(b"k", "Built for the ACME Tower Project, phase 2.")
    assert forbidden not in tool.hashed_words(b"k", "Built for the Acme project tower.")
    assert forbidden not in tool.hashed_words(b"other", "Built for the ACME Tower Project.")


@pytest.mark.req("ADC-PRV-002")
def test_no_tracked_file_contains_a_forbidden_term() -> None:
    """The terms are committed as keyed hashes only, so the names are not in the repository.

    The key is not in the repository either, and no pull request gets it, so
    this scan runs where the owner has the key. The nightly workflow scans every
    commit with it (``tools/forbidden_terms.py scan-history``).
    """
    tool = _terms_tool()
    forbidden = tool.known()
    key = tool.read_key()
    if key is None:
        if os.environ.get("ADC_TERMS_REQUIRED") == "1":
            pytest.fail("ADC_TERMS_REQUIRED=1 and no ADC_TERMS_KEY: the scan cannot run")
        pytest.skip("no ADC_TERMS_KEY here, so the keyed scan for ADC-PRV-002 cannot run")
    tool.check_key(key)
    assert tool.scan_files(forbidden, key) == []


@pytest.mark.req("ADC-PRV-001")
@pytest.mark.req("ADC-PRV-005")
def test_notices_list_the_reference_and_the_standards_and_state_no_reproduction() -> None:
    notices = (REPO / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "The reference specification" in notices and "unpublished" in notices.lower()
    assert "No text from any standard is reproduced" in notices
    assert "No text from it is reproduced" in notices
    for standard in ("62443-3-2", "62443-3-3", "EN 15232", "ASHRAE TC 9.9", "ISO 8528-5", "61850"):
        assert standard in notices


def test_every_distribution_carries_the_text_of_its_licence() -> None:
    """A wheel is built from the package directory, so the text has to be in it."""
    root = (REPO / "LICENSE").read_text(encoding="utf-8")
    for name in PACKAGES:
        project = tomllib.loads((REPO / "packages" / name / "pyproject.toml").read_text("utf-8"))
        text = (REPO / "packages" / name / "LICENSE").read_text(encoding="utf-8")
        if name == "agentic-datacenter-iec61850":
            assert project["project"]["license"] == "GPL-3.0-or-later"
            assert "GNU GENERAL PUBLIC LICENSE" in text and "Version 3, 29 June 2007" in text
        else:
            assert project["project"]["license"] == "BUSL-1.1", name
            assert text == root, name


def test_the_benchmark_runner_is_started_by_hand_only() -> None:
    """A self-hosted runner must never run what a pull request brings."""
    data = yaml.safe_load((REPO / ".github/workflows/bench-runner.yml").read_text(encoding="utf-8"))
    assert list(data[True]) == ["workflow_dispatch"]
    assert data["jobs"]["bench"]["runs-on"] == ["self-hosted", "bench"]
    for path in WORKFLOWS:
        if path.name != "bench-runner.yml":
            assert "self-hosted" not in path.read_text(encoding="utf-8"), path.name


def test_no_workflow_pastes_an_input_or_event_text_into_a_shell_script() -> None:
    """GitHub pastes ${{ }} into a script before the shell reads it, so text there runs as code.

    Inputs and event fields are passed as environment variables instead, and
    the benchmark runner checks each before use.
    """
    risky = re.compile(r"\$\{\{\s*(inputs\.|github\.event\.|github\.head_ref)")
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job in data.get("jobs", {}).values():
            for step in job.get("steps", []):
                assert not risky.search(str(step.get("run", ""))), (path.name, step.get("name"))
    runner = (REPO / ".github/workflows/bench-runner.yml").read_text(encoding="utf-8")
    assert "Check the inputs" in runner


@pytest.mark.req("ADC-CI-001")
def test_the_parts_of_the_suite_are_the_whole_suite_and_a_failed_part_fails_the_check() -> None:
    """The whole suite runs in parts on machines of their own; nothing may fall between them.

    Each part is a --shard of the same paths (conftest.py), and the shards together run
    every file once: tests/conformance in its own job, everything else in the suite. A
    pull request that changes only light paths (tools/ci_select.py) runs the files it
    chose in as many parts as they need, and the main branch's reports stand in for the
    rest of the suite.
    """
    flow = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text("utf-8"))
    suite, trace, plan = flow["jobs"]["suite"], flow["jobs"]["traceability"], flow["jobs"]["plan"]
    assert suite["strategy"]["matrix"]["part"] == "${{ fromJSON(needs.plan.outputs.parts) }}"
    assert suite["needs"] == "plan" and suite["if"] == "needs.plan.outputs.parts != '[]'"
    step = next(s for s in suite["steps"] if "pytest" in str(s.get("run", "")))
    script = " ".join(str(s.get("run", "")) for s in suite["steps"])
    assert "uv sync --frozen --all-groups" in script
    assert 'if [ "$MODE" = full ]; then set -- packages tests --ignore=tests/conformance;' in script
    assert ("--shard ${{ matrix.part }}/$PARTS --req-report "
            '"build/requirements-suite-${{ matrix.part }}.json" --junitxml '
            '"build/junit-suite-${{ matrix.part }}.xml" "$@"') in script  # fmt: skip
    assert step["env"]["PARTS"] == "${{ strategy.job-total }}"
    selected = next(s for s in plan["steps"] if s.get("id") == "select")
    assert "tools/ci_select.py" in selected["run"]
    assert next(s for s in plan["steps"] if "uses" in s and "checkout" in s["uses"])[
        "with"]["fetch-depth"] == 0  # fmt: skip
    # tests/conformance is run once, in parts that together run every file once
    # (conftest.py, --shard), with the same install as the suite, and each part records
    # which requirement its tests verify, in light mode too. The required check
    # "conformance" passes only when every part passed.
    part = flow["jobs"]["conformance-part"]
    # It waits only for the plan, which makes the one file of times every part uses; it
    # has no condition, so it runs in every mode (review in dot#35).
    assert part["needs"] == "plan" and "if" not in part
    shards = part["strategy"]["matrix"]["shard"]
    ran = " ".join(str(s.get("run", "")) for s in part["steps"])
    assert "uv sync --frozen --all-groups" in ran
    assert (
        f"--shard ${{{{ matrix.shard }}}}/{len(shards)} --req-report "
        "build/requirements-conformance-${{ matrix.shard }}.json --junitxml "
        "build/junit-conformance-${{ matrix.shard }}.xml tests/conformance"
    ) in ran
    assert shards == list(range(1, len(shards) + 1))
    gate = flow["jobs"]["conformance"]
    assert gate["needs"] == ["conformance-part"] and gate["if"] == "always()"
    assert any('test "${PARTS:-missing}" = "success"' in str(s.get("run", ""))
               for s in gate["steps"])  # fmt: skip
    # A skipped job counts as a passed check, so the last job always runs and asks. A plan
    # that failed leaves no mode and fails it; a skipped suite passes only in light mode
    # with no part to run.
    assert trace["needs"] == ["plan", "suite", "conformance"] and trace["if"] == "always()"
    runs = [str(s.get("run", "")) for s in trace["steps"]]
    assert any('test "$MODE" = full || test "$MODE" = light' in r for r in runs)
    skip = ('test "${SUITE:-success}" = "success" || { test "$MODE" = light '
            '&& test "$PARTS" = "[]" && test "$SUITE" = "skipped"; }')  # fmt: skip
    assert any(skip in r for r in runs)
    assert any('test "${CONFORMANCE:-success}" = "success"' in r for r in runs)
    checked = next(r for r in runs if "tools/traceability.py" in r)
    assert all(f"build/requirements-conformance-{n}.json" in checked for n in shards)
    assert (
        'for n in 1 2 3 4 5 6; do set -- "$@" --report "build/requirements-suite-$n.json"'
        in checked
    )
    assert '--report "build/baseline/requirements-suite-$n.json"' in checked
    baseline = next(s for s in trace["steps"] if s.get("with", {}).get("path") == "build/baseline")
    assert baseline["if"] == "needs.plan.outputs.mode == 'light'"
    assert baseline["with"]["run-id"] == "${{ needs.plan.outputs.baseline }}"
    # The packages alone, and their properties, run only in full mode, but the jobs always
    # run, so that each required check reports under its own name.
    for name in ("unit", "property"):
        job = flow["jobs"][name]
        assert job["needs"] == "plan" and "if" not in job, name
        assert all(s.get("if") == "needs.plan.outputs.mode == 'full'" for s in job["steps"]), name


def _ci_select() -> Any:
    spec = importlib.util.spec_from_file_location("ci_select", REPO / "tools/ci_select.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("changed", "mode"),
    [
        ([], "full"),
        (["packages/agentic-datacenter-core/src/agentic_datacenter/core/clock.py"], "full"),
        (["uv.lock"], "full"),
        (["pyproject.toml"], "full"),
        (["contracts/pod.set_supply_air_setpoint.v1.yaml"], "full"),
        (["tests/scenario/conftest.py"], "full"),
        (["conftest.py"], "full"),
        (["tools/ci_select.py"], "full"),
        (["tools/traceability.py"], "full"),
        (["docs/bench/VERSION.json"], "full"),  # read by the packages
        ([".github/workflows/pr.yml"], "full"),
        (["docs/bench/WEEKLY.md", "CHANGELOG.md"], "light"),
        (["tools/weekly_seals.py", "tests/conformance/test_seal_notices.py"], "light"),
        (["examples/ci/agentic-datacenter.yml", ".github/workflows/docs.yml"], "light"),
    ],
)
def test_a_pull_request_runs_the_whole_suite_unless_it_changes_only_light_paths(
    changed: list[str], mode: str
) -> None:
    assert _ci_select().plan(changed, REPO)["mode"] == mode


def test_a_light_pull_request_runs_the_test_files_that_name_what_it_changed() -> None:
    tool = _ci_select()
    # A changed test file runs; one that names a changed tool runs; others do not.
    chosen = tool.plan(["tests/daily/test_lifecycle.py"], REPO)
    assert chosen["mode"] == "light" and chosen["files"] == ["tests/daily/test_lifecycle.py"]
    assert chosen["parts"] == [1]
    chosen = tool.plan(["tools/seal_days.py"], REPO)
    assert chosen["mode"] == "light" and chosen["files"] == ["tests/daily/test_lifecycle.py"]
    # A tool a test helper imports runs everything: who uses the helper is not known.
    assert tool.plan(["tools/daily.py"], REPO)["mode"] == "full"
    assert not any(f.startswith("tests/conformance/") for f in chosen["files"])
    # Only documentation: no part of the suite runs; tests/conformance still runs whole.
    assert tool.plan(["docs/bench/WEEKLY.md"], REPO) | {"files": []} == {
        "mode": "light", "files": [], "parts": []}  # fmt: skip


def test_the_baseline_is_the_run_of_main_at_the_base_commit_with_every_suite_report() -> None:
    """Reports stand in only from a passed run of the very commit the pull request is on."""
    tool = _ci_select()
    base = "a" * 40
    runs = {9: ("b" * 40, [f"requirements-suite-{n}" for n in range(1, 7)]),
            8: (base, ["requirements-suite-1"]),
            7: (base, [f"requirements-suite-{n}" for n in range(1, 7)])}  # fmt: skip

    def get(url: str, token: str) -> object:
        assert token == "t"
        if "/workflows/pr.yml/runs" in url:
            assert f"head_sha={base}" in url and "status=success" in url
            return {"workflow_runs": [{"id": i, "head_sha": sha} for i, (sha, _) in runs.items()]}
        run = int(url.split("/runs/")[1].split("/")[0])
        return {"artifacts": [{"name": n, "expired": False} for n in runs[run][1]]}

    # Not run 9, of another commit, nor 8, without every report: run 7.
    assert tool.baseline("o/r", "t", base, get) == "7"
    del runs[7]
    assert tool.baseline("o/r", "t", base, get) == ""


def _conftest() -> Any:
    spec = importlib.util.spec_from_file_location("root_conftest", REPO / "conftest.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.req("ADC-CI-005")
@pytest.mark.parametrize("parts", [1, 2, 3, 5])
def test_the_parts_of_a_sharded_run_run_every_file_once(parts: int) -> None:
    """Every file is in exactly one part, whatever the times say, and the parts are even."""
    root = _conftest()
    seconds = json.loads((REPO / "tests/durations.json").read_text(encoding="utf-8"))
    files = [str(p.relative_to(REPO)) for p in sorted(REPO.glob("tests/conformance/test_*.py"))]
    files.append("tests/conformance/test_not_yet_timed.py")  # a new file gets the median
    shard = root.shards(files, parts, seconds)
    assert sorted(shard) == sorted(set(files)) and set(shard.values()) == set(range(1, parts + 1))
    assert shard == root.shards(list(reversed(files)), parts, seconds), "order does not matter"
    load = [sum(seconds.get(f, 0) for f, p in shard.items() if p == n) for n in range(1, parts + 1)]
    assert max(load) - min(load) <= max(seconds.values()), "no part more than a file behind"


@pytest.mark.req("ADC-CI-005")
def test_a_shard_is_given_as_i_of_n_and_the_times_are_whole_seconds() -> None:
    root = _conftest()
    assert root.parse_shard("2/3") == (2, 3)
    for wrong in ("0/3", "4/3", "3", "a/b", "1/0", " 1/3"):
        with pytest.raises(pytest.UsageError):
            root.parse_shard(wrong)
    seconds = json.loads((REPO / "tests/durations.json").read_text(encoding="utf-8"))
    assert all(type(s) is int and s > 0 for s in seconds.values())


@pytest.mark.req("ADC-CI-005")
def test_a_part_starts_its_longest_files_first() -> None:
    """With xdist a long file started last keeps its part running alone; start it first.

    Files keep their tests in order, files of the same time keep their order, and a file
    without a time is given the median, as in ``shards``.
    """
    root = _conftest()
    files = ["tests/a.py", "tests/a.py", "tests/b.py", "tests/c.py", "tests/c.py", "tests/d.py"]
    seconds = {"tests/a.py": 5, "tests/b.py": 50, "tests/c.py": 20}
    order = root.longest_first(files, seconds)
    assert [files[i] for i in order] == [
        "tests/b.py", "tests/c.py", "tests/c.py", "tests/d.py", "tests/a.py", "tests/a.py",
    ]  # fmt: skip
    assert order.index(3) < order.index(4) and order.index(0) < order.index(1)


def test_each_part_takes_the_times_of_the_run_at_its_base(tmp_path: Path) -> None:
    """Every part of a run reads the same run's junit reports; a file they do not name keeps
    its committed time; and with no such run the committed times stand."""
    import io
    import zipfile

    base = "c" * 40
    out = tmp_path / "durations.json"
    out.write_text(json.dumps({"tests/scenario/test_kept.py": 7,
                               "tests/scenario/test_demo.py": 285}))  # fmt: skip
    report = (
        '<testsuites><testsuite><testcase classname="tests.scenario.test_demo" name="a" '
        'time="400.2"/><testcase classname="tests.scenario.test_demo" name="b" time="234.0"/>'
        "</testsuite></testsuites>"
    )
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("junit-suite-1.xml", report)
    asked: list[str] = []

    def get(url: str, token: str) -> object:
        asked.append(url)
        if "/workflows/pr.yml/runs" in url:
            return {"workflow_runs": [
                {"id": 9, "head_sha": base, "conclusion": "cancelled"},
                {"id": 11, "head_sha": base, "conclusion": "failure"}]}  # fmt: skip
        junit = {"id": 3, "name": "junit-suite-1", "archive_download_url": "zip-3"}
        other = {"id": 4, "name": "requirements-suite-1", "archive_download_url": "zip-4"}
        return {"artifacts": [junit, other]}

    def download(url: str, token: str) -> bytes:
        assert url == "zip-3", "only the junit reports"
        return archive.getvalue()

    ci_select = _ci_select()
    run = ci_select.times("o/r", "t", base, out, get=get, download=download)
    assert run == "11", "a cancelled run has no times; a failed one still has"
    said = json.loads(out.read_text())
    assert said == {"tests/scenario/test_demo.py": 635, "tests/scenario/test_kept.py": 7}
    assert f"head_sha={base}" in asked[0]
    assert not list(tmp_path.glob(".junit-*")), "the report it read is not left behind"

    none = tmp_path / "none.json"
    none.write_text('{"x": 1}')
    assert ci_select.times("o/r", "t", base, none, get=lambda u, t: {"workflow_runs": []}) == ""
    assert none.read_text() == '{"x": 1}'


def test_one_file_of_times_is_made_before_the_parts_and_each_part_uses_it_or_stops() -> None:
    """Made once in the plan, its hash an output; each part checks the hash before pytest,
    so no two parts share the files out by different times (review in dot#35)."""
    flow = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text(encoding="utf-8"))
    plan = flow["jobs"]["plan"]
    made = next(s for s in plan["steps"] if s.get("id") == "times")
    assert "ci_select.py --times build-times.json" in made["run"] and "sha256=" in made["run"]
    assert plan["outputs"]["times"] == "${{ steps.times.outputs.sha256 }}"
    uploaded = [s for s in plan["steps"] if "upload-artifact" in str(s.get("uses", ""))]
    assert any(s["with"]["name"] == "test-times" for s in uploaded)
    for name in ("conformance-part", "suite"):
        job = flow["jobs"][name]
        assert "plan" in (job["needs"] if isinstance(job["needs"], list) else [job["needs"]])
        steps = job["steps"]
        got = next(i for i, s in enumerate(steps) if "download-artifact" in str(s.get("uses", "")))
        check = next(i for i, s in enumerate(steps) if "sha256sum -c" in str(s.get("run", "")))
        tested = next(i for i, s in enumerate(steps) if "--shard" in str(s.get("run", "")))
        assert got < check < tested, name
        assert steps[check]["env"]["WANT"] == "${{ needs.plan.outputs.times }}", name
        assert "permissions" not in job, name


def test_the_times_come_from_a_push_to_main_only() -> None:
    asked: list[str] = []
    _ci_select().times("o/r", "t", "d" * 40, REPO / "nonexistent.json",
                       get=lambda u, t: asked.append(u) or {"workflow_runs": []})  # fmt: skip
    assert "event=push" in asked[0] and "branch=main" in asked[0]


def _group(expression: str, **github: str) -> str:
    """The concurrency group GitHub works out for one event: the expression's operators,
    format() and the github context, in Python. Only what this expression uses."""
    body = expression.strip().removeprefix("${{").removesuffix("}}").strip()
    body = re.sub(r"github\.(\w+)", r"github['\1']", body)
    body = body.replace("&&", " and ").replace("||", " or ")

    def fmt(pattern: str, *args: str) -> str:
        return pattern.format(*args)

    return str(eval(body, {"__builtins__": {}}, {"github": github, "format": fmt}))  # noqa: S307


def test_every_commit_of_main_runs_and_a_pull_request_keeps_only_its_newest_run() -> None:
    """One group per ref kept only the newest pending run on main (dot#16, R3)."""
    flow = yaml.safe_load((REPO / ".github/workflows/pr.yml").read_text(encoding="utf-8"))
    expression = flow["concurrency"]["group"]

    def group(event: str, ref: str = "refs/heads/main", sha: str = "a" * 40, run: str = "1") -> str:
        return _group(expression, event_name=event, ref=ref, sha=sha, run_id=run)

    # Each commit of main has its own group: a later merge never replaces an earlier one.
    assert group("push", sha="a" * 40) != group("push", sha="b" * 40)
    # Two pushes to one pull request share a group, so the newer replaces the older.
    pr = "refs/pull/7/merge"
    assert group("pull_request", ref=pr, sha="a" * 40) == group(
        "pull_request", ref=pr, sha="b" * 40
    )
    assert group("pull_request", ref=pr) != group("pull_request", ref="refs/pull/8/merge")
    # A run by hand on the same commit as a push stands apart from it, and from another.
    assert group("workflow_dispatch", run="5") != group("push")
    assert group("workflow_dispatch", run="5") != group("workflow_dispatch", run="6")
    assert flow["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
    # A group is shared by every workflow of the repository: each of this one's starts "pr-".
    for event in ("push", "workflow_dispatch", "merge_group"):
        assert group(event).startswith("pr-"), event
    assert group("pull_request", ref="refs/pull/7/merge").startswith("pr-")


@pytest.mark.parametrize("base", ["--help", "main", "a" * 39, "a" * 40 + ";echo marker"])
def test_ci_select_never_passes_an_unvalidated_base_to_git(
    monkeypatch: pytest.MonkeyPatch,
    base: str,
) -> None:
    tool = _ci_select()

    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid base reached git")

    monkeypatch.setattr(tool.subprocess, "run", unexpected)
    assert tool.main(["--event", "pull_request", f"--base={base}"]) == 0
