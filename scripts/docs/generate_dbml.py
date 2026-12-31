#!/usr/bin/env python3
"""Write docs/design/ratelbss.dbml, the database diagram for https://dbdiagram.io, from the models.

    python scripts/docs/generate_dbml.py           # write the file
    python scripts/docs/generate_dbml.py --check   # exit 1 if the file is out of date

The SQLAlchemy models are the source, so the diagram cannot drift from the code:
tests/tooling/test_design_docs.py runs the check. No database is needed. A new table must be given
a group and a one-line note below, or this stops and says so.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import CheckConstraint, Column, ForeignKeyConstraint, MetaData, Table
from sqlalchemy import UniqueConstraint as Unique
from sqlalchemy.dialects import postgresql

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "docs" / "design" / "ratelbss.dbml"
DIALECT = postgresql.dialect()  # type: ignore[no-untyped-call]

# group -> (header colour, {table: note}). "PERSONAL DATA" marks tables that describe a person.
GROUPS: dict[str, tuple[str, dict[str, str]]] = {
    "customers_and_lines": (
        "#1D4ED8",
        {
            "customer": "PERSONAL DATA. Who a line belongs to, with the KYC status",
            "customer_nimc_record": "PERSONAL DATA. The NIMC record of a matched NIN check",
            "customer_audit": "PERSONAL DATA. Append only. Registration, NIN checks, KYC decisions",
            "sim": "SIM stock. Never Ki or OPc: those live only in RatelLink",
            "number": "Phone number stock",
            "plan": "Plans on sale or retired",
            "bundle": "Data bundles on sale or retired",
            "line": "Customer, SIM, number and plan. Only the state machine changes its state",
            "welcome_window": "Starts the reserved data period once on a successful network attach",
            "interconnect_access": "Outgoing voice permission bound to a line and number",
            "line_audit": "Append only. Every state change: who, why, from, to",
            "customer_sms": "PERSONAL DATA. Outbox of texts the voice VM sends from 555",
            "idempotent_create": "Which Idempotency-Key created which customer or line",
        },
    ),
    "money": (
        "#047857",
        {
            "wallet": "Airtime balance of a line: always the sum of its ledger entries",
            "ledger_entry": "Append only, enforced by triggers (ADR 0009). Money in + and out -",
            "allowance_bucket": "Data from one plan or bundle, until it expires",
            "complimentary_grant": "Non-monetary data grant, operator and retry key",
            "allowance_receipt": "Original offer name and exact posting for a data allowance",
            "usage_rating": "One row per rated usage record, so a record is rated once",
            "call_reservation": "Airtime held for a call while it runs (ADR 0013)",
            "call_charge": "One row per charged call record, so a call is charged once",
            "call_rating": "One row per call record: its cost at the tariff of its start. No money",
            "sms_charge": "One row per text the SMS centre asked about",
            "payment": "One row per gateway transaction. Credited once, after verification",
            "catalogue_setting": "One row: airtime limits, call and SMS rates, voucher values",
            "voice_tariff_event": "Voice price drafts, approvals and withdrawals in revision order",
            "catalogue_audit": "Append only. Every catalogue change: who and why",
        },
    ),
    "vouchers": (
        "#B45309",
        {
            "voucher_batch": "A batch requested, approved and printed in RatelDesk",
            "voucher": "One prepaid card. Only hashes of its PIN are stored",
            "voucher_event": "Append only. Every voucher step: who, what, why",
            "voucher_attempt": "Failed redemptions counted per card number",
            "voucher_pin_attempt": "PERSONAL DATA. Failed redemptions counted per phone number",
        },
    ),
    "metering": (
        "#7C3AED",
        {
            "usage_record": "PERSONAL DATA. Bytes per IMSI per 300 second interval",
            "call_record": "PERSONAL DATA. Who called whom, when, and how it ended",
            "live_call": "PERSONAL DATA. Calls going on now, replaced every minute (ADR 0022)",
            "live_call_report": "One row: when the voice VM last listed the calls going on",
        },
    ),
    "staff": (
        "#475569",
        {
            "staff_user": "RatelDesk accounts and roles. Passwords only as scrypt hashes",
            "staff_session": "Signed-in sessions. Only the hash of the cookie value",
            "desk_audit": "Account changes, stock imports and report downloads. Append-only",
        },
    ),
    "network": (
        "#BE123C",
        {
            "network_report": "The latest report of each network VM (one row per VM)",
            "network_enb": "Every eNB ever seen, up or down and since when",
        },
    ),
}

HEADER = """\
// RatelBSS and RatelMeter: the PostgreSQL schema on bss-app.
// GENERATED by scripts/docs/generate_dbml.py from the SQLAlchemy models. Do not edit by hand.
// To see it: open https://dbdiagram.io/d, and paste this whole file in the editor.
// Money is whole kobo (bigint). Time is timestamptz, UTC.

Project ratelbss {
  database_type: 'PostgreSQL'
  Note: 'Ratelplus Subscriber Platform. Explained in docs/design/erd.md'
}
"""


def metadata() -> MetaData:
    sys.path.insert(0, str(ROOT / "services"))
    from app.models import Base  # registers every table

    return Base.metadata


def _quote(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _type(column: Column[Any]) -> str:
    name = column.type.compile(dialect=DIALECT).lower()
    if name == "timestamp with time zone":
        return "timestamptz"
    return f'"{name}"' if " " in name else name  # "double precision" is one type, not two words


def _default(column: Column[Any]) -> str | None:
    if column.server_default is None:
        return None
    value = getattr(column.server_default, "arg", None)
    if isinstance(value, str):
        return value if value in ("true", "false") or value.isdigit() else _quote(value)
    return f"`{str(value).lower()}`"  # func.now()


def _columns_of(constraint: Unique | ForeignKeyConstraint) -> tuple[str, ...]:
    return tuple(c.name for c in constraint.columns)


def _unique_sets(table: Table) -> set[tuple[str, ...]]:
    found = {_columns_of(c) for c in table.constraints if isinstance(c, Unique)}
    return found | {tuple(c.name for c in i.columns) for i in table.indexes if i.unique}


def _name(constraint: Any) -> str:
    return str(DIALECT.identifier_preparer.format_constraint(constraint))


def _column(table: Table, column: Column[Any], uniques: set[tuple[str, ...]]) -> str:
    settings: list[str] = []
    if column.primary_key and len(table.primary_key.columns) == 1:
        settings.append("pk")
        if table.autoincrement_column is column:
            settings.append("increment")
    elif not column.nullable:
        settings.append("not null")
    if (column.name,) in uniques:
        settings.append("unique")
    default = _default(column)
    if default is not None:
        settings.append(f"default: {default}")
    tail = f" [{', '.join(settings)}]" if settings else ""
    return f"  {column.name} {_type(column)}{tail}"


def _table(table: Table, colour: str, note: str) -> str:
    uniques = _unique_sets(table)
    lines = [f"Table {table.name} [headercolor: {colour}] {{"]
    lines += [_column(table, column, uniques) for column in table.columns]

    indexes: list[str] = []
    if len(table.primary_key.columns) > 1:
        indexes.append(f"    ({', '.join(c.name for c in table.primary_key.columns)}) [pk]")
    for unique in sorted(
        (c for c in table.constraints if isinstance(c, Unique) and len(c.columns) > 1), key=_name
    ):
        indexes.append(f"    ({', '.join(_columns_of(unique))}) [unique, name: '{_name(unique)}']")
    for index in sorted((i for i in table.indexes if not i.unique), key=lambda i: str(i.name)):
        columns = ", ".join(c.name for c in index.columns)
        indexes.append(f"    ({columns}) [name: '{index.name}']")
    if indexes:
        lines += ["", "  indexes {", *indexes, "  }"]

    checks = sorted(
        (c for c in table.constraints if isinstance(c, CheckConstraint)), key=lambda c: _name(c)
    )
    if checks:
        lines += ["", "  checks {"]
        lines += [f"    `{c.sqltext}` [name: '{_name(c)}']" for c in checks]
        lines.append("  }")
    return "\n".join([*lines, "", f"  Note: {_quote(note)}", "}"])


def _references(table: Table) -> list[str]:
    found: list[str] = []
    single_key = len(table.primary_key.columns) == 1
    uniques = _unique_sets(table) | (
        {tuple(table.primary_key.columns.keys())} if single_key else set()
    )
    for fk in sorted(table.foreign_key_constraints, key=_name):
        element = fk.elements[0]
        own, other = fk.columns[0], element.column
        one_to_one = (own.name,) in uniques
        rule = (fk.ondelete or "no action").lower()
        found.append(
            f"Ref {_name(fk)}: {table.name}.{own.name} {'-' if one_to_one else '>'} "
            f"{other.table.name}.{other.name} [delete: {rule}]"
        )
    return found


def render(meta: MetaData) -> str:
    grouped = [name for _, notes in GROUPS.values() for name in notes]
    missing = sorted(set(meta.tables) - set(grouped))
    gone = sorted(set(grouped) - set(meta.tables))
    if missing or gone or len(grouped) != len(set(grouped)):
        raise SystemExit(
            f"GROUPS in {Path(__file__).name} does not match the models: "
            f"add {missing or 'nothing'}, remove {gone or 'nothing'}"
        )
    parts = [HEADER]
    for group, (colour, notes) in GROUPS.items():
        parts.append(f"// ---- {group.replace('_', ' ')} ----\n")
        parts += [_table(meta.tables[name], colour, note) + "\n" for name, note in notes.items()]
    parts.append("// ---- foreign keys ----\n")
    parts.append("\n".join(r for name in grouped for r in _references(meta.tables[name])) + "\n")
    for group, (colour, notes) in GROUPS.items():
        members = "\n".join(f"  {name}" for name in notes)
        parts.append(f"TableGroup {group} [color: {colour}] {{\n{members}\n}}\n")
    return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare only, write nothing")
    args = parser.parse_args()
    text = render(metadata())
    if not args.check:
        OUTPUT.write_text(text)
        sys.stdout.write(f"wrote {OUTPUT.relative_to(ROOT)}\n")
        return 0
    if OUTPUT.exists() and OUTPUT.read_text() == text:
        sys.stdout.write("the DBML matches the models\n")
        return 0
    sys.stderr.write("out of date: run python scripts/docs/generate_dbml.py\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
