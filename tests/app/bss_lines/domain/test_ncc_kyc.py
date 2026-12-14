"""The NCC monthly KYC report's rows and its Excel file. Synthetic data only."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, date, datetime

from app.bss_lines.domain import xlsx
from app.bss_lines.domain.ncc_kyc import COLUMNS, KycSubject, local_number, month_bounds, rows


def subject(**changes: object) -> KycSubject:
    base: dict[str, object] = {
        "nin": "00000000001",
        "numbers": ("2342060000001",),
        "first_name": "Test",
        "last_name": "Person",
        "middle_name": "",
        "gender": "x",
        "date_of_birth": date(1990, 2, 1),
        "state_of_origin": "Kano",
        "lga": "Nassarawa",
        "contact_phone": "08000000000",
        "address": "synthetic",
        "verified_at": datetime(2026, 12, 14, 9, 0, tzinfo=UTC),
        "completed_at": datetime(2026, 12, 14, 9, 30, tzinfo=UTC),
    }
    return KycSubject(**(base | changes))  # type: ignore[arg-type]


def test_the_header_is_the_ncc_template() -> None:
    assert rows([])[0] == list(COLUMNS)
    assert len(COLUMNS) == 17


def test_a_month_is_counted_in_wat() -> None:
    start, end = month_bounds("2026-12")
    assert start == datetime(2026, 11, 30, 23, 0, tzinfo=UTC)
    assert end == datetime(2026, 12, 31, 23, 0, tzinfo=UTC)


def test_numbers_are_written_the_nigerian_way() -> None:
    assert local_number("2342064730000") == "02064730000"
    assert local_number("02064730000") == "02064730000"


def test_one_row_in_the_template_order() -> None:
    assert rows([subject()])[1] == [
        "1", "02060000001", "00000000001", "Match", "Test", "Person", "", "x", "1990-02-01",
        "Kano", "Nassarawa", "08000000000", "synthetic", "Completed", "Agent",
        "2026-12-14 10:00:00", "2026-12-14 10:30:00",
    ]  # fmt: skip


def test_one_row_per_nin_with_its_numbers_together() -> None:
    table = rows(
        [
            subject(numbers=("2342060000001", "2342060000002")),
            subject(
                numbers=("2342060000003",),
                verified_at=datetime(2026, 12, 15, tzinfo=UTC),
                completed_at=None,
            ),
            subject(nin="00000000002", numbers=("2342060000009",), completed_at=None),
        ]
    )
    assert len(table) == 3
    assert table[1][2] == "00000000001"
    assert table[1][1] == "02060000001, 02060000002, 02060000003"
    assert table[2][0] == "2" and table[2][13] == "Pending" and table[2][16] == ""


def test_missing_origin_and_lga_are_blank() -> None:
    assert rows([subject(state_of_origin=None, lga=None)])[1][9:11] == ["", ""]


def test_the_excel_file_keeps_every_value_as_text() -> None:
    data = xlsx.workbook("NCC KYC 2026-12", [["NIN", "ADDRESS"], ["00000000001", "1 <A> & B\x01"]])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        assert "[Content_Types].xml" in z.namelist()
    assert 't="inlineStr"' in sheet and "<v>" not in sheet  # no number cells at all
    assert "00000000001" in sheet  # the leading zeros are there
    assert "1 &lt;A&gt; &amp; B" in sheet and "\x01" not in sheet
    assert re.search(r'<c r="B2" t="inlineStr">', sheet)
