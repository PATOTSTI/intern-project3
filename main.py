import os
import re
import sys
import json
import traceback
from datetime import datetime, timezone

import argparse
from src.db import (
    compute_file_sha256,
    connect,
    init_schema,
    is_file_processed_successfully,
    insert_events,
    insert_log_file,
    insert_transactions,
)
from src.parser import detect_log_format, parse_log
from src.report import generate_csv, generate_report

# ── Project paths ─────────────────────────────────────────────────────────────

_ROOT       = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR    = os.path.join(_ROOT, "logs")
OUTPUT_DIR  = os.path.join(_ROOT, "output")
RUNTIME_DIR = os.path.join(_ROOT, "runtime")
ERROR_LOGS_DIR = os.path.join(RUNTIME_DIR, "errors")
DB_DIR = os.path.join(RUNTIME_DIR, "db")
DEFAULT_DB_PATH = os.path.join(DB_DIR, "atm_reports.db")
INGEST_VERSION = "2.0"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    """Parse CLI arguments.

    Modes:
      - both       : write DB + write reports (default)
      - db-only    : write DB only
      - report-only: write Excel/CSV only
    """
    parser = argparse.ArgumentParser(
        description="Parse ATM logs (.jrn and NCR .txt) and generate outputs."
    )
    parser.add_argument(
        "input_path",
        nargs="?",
        help="Optional direct path to one supported ATM log file.",
    )
    parser.add_argument(
        "--output-mode",
        choices=("both", "db-only", "report-only"),
        default="both",
        help="Choose output targets: both, db-only, or report-only.",
    )
    parser.add_argument(
        "--db-path",
        default="",
        help="Optional SQLite file path (used when output mode includes DB).",
    )
    return parser.parse_args()


def _resolve_path(path_value: str) -> str:
    """Resolve to absolute path, using project root for relative paths."""
    if os.path.isabs(path_value):
        return path_value
    return os.path.join(_ROOT, path_value)


def _resolve_db_path(args: argparse.Namespace) -> str:
    """Resolve the effective SQLite file path from CLI flags."""
    if args.db_path:
        return _resolve_path(args.db_path)
    return DEFAULT_DB_PATH


def _extract_date(filename: str) -> str:
    """Pull the date string from a filename.

    Strategy (in order):
      1. Any underscore-delimited token in YYYYMMDD format.
      2. Any underscore-delimited token in DDMMYYYY format (converted to YYYYMMDD).
      3. Any 8-digit block in the filename that matches YYYYMMDD.
      4. Any 8-digit block in the filename that matches DDMMYYYY (converted).
      5. Fall back to today's date in YYYYMMDD format.

    Example: '00870087_20251115.jrn'  →  '20251115'
    Example: 'NCR_05470547_15112025.txt'  →  '20251115'
    """
    from datetime import date

    def _is_valid_ymd(token: str) -> bool:
        if len(token) != 8 or not token.isdigit():
            return False
        year = int(token[:4])
        month = int(token[4:6])
        day = int(token[6:8])
        if year < 1900 or year > 2100:
            return False
        try:
            date(year, month, day)
        except ValueError:
            return False
        return True

    def _dmy_to_ymd(token: str) -> str:
        if len(token) != 8 or not token.isdigit():
            return ""
        day = int(token[:2])
        month = int(token[2:4])
        year = int(token[4:8])
        if year < 1900 or year > 2100:
            return ""
        try:
            date(year, month, day)
        except ValueError:
            return ""
        return f"{year:04d}{month:02d}{day:02d}"

    base = os.path.splitext(os.path.basename(filename))[0]

    # 1-2) First pass: underscore-delimited tokens are least ambiguous.
    tokens = [t for t in base.split("_") if t]
    for token in tokens:
        if _is_valid_ymd(token):
            return token
    for token in tokens:
        converted = _dmy_to_ymd(token)
        if converted:
            return converted

    # 3-4) Fallback: any 8-digit block in the filename.
    for m in re.finditer(r"(\d{8})", base):
        candidate = m.group(1)
        if _is_valid_ymd(candidate):
            return candidate
    for m in re.finditer(r"(\d{8})", base):
        candidate = m.group(1)
        converted = _dmy_to_ymd(candidate)
        if converted:
            return converted

    return date.today().strftime("%Y%m%d")


def _build_output_paths(input_path: str):
    """Return (xlsx_path, csv_path) inside output/<date>/."""
    date_str  = _extract_date(input_path)
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    out_dir   = os.path.join(OUTPUT_DIR, date_str)
    os.makedirs(out_dir, exist_ok=True)
    return (
        os.path.join(out_dir, base_name + ".xlsx"),
        os.path.join(out_dir, base_name + ".csv"),
    )


def _write_error_log(
    *,
    file_name: str,
    source_path: str,
    stage: str,
    output_mode: str,
    exc: Exception,
    error_logs_dir: str,
) -> None:
    """Append a structured error entry to runtime/errors/error_YYYYMMDD.jsonl."""
    try:
        os.makedirs(error_logs_dir, exist_ok=True)
        log_path = os.path.join(
            error_logs_dir,
            f"error_{datetime.now(timezone.utc).strftime('%Y%m%d')}.jsonl",
        )
        payload = {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "file_name": file_name,
            "source_path": source_path,
            "stage": stage,
            "output_mode": output_mode,
            "error_type": type(exc).__name__,
            "error_message": str(exc),
            "traceback": traceback.format_exc(),
        }
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=True) + "\n")
    except Exception:
        # Logging should never stop the main processing flow.
        pass


# ── Interactive file picker ───────────────────────────────────────────────────

def _pick_files() -> list:
    """Scan LOGS_DIR for supported log files and let user choose.

    Returns a list of absolute file paths selected by the user.
    """
    os.makedirs(LOGS_DIR, exist_ok=True)

    log_files = sorted(
        f
        for f in os.listdir(LOGS_DIR)
        if f.lower().endswith((".jrn", ".txt"))
    )

    if not log_files:
        print(f"\n  No supported log files found in:  {LOGS_DIR}")
        print("  Supported extensions: .jrn, .txt")
        print("  and run the program again.\n")
        sys.exit(0)

    print("\n  +---------------------------------------------------------+")
    print("  |         ATM Log Reporter (.jrn + NCR .txt)            |")
    print("  +---------------------------------------------------------+")
    print(f"\n  Log files found in  logs/\n")

    for i, fname in enumerate(log_files, start=1):
        size_kb = os.path.getsize(os.path.join(LOGS_DIR, fname)) // 1024
        fmt = "NCR" if detect_log_format(os.path.join(LOGS_DIR, fname)) == "ncr" else "JRN"
        print(f"    [{i}]  {fname}  ({size_kb:,} KB)  [{fmt}]")

    print()
    print("  Options:")
    print("    * Enter a number                   ->  process one file     e.g.  1")
    print("    * Enter numbers separated by comma ->  process several      e.g.  1,3")
    print("    * Type  all                        ->  process all files")
    print("    * Type  exit                       ->  quit\n")

    while True:
        raw = input("  Your choice: ").strip().lower()

        if raw in ("exit", "q", "quit"):
            print("\n  Goodbye.\n")
            sys.exit(0)

        if raw in ("all", "a"):
            return [os.path.join(LOGS_DIR, f) for f in log_files]

        try:
            indices = [int(x.strip()) for x in raw.split(",") if x.strip()]
            selected = []
            valid = True
            for idx in indices:
                if 1 <= idx <= len(log_files):
                    selected.append(os.path.join(LOGS_DIR, log_files[idx - 1]))
                else:
                    print(f"\n  [!] '{idx}' is out of range. "
                          f"Please enter numbers between 1 and {len(log_files)}.\n")
                    valid = False
                    break
            if valid and selected:
                # Remove duplicates while keeping order
                seen = set()
                unique = []
                for p in selected:
                    if p not in seen:
                        seen.add(p)
                        unique.append(p)
                return unique
        except ValueError:
            pass

        print("  [!] Invalid input — please try again.\n")


# ── Single-file pipeline ──────────────────────────────────────────────────────

def _process_file(input_path: str, output_mode: str, error_logs_dir: str, conn=None) -> dict:
    """Parse one supported ATM log and generate selected outputs.

    Returns a per-file reconciliation dictionary.
    """
    log_filename = os.path.basename(input_path)
    reports_enabled = output_mode in ("both", "report-only")
    db_enabled = output_mode in ("both", "db-only")

    result = {
        "file": log_filename,
        "success": False,
        "db_skipped": False,
        "parsed_tx": 0,
        "parsed_evt": 0,
        "inserted_tx": 0,
        "inserted_evt": 0,
    }

    xlsx_path, csv_path = _build_output_paths(input_path) if reports_enabled else ("", "")
    log_format = detect_log_format(input_path)

    print(f"\n  ---------------------------------------------------------")
    print(f"  File   : {log_filename}")
    print(f"  Format : {log_format.upper()}")
    if reports_enabled:
        print(f"  Excel  : {os.path.relpath(xlsx_path, _ROOT)}")
        print(f"  CSV    : {os.path.relpath(csv_path,  _ROOT)}")
    if db_enabled:
        print("  DB     : enabled")
    print()

    # Parse
    print("  Parsing log file ...    ", end="", flush=True)
    try:
        transactions, events = parse_log(input_path)
    except Exception as exc:
        print("FAILED")
        print(f"  [ERROR] {exc}")
        _write_error_log(
            file_name=log_filename,
            source_path=input_path,
            stage="parse",
            output_mode=output_mode,
            exc=exc,
            error_logs_dir=error_logs_dir,
        )
        return result
    print("done.")

    # Stamp each transaction with its originating source filename.
    for tx in transactions:
        tx.source_file = log_filename

    result["parsed_tx"] = len(transactions)
    result["parsed_evt"] = len(events)

    session_count = max((t.session_no for t in transactions), default=0)
    print(f"  Sessions        : {session_count}")
    print(f"  Receipts parsed : {len(transactions)}")
    print(f"  Events captured : {len(events)}")

    if not transactions:
        print("  [WARNING] No receipt blocks found in this log.")

    # Database
    if db_enabled:
        print("  Writing DB      ...    ", end="", flush=True)
        try:
            if conn is None:
                raise RuntimeError("DB connection is not initialized.")

            file_hash = compute_file_sha256(input_path)

            # Transaction boundary for this file's DB write operations.
            conn.execute("BEGIN")

            if is_file_processed_successfully(conn, file_hash):
                conn.rollback()
                result["db_skipped"] = True
                print("skipped (already processed).")
            else:
                log_file_id = insert_log_file(
                    conn=conn,
                    file_name=log_filename,
                    source_path=input_path,
                    file_date=_extract_date(input_path),
                    source_format=log_format.upper(),
                    atm_vendor=log_format.upper(),
                    status="SUCCESS",
                    ingest_version=INGEST_VERSION,
                    file_hash=file_hash,
                )
                tx_count = insert_transactions(conn, log_file_id, transactions)
                evt_count = insert_events(conn, log_file_id, events)

                if tx_count != len(transactions):
                    raise RuntimeError(
                        "Transaction insert mismatch: "
                        f"parsed={len(transactions)} inserted={tx_count}"
                    )
                if evt_count != len(events):
                    raise RuntimeError(
                        "Event insert mismatch: "
                        f"parsed={len(events)} inserted={evt_count}"
                    )

                result["inserted_tx"] = tx_count
                result["inserted_evt"] = evt_count
                conn.commit()
                print(f"done. ({tx_count} tx, {evt_count} evt)")
        except Exception as exc:
            if conn is not None:
                conn.rollback()
            print("FAILED")
            print(f"  [ERROR] {exc}")
            _write_error_log(
                file_name=log_filename,
                source_path=input_path,
                stage="db",
                output_mode=output_mode,
                exc=exc,
                error_logs_dir=error_logs_dir,
            )
            return result

    # Excel and CSV
    if reports_enabled:
        print("  Writing Excel   ...    ", end="", flush=True)
        try:
            generate_report(transactions, events, xlsx_path, log_filename)
        except Exception as exc:
            print("FAILED")
            print(f"  [ERROR] {exc}")
            _write_error_log(
                file_name=log_filename,
                source_path=input_path,
                stage="report_excel",
                output_mode=output_mode,
                exc=exc,
                error_logs_dir=error_logs_dir,
            )
            return result
        print("done.")

        print("  Writing CSV     ...    ", end="", flush=True)
        try:
            generate_csv(transactions, csv_path)
        except Exception as exc:
            print("FAILED")
            print(f"  [ERROR] {exc}")
            _write_error_log(
                file_name=log_filename,
                source_path=input_path,
                stage="report_csv",
                output_mode=output_mode,
                exc=exc,
                error_logs_dir=error_logs_dir,
            )
            return result
        print("done.")

    result["success"] = True
    return result


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    args = _parse_args()
    error_logs_dir = ERROR_LOGS_DIR
    db_path = _resolve_db_path(args)

    # Direct mode: a file path was passed as argument
    if args.input_path:
        input_path = os.path.abspath(args.input_path)
        if not os.path.isfile(input_path):
            print(f"\n  [ERROR] File not found: {input_path}\n")
            sys.exit(1)
        files_to_process = [input_path]
    else:
        # Interactive mode: show picker
        files_to_process = _pick_files()

    db_enabled = args.output_mode in ("both", "db-only")
    conn = None
    if db_enabled:
        try:
            conn = connect(db_path)
            init_schema(conn)
            conn.commit()
        except Exception as exc:
            _write_error_log(
                file_name="",
                source_path=db_path,
                stage="db_init",
                output_mode=args.output_mode,
                exc=exc,
                error_logs_dir=error_logs_dir,
            )
            print(f"\n  [ERROR] Failed to initialize database: {exc}\n")
            sys.exit(1)

    # Process each selected file
    success_count = 0
    total_parsed_tx = 0
    total_parsed_evt = 0
    total_inserted_tx = 0
    total_inserted_evt = 0
    skipped_count = 0
    failed_count = 0
    mismatched_files = 0

    try:
        for path in files_to_process:
            file_result = _process_file(path, args.output_mode, error_logs_dir, conn)

            total_parsed_tx += file_result["parsed_tx"]
            total_parsed_evt += file_result["parsed_evt"]
            total_inserted_tx += file_result["inserted_tx"]
            total_inserted_evt += file_result["inserted_evt"]
            skipped_count += 1 if file_result["db_skipped"] else 0

            if file_result["inserted_tx"] not in (0, file_result["parsed_tx"]):
                mismatched_files += 1
            if file_result["inserted_evt"] not in (0, file_result["parsed_evt"]):
                mismatched_files += 1

            if file_result["success"]:
                success_count += 1
            else:
                failed_count += 1
    finally:
        if conn is not None:
            conn.close()

    total = len(files_to_process)
    print(f"\n  ---------------------------------------------------------")
    print(f"  Done.  {success_count}/{total} file(s) processed successfully.")
    if args.output_mode in ("both", "report-only"):
        print(f"  Reports are in:  output/")
    if args.output_mode in ("both", "db-only"):
        db_display = os.path.relpath(db_path, _ROOT)
        print(f"  Database is at:  {db_display}")

    print("  Reconciliation summary:")
    print(f"    Files total           : {total}")
    print(f"    Files succeeded       : {success_count}")
    print(f"    Files failed          : {failed_count}")
    print(f"    Files skipped (DB)    : {skipped_count}")
    print(f"    Parsed transactions   : {total_parsed_tx}")
    print(f"    Parsed events         : {total_parsed_evt}")
    print(f"    Inserted transactions : {total_inserted_tx}")
    print(f"    Inserted events       : {total_inserted_evt}")
    print(f"    Count mismatches      : {mismatched_files}")
    print()


if __name__ == "__main__":
    main()
