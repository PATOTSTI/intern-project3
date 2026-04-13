"""
Data models for ATM journal log records.

Each TransactionRecord maps to one receipt block (the printed slip section
delimited by **********.) found inside the log file.

Each EventRecord maps to one timestamped action line captured between a
TRANSACTION START and TRANSACTION END marker.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TransactionRecord:
    """Represents one receipt block parsed from the ATM .jrn log."""

    # Session tracking
    session_no: int          # Sequential counter per TRANSACTION START/END pair
    receipt_no: int          # 1-based index of this receipt within its session

    # Receipt header fields
    date_time: str = ""      # DATE-TIME value from receipt
    atm_id: str = ""         # ATM ID portion of ATM ID/SEQ NO.
    seq_no: str = ""         # Sequence number portion of ATM ID/SEQ NO.
    issuer_no: str = ""      # ISSUER NO.
    card_number: str = ""    # CARD NUMBER (already masked in source)
    account_no: str = ""     # ACCOUNT NO. (may be blank or include type suffix)

    # Transaction details
    transaction_type: str = ""          # TRANSACTION type label
    amt_requested: Optional[float] = None   # AMT REQ. parsed as float (None if absent)
    amt_authorized: Optional[float] = None  # AMT AUTH. parsed as float (None if absent)
    bnet_trace_no: str = ""             # BNET TRACE NO.
    logkey: str = ""                    # LOGKEY

    # Extra context
    error_note: str = ""          # Any non-field lines after receipt fields (e.g. NAK errors)
    session_start_time: str = ""  # HH:MM:SS of the TRANSACTION START event
    session_end_time: str = ""    # HH:MM:SS of the TRANSACTION END event


@dataclass
class EventRecord:
    """Represents a single timestamped event line captured during a session."""

    session_no: int      # Which session this event belongs to
    timestamp: str       # HH:MM:SS extracted from the log line
    event_text: str      # Full text of the event after the timestamp
