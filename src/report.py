"""
Excel report generator for ATM transaction records.

Produces a workbook with three sheets:
  1. Transactions  – one row per receipt block with all parsed fields
  2. Events        – one row per timestamped event line grouped by session
  3. Summary       – aggregate counts and totals per transaction type
"""

from __future__ import annotations

import csv as _csv
from collections import defaultdict
from typing import List

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import EventRecord, TransactionRecord

# -------------------------------------------------------------------
# Style constants
# -------------------------------------------------------------------

_HEADER_FILL = PatternFill("solid", fgColor="1F497D")   # dark blue
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_TITLE_FONT  = Font(bold=True, size=13, color="1F497D")

_ALT_FILL  = PatternFill("solid", fgColor="DCE6F1")     # light blue stripe
_TOTAL_FONT = Font(bold=True, size=11)

_CENTER = Alignment(horizontal="center", vertical="center")
_LEFT   = Alignment(horizontal="left",   vertical="center", wrap_text=True)

# -------------------------------------------------------------------
# Column definitions: (header label, attribute name, width hint)
# -------------------------------------------------------------------

_TXN_COLS = [
    ("Session No.",         "session_no",          12),
    ("Receipt No.",         "receipt_no",          12),
    ("Source File",         "source_file",         30),
    ("Date / Time",         "date_time",           22),
    ("ATM ID",              "atm_id",              14),
    ("Seq No.",             "seq_no",              10),
    ("Issuer No.",          "issuer_no",           12),
    ("Card Number",         "card_number",         18),
    ("Account No.",         "account_no",          32),
    ("Transaction Type",    "transaction_type",    20),
    ("Amt Requested",       "amt_requested",       16),
    ("Amt Authorized",      "amt_authorized",      16),
    ("BNET Trace No.",      "bnet_trace_no",       16),
    ("Log Key",             "logkey",              14),
    ("Dispense Details",    "dispense_details",    24),
    ("Dispense Breakdown",  "dispense_breakdown",  48),
    ("Error / Note",        "error_note",          40),
    ("Session Start",       "session_start_time",  14),
    ("Session End",         "session_end_time",    14),
]

_EVT_COLS = [
    ("Session No.",  "session_no",   12),
    ("Timestamp",    "timestamp",    12),
    ("Event",        "event_text",   70),
]

_SUM_COLS = [
    ("Transaction Type",    20),
    ("Count",               10),
    ("Total Amt Requested", 22),
    ("Total Amt Authorized", 22),
]


# -------------------------------------------------------------------
# Internal helpers
# -------------------------------------------------------------------

def _style_header_row(ws, row_num: int) -> None:
    for cell in ws[row_num]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = _CENTER


def _apply_column_widths(ws, col_specs: list) -> None:
    for col_idx, spec in enumerate(col_specs, start=1):
        width = spec[2] if len(spec) >= 3 else 18
        ws.column_dimensions[get_column_letter(col_idx)].width = width


def _write_title(ws, title: str, span: int) -> int:
    """Write a merged title row and return the row number used."""
    ws.append([title])
    row = ws.max_row
    ws.merge_cells(
        start_row=row, start_column=1,
        end_row=row,   end_column=span
    )
    ws.cell(row=row, column=1).font = _TITLE_FONT
    ws.cell(row=row, column=1).alignment = _CENTER
    ws.row_dimensions[row].height = 22
    return row


# -------------------------------------------------------------------
# Sheet builders
# -------------------------------------------------------------------

def _build_transactions(ws, transactions: List[TransactionRecord], log_filename: str) -> None:
    span = len(_TXN_COLS)
    _write_title(ws, f"ATM Transaction Log Report  —  {log_filename}", span)
    ws.append([])  # spacer

    # Header
    ws.append([col[0] for col in _TXN_COLS])
    header_row = ws.max_row
    _style_header_row(ws, header_row)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    # Data
    for i, txn in enumerate(transactions):
        row_vals = [getattr(txn, col[1]) for col in _TXN_COLS]
        ws.append(row_vals)
        if i % 2 == 1:
            for cell in ws[ws.max_row]:
                cell.fill = _ALT_FILL
        # Right-align numeric amount cells (columns 10 and 11)
        for col_offset in (10, 11):
            c = ws.cell(row=ws.max_row, column=col_offset)
            if c.value is not None:
                c.alignment = Alignment(horizontal="right")
                c.number_format = '#,##0.00'

    _apply_column_widths(ws, _TXN_COLS)


def _build_events(ws, events: List[EventRecord]) -> None:
    span = len(_EVT_COLS)
    _write_title(ws, "ATM Event Log", span)
    ws.append([])

    ws.append([col[0] for col in _EVT_COLS])
    header_row = ws.max_row
    _style_header_row(ws, header_row)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    for i, evt in enumerate(events):
        row_vals = [getattr(evt, col[1]) for col in _EVT_COLS]
        ws.append(row_vals)
        if i % 2 == 1:
            for cell in ws[ws.max_row]:
                cell.fill = _ALT_FILL
        # Wrap the event text column
        ws.cell(row=ws.max_row, column=3).alignment = _LEFT

    _apply_column_widths(ws, _EVT_COLS)


def _build_summary(ws, transactions: List[TransactionRecord]) -> None:
    _write_title(ws, "Transaction Summary", len(_SUM_COLS))
    ws.append([])

    ws.append([col[0] for col in _SUM_COLS])
    header_row = ws.max_row
    _style_header_row(ws, header_row)

    # Aggregate by transaction type
    counts: dict   = defaultdict(int)
    req_totals: dict = defaultdict(float)
    auth_totals: dict = defaultdict(float)

    for txn in transactions:
        t = txn.transaction_type or "UNKNOWN"
        counts[t] += 1
        req_totals[t]  += txn.amt_requested  or 0.0
        auth_totals[t] += txn.amt_authorized or 0.0

    for t_type in sorted(counts):
        row = [t_type, counts[t_type], req_totals[t_type], auth_totals[t_type]]
        ws.append(row)
        # Format amount cells
        for col_idx in (3, 4):
            c = ws.cell(row=ws.max_row, column=col_idx)
            c.number_format = '#,##0.00'
            c.alignment = Alignment(horizontal="right")

    # Totals row
    ws.append([
        "TOTAL",
        sum(counts.values()),
        sum(req_totals.values()),
        sum(auth_totals.values()),
    ])
    total_row = ws.max_row
    for c in ws[total_row]:
        c.font = _TOTAL_FONT
    for col_idx in (3, 4):
        c = ws.cell(row=total_row, column=col_idx)
        c.number_format = '#,##0.00'
        c.alignment = Alignment(horizontal="right")

    for col_idx, spec in enumerate(_SUM_COLS, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = spec[1]


# -------------------------------------------------------------------
# Public API
# -------------------------------------------------------------------

def generate_report(
    transactions: List[TransactionRecord],
    events: List[EventRecord],
    output_path: str,
    log_filename: str = "",
) -> str:
    """Build and save an Excel workbook from parsed ATM log data.

    Parameters
    ----------
    transactions : list[TransactionRecord]
        Parsed receipt records from parse_jrn().
    events : list[EventRecord]
        Parsed event records from parse_jrn().
    output_path : str
        Destination path for the .xlsx file.
    log_filename : str
        Source filename shown in the report title (cosmetic only).

    Returns
    -------
    str
        The resolved output_path where the file was saved.
    """
    wb = openpyxl.Workbook()

    ws_txn = wb.active
    ws_txn.title = "Transactions"
    _build_transactions(ws_txn, transactions, log_filename)

    ws_evt = wb.create_sheet("Events")
    _build_events(ws_evt, events)

    ws_sum = wb.create_sheet("Summary")
    _build_summary(ws_sum, transactions)

    wb.save(output_path)
    return output_path


def generate_csv(transactions: List[TransactionRecord], output_path: str) -> str:
    """Write the Transactions list to a flat CSV file.

    Uses UTF-8 with BOM (utf-8-sig) so that Excel opens the file correctly
    without showing garbled characters.

    Parameters
    ----------
    transactions : list[TransactionRecord]
        Parsed receipt records from parse_jrn().
    output_path : str
        Destination path for the .csv file.

    Returns
    -------
    str
        The resolved output_path where the file was saved.
    """
    with open(output_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = _csv.writer(fh)
        writer.writerow([col[0] for col in _TXN_COLS])
        for txn in transactions:
            writer.writerow([getattr(txn, col[1]) for col in _TXN_COLS])
    return output_path
