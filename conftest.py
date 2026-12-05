"""Repository-wide pytest plugin: record which requirement each test verifies.

With ``--req-report=FILE`` the outcome of every test carrying
``@pytest.mark.req("ADC-XXX-NNN")`` is written as JSON, for
``tools/traceability.py`` (ADC-CI-001).

With ``--shard=I/N`` only the I-th of N parts of the collected test files runs. The
files are shared out by the times in ``tests/durations.json``, longest first, each to
the part with least time so far: the same files give the same parts on every machine
and in every worker, every file is in exactly one part, and the N parts together run
every test once. The times only balance the parts; they never leave a test out.
"""

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

_REPORT: dict[str, dict[str, list[str]]] = {}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--req-report", default=None, help="Write the requirement report here.")
    parser.addoption(
        "--shard", default=None, help="I/N: run only the I-th of N parts of the files."
    )


DURATIONS = Path(__file__).resolve().parent / "tests/durations.json"


def parse_shard(spec: str) -> tuple[int, int]:
    """``I/N`` as (I, N), with 1 <= I <= N; anything else is an error."""
    match = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", spec)
    if not match or int(match[1]) > int(match[2]):
        raise pytest.UsageError(f"--shard is I/N with 1 <= I <= N, not {spec!r}")
    return int(match[1]), int(match[2])


def shards(files: Sequence[str], parts: int, seconds: Mapping[str, float]) -> dict[str, int]:
    """Each file's part, 1 to *parts*: longest first, each to the part with least time so far.

    A file without a time is given the median of the known ones. Ties go by name and by
    the lower part, so the result depends on nothing but the files and the times.
    """
    median = _median(seconds)
    load = [0.0] * parts
    out: dict[str, int] = {}
    for path in sorted(set(files), key=lambda f: (-seconds.get(f, median), f)):
        part = min(range(parts), key=lambda k: (load[k], k))
        out[path] = part + 1
        load[part] += seconds.get(path, median)
    return out


def _median(seconds: Mapping[str, float]) -> float:
    known = sorted(seconds.values())
    return known[len(known) // 2] if known else 1.0


def longest_first(files: Sequence[str], seconds: Mapping[str, float]) -> list[int]:
    """The positions of *files* (one per test), longest file first, else in their order.

    With pytest-xdist a long file handed out last keeps its part running long after the
    other workers are idle. A file without a time is given the median, as in ``shards``.
    """
    median = _median(seconds)
    return sorted(range(len(files)), key=lambda i: -seconds.get(files[i], median))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep only this part's files, longest first. Not a deselection: another part runs the rest."""
    spec = config.getoption("--shard")
    if not spec:
        return
    index, parts = parse_shard(str(spec))
    seconds = json.loads(DURATIONS.read_text(encoding="utf-8")) if DURATIONS.is_file() else {}
    part = shards([item.nodeid.split("::", 1)[0] for item in items], parts, seconds)
    mine = [item for item in items if part[item.nodeid.split("::", 1)[0]] == index]
    order = longest_first([item.nodeid.split("::", 1)[0] for item in mine], seconds)
    items[:] = [mine[i] for i in order]


def _ids(item: pytest.Item) -> list[str]:
    return [str(mark.args[0]) for mark in item.iter_markers(name="req") if mark.args]


def _record(req_id: str, outcome: str, nodeid: str) -> None:
    _REPORT.setdefault(req_id, {}).setdefault(outcome, []).append(nodeid)


def pytest_deselected(items: list[pytest.Item]) -> None:
    for item in items:
        for req_id in _ids(item):
            _record(req_id, "deselected", item.nodeid)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):  # type: ignore[no-untyped-def]
    outcome = yield
    report = outcome.get_result()
    failed_early = report.when == "setup" and report.outcome != "passed"
    if report.when == "call" or failed_early:
        for req_id in _ids(item):
            _record(req_id, report.outcome, item.nodeid)


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Write the report. With pytest-xdist each worker writes a part, and the parts are merged."""
    path = session.config.getoption("--req-report")
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    worker = getattr(session.config, "workerinput", None)
    if worker is not None:
        # A worker of a run in several processes: the tests ran here, not in the
        # process that writes the report.
        part = target.with_name(f"{target.name}.{worker['workerid']}.part")
        part.write_text(json.dumps(_REPORT), encoding="utf-8")
        return
    merged = {
        req_id: {k: list(v) for k, v in outcomes.items()} for req_id, outcomes in _REPORT.items()
    }
    for part in sorted(target.parent.glob(f"{target.name}.*.part")):
        for req_id, outcomes in json.loads(part.read_text(encoding="utf-8")).items():
            for outcome, nodeids in outcomes.items():
                merged.setdefault(req_id, {}).setdefault(outcome, []).extend(nodeids)
        part.unlink()
    for outcomes in merged.values():
        for outcome in outcomes:
            outcomes[outcome] = sorted(set(outcomes[outcome]))
    target.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
