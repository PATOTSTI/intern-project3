"""
Data models for ATM journal log records.

Each TransactionRecord maps to one receipt block (the printed slip section
delimited by **********.) found inside the log file.

Each EventRecord maps to one timestamped action line captured between a
TRANSACTION START and TRANSACTION END marker.
"""

from dataclasses import dataclass, field
from typing import Optional
import re


@dataclass
class TransactionRecord:
    """Represents one receipt block parsed from the ATM .jrn log."""

    # Session tracking
    session_no: int          # Sequential counter per TRANSACTION START/END pair
    receipt_no: int          # 1-based index of this receipt within its session
    source_file: str = ""   # Source filename this row came from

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
    dispense_details: str = ""          # CASH dispense pattern (e.g. "2:2,2; 3:3,1;")

    # Extra context
    error_note: str = ""          # Any non-field lines after receipt fields (e.g. NAK errors)
    session_start_time: str = ""  # HH:MM:SS of the TRANSACTION START event
    session_end_time: str = ""    # HH:MM:SS of the TRANSACTION END event

    @property
    def dispense_breakdown(self) -> str:
        """Human-readable breakdown of dispense details for reports.

        Example:
            "1:1,1; 2:2,2; 3:3,1;" ->
            "Bucket 1 x1 (500), Bucket 2 x2 (100), Bucket 3 x1 (1000)"
        """
        if not self.dispense_details:
            return ""

        token_rows = re.findall(r"(\d+):(\d+),(\d+);", self.dispense_details)
        if not token_rows:
            return ""

        # Use denomination labels only when the mapping is self-consistent
        # against the requested amount. This prevents incorrect labels on NCR logs.
        bucket_denom = {"1": 500, "2": 100, "3": 1000}
        reconstructed_total = 0
        all_mapped = True
        for bucket, _cassette, count in token_rows:
            denom = bucket_denom.get(bucket)
            if denom is None:
                all_mapped = False
                break
            reconstructed_total += int(count) * denom

        can_show_denom = (
            all_mapped
            and self.amt_requested is not None
            and abs(reconstructed_total - self.amt_requested) < 0.01
        )

        parts = []
        for bucket, _cassette, count in token_rows:
            if can_show_denom:
                parts.append(f"Bucket {bucket} x{count} ({bucket_denom[bucket]})")
            else:
                parts.append(f"Bucket {bucket} x{count}")

        return ", ".join(parts)


@dataclass
class EventRecord:
    """Represents a single timestamped event line captured during a session."""

    session_no: int      # Which session this event belongs to
    timestamp: str       # HH:MM:SS extracted from the log line
    event_text: str      # Full text of the event after the timestamp
