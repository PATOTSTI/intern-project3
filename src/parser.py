"""
ATM log parser for multiple vendor formats.

Log structure overview
----------------------
The file is a plain-text sequential log.  Key line types:

  *NNN*HH:MM:SS GO IN SERVICE COMMAND   -- periodic ATM heartbeat (outside sessions)
  HH:MM:SS -> TRANSACTION START          -- opens a transaction session
  HH:MM:SS <- TRANSACTION END            -- closes a transaction session
  **********,                            -- receipt separator (starts a receipt block)
  FIELD_NAME   : VALUE                   -- key/value field inside a receipt block
  HH:MM:SS EVENT_TEXT                    -- timestamped action event inside a session
  ERROR MESSAGE                          -- free-text error line inside a receipt block

One file can contain many sessions.  Each session may contain multiple receipt
blocks (e.g. retried BAL INQUIRYs, multi-step PIN CHANGEs).  A session may also
contain zero receipt blocks (aborted transactions).

Parsers return:
  transactions -- list of TransactionRecord, one per receipt block
  events       -- list of EventRecord, one per timestamped line inside any session
"""

import re
from typing import List, Tuple, Optional, Dict

from .models import TransactionRecord, EventRecord

# -------------------------------------------------------------------
# Compiled regular expressions
# -------------------------------------------------------------------

# Timestamped event line: "HH:MM:SS rest of text"
_TS_RE = re.compile(r'^(\d{2}:\d{2}:\d{2})\s+(.*)', re.DOTALL)

# Receipt separator line: only asterisks followed by a dot ("**********.")
_SEP_RE = re.compile(r'^\*+\.$')

# Transaction boundary markers (appear inside a timestamped event line)
_TXN_START_RE = re.compile(r'-> TRANSACTION START')
_TXN_END_RE = re.compile(r'<- TRANSACTION END')
_DISPENSE_RE = re.compile(r'^CASH\s+((?:\d+:\d+,\d+;\s*)+)$')
_DISPENSE_TOKEN_RE = re.compile(r'\d+:\d+,\d+;')
_ANY_TIME_RE = re.compile(r'(\d{2}:\d{2}:\d{2})')

# NCR-specific patterns
_NCR_TXN_START_RE = re.compile(r'\bTRANSACTION START\b', re.IGNORECASE)
_NCR_TXN_END_RE = re.compile(r'\bTRANSACTION END\b', re.IGNORECASE)
_NCR_NOTES_PRESENTED_RE = re.compile(r'NOTES PRESENTED\s+(\d+(?:,\d+)*)', re.IGNORECASE)

# Receipt field patterns – field labels vary in spacing before the colon
_FIELD_RE: Dict[str, re.Pattern] = {
    "date_time":    re.compile(r'^DATE-TIME\s*:\s*(.+)'),
    "atm_seq":      re.compile(r'^ATM ID/SEQ NO\.\s*:\s*(.+)'),
    "issuer_no":    re.compile(r'^ISSUER NO\.\s*:\s*(.+)'),
    "card_number":  re.compile(r'^CARD NUMBER\s*:\s*(.+)'),
    "account_no":   re.compile(r'^ACCOUNT NO\.\s*:\s*(.+)'),
    "transaction":  re.compile(r'^TRANSACTION\s*:\s*(.+)'),
    "amt_req":      re.compile(r'^AMT REQ\.\s*:\s*(.+)'),
    "amt_auth":     re.compile(r'^AMT AUTH\.\s*:\s*(.+)'),
    "bnet_trace":   re.compile(r'^BNET TRACE NO\.\s*:\s*(.+)'),
    "logkey":       re.compile(r'^LOGKEY\s*:\s*(.+)'),
}


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------

def _parse_amount(raw: str) -> Optional[float]:
    """Convert a formatted amount string like '5,000.00' to a float.
    Returns None if the value is absent or cannot be parsed.
    """
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_atm_seq(raw: str) -> Tuple[str, str]:
    """Split 'ATMID/SEQNO' into (atm_id, seq_no).
    Returns (raw, '') if the slash is absent.
    """
    parts = raw.strip().split("/", 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return raw.strip(), ""


def _normalize_dispense_details(raw: str) -> str:
    """Normalize dispense details to a readable, consistent format.

    Buckets are sorted in fixed numeric order so displays remain stable.

    Example:
        "3:3,1;2:2,2;" -> "2:2,2; 3:3,1;"
    """
    tokens = _DISPENSE_TOKEN_RE.findall(raw)

    def _sort_key(token: str) -> tuple:
        bucket, cassette_count = token.split(":", 1)
        cassette, _count = cassette_count.split(",", 1)
        return (int(bucket), int(cassette))

    ordered_tokens = sorted(tokens, key=_sort_key)
    return " ".join(ordered_tokens).strip()


def _ncr_notes_to_dispense_details(raw_counts: str) -> str:
    """Convert NCR NOTES PRESENTED counts to dispense_details token format.

    Example:
        "1,0,1,0" -> "1:1,1; 3:3,1;"
    """
    tokens = []
    for idx, count_raw in enumerate(raw_counts.split(","), start=1):
        count = count_raw.strip()
        if not count:
            continue
        try:
            count_int = int(count)
        except ValueError:
            continue
        if count_int <= 0:
            continue
        tokens.append(f"{idx}:{idx},{count_int};")
    return _normalize_dispense_details("".join(tokens))


def _make_record(
    receipt: Dict[str, str],
    errors: List[str],
    session_no: int,
    receipt_no: int,
    session_start_time: str,
    dispense_details: str,
) -> TransactionRecord:
    """Build a TransactionRecord from collected receipt fields."""
    atm_id, seq_no = _parse_atm_seq(receipt.get("atm_seq", ""))
    return TransactionRecord(
        session_no=session_no,
        receipt_no=receipt_no,
        date_time=receipt.get("date_time", "").strip(),
        atm_id=atm_id,
        seq_no=seq_no,
        issuer_no=receipt.get("issuer_no", "").strip(),
        card_number=receipt.get("card_number", "").strip(),
        account_no=receipt.get("account_no", "").strip(),
        transaction_type=receipt.get("transaction", "").strip(),
        amt_requested=_parse_amount(receipt.get("amt_req", "")),
        amt_authorized=_parse_amount(receipt.get("amt_auth", "")),
        bnet_trace_no=receipt.get("bnet_trace", "").strip(),
        logkey=receipt.get("logkey", "").strip(),
        dispense_details=dispense_details.strip(),
        error_note="; ".join(errors).strip() if errors else "",
        session_start_time=session_start_time,
        session_end_time="",  # filled in when session END is reached
    )


# -------------------------------------------------------------------
# Main parser
# -------------------------------------------------------------------

def parse_jrn(filepath: str) -> Tuple[List[TransactionRecord], List[EventRecord]]:
    """Parse an ATM .jrn log file and return structured records.

    Parameters
    ----------
    filepath : str
        Absolute or relative path to the .jrn file.

    Returns
    -------
    transactions : list[TransactionRecord]
        One record per receipt block found in the file.
    events : list[EventRecord]
        One record per timestamped event line found inside any session.
    """
    transactions: List[TransactionRecord] = []
    events: List[EventRecord] = []

    # --- session state ---
    session_no = 0
    in_session = False
    session_start_time = ""
    pending_dispense_details = ""
    # indices into `transactions` that belong to the current session
    session_tx_indices: List[int] = []

    # --- receipt-block state ---
    in_receipt = False
    receipt_no = 0
    current_receipt: Dict[str, str] = {}
    error_lines: List[str] = []

    def flush_receipt():
        """Commit the current in-progress receipt to the transactions list."""
        nonlocal in_receipt, current_receipt, error_lines, receipt_no, pending_dispense_details
        if current_receipt:
            idx = len(transactions)
            transactions.append(
                _make_record(
                    current_receipt,
                    error_lines,
                    session_no,
                    receipt_no,
                    session_start_time,
                    pending_dispense_details,
                )
            )
            session_tx_indices.append(idx)
        in_receipt = False
        current_receipt = {}
        error_lines = []
        pending_dispense_details = ""

    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n").strip()
            if not line:
                continue

            # -- receipt separator (**********.) ---------------------------------
            if _SEP_RE.match(line):
                if in_receipt:
                    flush_receipt()
                receipt_no += 1
                in_receipt = True
                continue

            # -- timestamped event line ------------------------------------------
            ts_match = _TS_RE.match(line)
            if ts_match:
                timestamp = ts_match.group(1)
                rest = ts_match.group(2).strip()

                # If we were mid-receipt, the event line closes it
                if in_receipt:
                    flush_receipt()

                # TRANSACTION START
                if _TXN_START_RE.search(rest):
                    session_no += 1
                    receipt_no = 0
                    in_session = True
                    session_start_time = timestamp
                    pending_dispense_details = ""
                    session_tx_indices.clear()
                    events.append(EventRecord(session_no=session_no, timestamp=timestamp, event_text=rest))
                    continue

                # TRANSACTION END
                if _TXN_END_RE.search(rest):
                    # Stamp all transactions in this session with the end time
                    for idx in session_tx_indices:
                        transactions[idx].session_end_time = timestamp
                    in_session = False
                    events.append(EventRecord(session_no=session_no, timestamp=timestamp, event_text=rest))
                    continue

                # Regular event inside session
                if in_session:
                    dispense_match = _DISPENSE_RE.match(rest)
                    if dispense_match:
                        pending_dispense_details = _normalize_dispense_details(
                            dispense_match.group(1)
                        )
                    events.append(EventRecord(session_no=session_no, timestamp=timestamp, event_text=rest))
                continue

            # -- receipt field or error line ------------------------------------
            if in_receipt:
                matched = False
                for field_key, pattern in _FIELD_RE.items():
                    m = pattern.match(line)
                    if m:
                        current_receipt[field_key] = m.group(1).strip()
                        matched = True
                        break
                if not matched:
                    # Capture anything unexpected as an error note
                    error_lines.append(line)
                continue

            # All other lines outside receipts and sessions are ignored
            # (service commands, blank separators, etc.)

    # Final flush for any open receipt at end-of-file
    if in_receipt and current_receipt:
        flush_receipt()

    return transactions, events


def parse_ncr(filepath: str) -> Tuple[List[TransactionRecord], List[EventRecord]]:
    """Parse an NCR ATM log file and return structured records.

    Notes
    -----
    NCR logs are typically .txt and contain receipt blocks similar to JRN,
    but session markers differ and dispense details come from NOTES PRESENTED.
    """
    transactions: List[TransactionRecord] = []
    events: List[EventRecord] = []

    # --- session state ---
    session_no = 0
    in_session = False
    session_start_time = ""
    pending_dispense_details = ""
    session_tx_indices: List[int] = []

    # --- receipt-block state ---
    in_receipt = False
    receipt_no = 0
    current_receipt: Dict[str, str] = {}
    error_lines: List[str] = []

    def flush_receipt() -> None:
        nonlocal in_receipt, current_receipt, error_lines, pending_dispense_details
        if current_receipt:
            idx = len(transactions)
            transactions.append(
                _make_record(
                    current_receipt,
                    error_lines,
                    session_no,
                    receipt_no,
                    session_start_time,
                    pending_dispense_details,
                )
            )
            session_tx_indices.append(idx)
        in_receipt = False
        current_receipt = {}
        error_lines = []
        pending_dispense_details = ""

    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n").strip()
            if not line:
                continue

            # -- receipt separator (**********.) ---------------------------------
            if _SEP_RE.match(line):
                if in_receipt:
                    flush_receipt()
                receipt_no += 1
                in_receipt = True
                continue

            upper_line = line.upper()
            ts_match = _ANY_TIME_RE.search(line)
            timestamp = ts_match.group(1) if ts_match else ""

            if in_receipt:
                # Receipt lines can contain times (e.g. DATE-TIME value),
                # so parse known fields before deciding to flush.
                matched = False
                for field_key, pattern in _FIELD_RE.items():
                    m = pattern.match(line)
                    if m:
                        current_receipt[field_key] = m.group(1).strip()
                        matched = True
                        break
                if matched:
                    continue

                # Non-field line: if it looks like runtime/event text, close
                # the receipt and process the same line in event flow below.
                if (
                    ts_match
                    or _NCR_TXN_START_RE.search(upper_line)
                    or _NCR_TXN_END_RE.search(upper_line)
                    or _NCR_NOTES_PRESENTED_RE.search(upper_line)
                ):
                    flush_receipt()
                else:
                    error_lines.append(line)
                    continue

            # TRANSACTION START
            if _NCR_TXN_START_RE.search(upper_line):
                session_no += 1
                receipt_no = 0
                in_session = True
                if timestamp:
                    session_start_time = timestamp
                pending_dispense_details = ""
                session_tx_indices.clear()
                events.append(
                    EventRecord(
                        session_no=session_no,
                        timestamp=timestamp,
                        event_text="TRANSACTION START",
                    )
                )
                continue

            # TRANSACTION END
            if _NCR_TXN_END_RE.search(upper_line):
                if in_session:
                    for idx in session_tx_indices:
                        transactions[idx].session_end_time = timestamp
                events.append(
                    EventRecord(
                        session_no=session_no,
                        timestamp=timestamp,
                        event_text="TRANSACTION END",
                    )
                )
                in_session = False
                continue

            # NOTES PRESENTED -> dispense details
            if in_session:
                presented_match = _NCR_NOTES_PRESENTED_RE.search(line)
                if presented_match:
                    pending_dispense_details = _ncr_notes_to_dispense_details(
                        presented_match.group(1)
                    )

                if timestamp:
                    rest = line[ts_match.end():].strip() if ts_match else line
                    events.append(
                        EventRecord(
                            session_no=session_no,
                            timestamp=timestamp,
                            event_text=rest or line,
                        )
                    )
                continue

    if in_receipt and current_receipt:
        flush_receipt()

    return transactions, events


def detect_log_format(filepath: str) -> str:
    """Detect log format from extension/content.

    Returns one of: "jrn", "ncr".
    """
    ext = filepath.lower().rsplit(".", 1)[-1] if "." in filepath else ""
    if ext == "jrn":
        return "jrn"

    # Fast content sniffing for NCR markers.
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
            for _ in range(200):
                line = fh.readline()
                if not line:
                    break
                if "NOTES PRESENTED" in line or "$" in line and "IdleLoop" in line:
                    return "ncr"
    except OSError:
        pass

    return "jrn"


def parse_log(filepath: str) -> Tuple[List[TransactionRecord], List[EventRecord]]:
    """Parse any supported ATM log format."""
    fmt = detect_log_format(filepath)
    if fmt == "ncr":
        return parse_ncr(filepath)
    return parse_jrn(filepath)
