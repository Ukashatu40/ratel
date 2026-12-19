"""The design documents (docs/design/) still match the code.

Diagrams go stale quietly. What can be compared with the code is: the database diagram with the
models, the tables, operations and permissions named in the text with the real ones, and the line
states. What a diagram means still needs a reader.
"""

from __future__ import annotations

import importlib.util
import ipaddress
import re
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from app.bss_lines.domain.staff import PERMISSIONS, Permission, Role
from app.bss_lines.domain.state_machine import (
    InvalidSuspensionState,
    InvalidTransition,
    LineState,
    OnExhaustion,
    validate_transition,
)
from ratel_link.domain.api_keys import ApiKeyRecord
from ratel_link.domain.audit import AuditEntry
from ratel_link.domain.ip_pool import IpAllocation
from ratel_link.domain.line_state import LineState as RatelLinkLineState
from ratel_link.domain.sim_keys import SimKeyDocument
from ratel_link.repositories import mongo

ROOT = Path(__file__).resolve().parents[2]
DESIGN = ROOT / "docs" / "design"
DOCUMENTS = sorted(DESIGN.glob("*.md"))
OPERATION = re.compile(r"\b(?:link|meter|bss|desk|network)_[a-z]+(?:_[a-z]+)+\b")
# Modules, tables and settings that look like an operation id but are not one.
NOT_OPERATIONS = {"bss_lines", "bss_money", "network_watch", "network_report", "network_enb"}


def _generator() -> ModuleType:
    path = ROOT / "scripts" / "docs" / "generate_dbml.py"
    spec = importlib.util.spec_from_file_location("generate_dbml", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _operations() -> set[str]:
    contract = yaml.safe_load((ROOT / "contracts" / "openapi.yaml").read_text())
    return {
        operation["operationId"]
        for path in contract["paths"].values()
        for operation in path.values()
        if isinstance(operation, dict) and "operationId" in operation
    }


def test_the_database_diagram_matches_the_models() -> None:
    generator = _generator()
    expected = generator.render(generator.metadata())
    assert generator.OUTPUT.read_text() == expected, "run python scripts/docs/generate_dbml.py"


def test_the_ratellink_diagram_matches_its_collections() -> None:
    """MongoDB has no models to generate from, so the hand-written file is compared instead."""
    text = (DESIGN / "ratellink.dbml").read_text()
    tables = {
        name: dict(
            re.findall(
                r"^  ([a-z_]+) (?:string|object|date|number|array|boolean)\b(.*)$", body, re.M
            )
        )
        for name, body in re.findall(r"^Table (\w+) .*?\{\n(.*?)^\}", text, re.M | re.S)
    }
    stored = {
        mongo.SIM_KEY: SimKeyDocument.__annotations__,
        mongo.API_KEY: ApiKeyRecord.__annotations__,
        mongo.AUDIT_LOG: AuditEntry.__annotations__,
        mongo.IP_ALLOCATION: IpAllocation.__annotations__,
        mongo.ATTACH_IP_ALLOCATION: IpAllocation.__annotations__,
        mongo.LINE_STATE: RatelLinkLineState.__annotations__,
    }
    assert {t: set(fields) for t, fields in tables.items()} == {
        t: set(fields) for t, fields in stored.items()
    }
    unique = {
        (t, f) for t, fs in tables.items() for f, s in fs.items() if re.search("pk|unique", s)
    }
    assert unique == set(mongo.UNIQUE_INDEXES)


def test_every_table_is_in_the_erd_document() -> None:
    text = (DESIGN / "erd.md").read_text()
    missing = [t for t in _generator().metadata().tables if not re.search(rf"\b{t}\b", text)]
    assert missing == []


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda p: p.name)
def test_operations_named_in_the_documents_exist(document: Path) -> None:
    named = set(OPERATION.findall(document.read_text())) - NOT_OPERATIONS
    assert named - _operations() == set()


def test_the_low_level_design_lists_every_operation() -> None:
    text = (DESIGN / "lld.md").read_text()
    assert [name for name in sorted(_operations()) if f"`{name}`" not in text] == []


def test_the_permission_table_matches_the_code() -> None:
    rows = {
        cells[0].strip("`"): [bool(c) for c in cells[1:]]
        for line in (DESIGN / "use-cases.md").read_text().splitlines()
        if (m := re.match(r"^\| (`[a-z_]+`) \|(.*)\|$", line))
        and (cells := [m.group(1), *(c.strip() for c in m.group(2).split("|"))])
        and cells[0].strip("`") in {p.value for p in Permission}
    }
    columns = [Role.AGENT, Role.ADMIN, Role.NOC, Role.AUDITOR]
    assert rows == {p.value: [p in PERMISSIONS[r] for r in columns] for p in Permission}


def test_the_line_state_diagram_matches_the_state_machine() -> None:
    text = (DESIGN / "lld.md").read_text()
    section = text.split("### Line states", 1)[1].split("```mermaid", 1)[1].split("```", 1)[0]
    states = {s.value for s in LineState}
    drawn = {
        (a, b) for a, b in re.findall(r"^\s*(\w+) --> (\w+)", section, re.M) if {a, b} <= states
    }
    allowed: set[tuple[str, str]] = set()
    for source in LineState:
        for target in LineState:
            try:
                validate_transition(
                    source,
                    target,
                    state_before_suspension=target,
                    on_exhaustion=OnExhaustion.SLOW,
                )
            except (InvalidTransition, InvalidSuspensionState):
                continue
            allowed.add((source.value, target.value))
    assert drawn == allowed


@pytest.mark.parametrize(
    "document", [*DOCUMENTS, *sorted(DESIGN.glob("*.dbml"))], ids=lambda p: p.name
)
def test_no_address_or_subscriber_number_is_published(document: Path) -> None:
    """The repository is public: no host address, phone number, IMSI or ICCID in the documents."""
    text = document.read_text()
    found = []
    for candidate in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
        try:
            if not ipaddress.ip_address(candidate).is_loopback:
                found.append(candidate)
        except ValueError:
            continue
    assert found == []
    assert re.findall(r"\b\d{10,20}\b", text) == []
