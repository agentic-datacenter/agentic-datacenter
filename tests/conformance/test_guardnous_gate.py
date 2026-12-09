"""The GuardNous example gate maps the change gate's tier to a verdict.

GuardNous is not vendored: a stand-in policy with the same interface
(``evaluate``, ``DEFAULT_RULES``, ``REVIEW``) is written to a temporary folder.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER = REPO / "examples/guardnous-gate/server.py"

STAND_IN = """
AUTO, REVIEW, TWO_PERSON = "auto", "review", "two_person"
APPROVALS = {AUTO: 0, REVIEW: 1, TWO_PERSON: 2}
DEFAULT_RULES = [{"name": "Pumps", "tier": TWO_PERSON, "paths": ["plant/pumps.*"]},
                 {"name": "Lights", "tier": AUTO, "paths": ["plant/lights.*"]}]
def evaluate(files, rules, default_tier, *, complete=True):
    order = [AUTO, REVIEW, TWO_PERSON]
    tiers = []
    for f in files:
        hit = [r["tier"] for r in rules
               if any(f["path"].startswith(p.rstrip("*")) for p in r["paths"])]
        tiers.append(max(hit, key=order.index) if hit else default_tier)
    tier = max(tiers, key=order.index) if tiers else REVIEW
    return {"tier": tier, "required_approvals": APPROVALS[tier], "reasons": ["stand-in"],
            "files": files}
"""


def load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, safety: str = "1"):
    policy = tmp_path / "backend/app/services/change_gate/policy.py"
    policy.parent.mkdir(parents=True)
    policy.write_text(STAND_IN, encoding="utf-8")
    monkeypatch.setenv("GUARDNOUS_SRC", str(tmp_path))
    monkeypatch.setenv("ADC_ADAPTER_SAFETY", safety)
    spec = importlib.util.spec_from_file_location(f"guardnous_gate_{safety}", SERVER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(tags, **premises):
    base = {
        "contract_known": True,
        "schema_errors": [],
        "bound_errors": [],
        "limit_errors": [],
        "premises": [],
        "writes": [{"tag": t, "value": 1, "previous": 0} for t in tags],
    }
    return {"premises": {**base, **premises}}


def test_tier_maps_to_verdict(tmp_path, monkeypatch):
    gate = load(tmp_path, monkeypatch)
    assert gate.decide(request(["lights.a"]))["verdict"] == "ALLOW"
    review = gate.decide(request(["cooling.x"]))
    assert (review["verdict"], review["required_approvers"]) == ("VERIFY", 1)
    two = gate.decide(request(["lights.a", "pumps.dp"]))
    assert (two["verdict"], two["required_approvers"]) == ("VERIFY", 2)


def test_safety_layer_refuses_before_the_policy(tmp_path, monkeypatch):
    gate = load(tmp_path, monkeypatch)
    assert gate.decide(request(["lights.a"], limit_errors=["too far"]))["verdict"] == "DENY"
    assert gate.decide(request(["lights.a"], contract_known=False))["verdict"] == "DENY"
    held = [{"expr": "p", "holds": None}]
    assert gate.decide(request(["lights.a"], premises=held))["verdict"] == "ABSTAIN"
    failed = [{"expr": "p", "holds": False}]
    assert gate.decide(request(["lights.a"], premises=failed))["verdict"] == "DENY"


def test_without_safety_layer_the_policy_alone_decides(tmp_path, monkeypatch):
    gate = load(tmp_path, monkeypatch, safety="0")
    assert gate.decide(request(["lights.a"], limit_errors=["too far"]))["verdict"] == "ALLOW"
