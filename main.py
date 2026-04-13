import os
import re
import sys

from src.parser import parse_jrn
from src.report import generate_csv, generate_report

# ── Project paths ─────────────────────────────────────────────────────────────

_ROOT       = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR    = os.path.join(_ROOT, "logs")
OUTPUT_DIR  = os.path.join(_ROOT, "output")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_date(filename: str) -> str:
    """Pull the date string from a filename.

    Strategy (in order):
      1. 8-digit block that follows an underscore  →  '00870087_20251115' gives '20251115'
      2. Any 8-digit block that looks like a year   →  starts with '19' or '20'
      3. Fall back to today's date in YYYYMMDD format

    Example: '00870087_20251115.jrn'  →  '20251115'
    """
    base = os.path.splitext(os.path.basename(filename))[0]

    # Preferred: 8 digits immediately after an underscore
    m = re.search(r"_(\d{8})(?:_|$)", base)
    if not m:
        m = re.search(r"_(\d{8})", base)

    # Fallback: any 8-digit group that starts with a plausible year
    if not m:
        m = re.search(r"((?:19|20)\d{6})", base)

    if m:
        return m.group(1)

    from datetime import date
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


# ── Interactive file picker ───────────────────────────────────────────────────

def _pick_files() -> list:
    """Scan LOGS_DIR for .jrn files and let the user choose which to process.

    Returns a list of absolute file paths selected by the user.
    """
    os.makedirs(LOGS_DIR, exist_ok=True)

    jrn_files = sorted(
        f for f in os.listdir(LOGS_DIR) if f.lower().endswith(".jrn")
    )

    if not jrn_files:
        print(f"\n  No .jrn files found in:  {LOGS_DIR}")
        print("  Please copy your ATM journal log files into the 'logs/' folder")
        print("  and run the program again.\n")
        sys.exit(0)

    print("\n  +---------------------------------------------------------+")
    print("  |           ATM JRN Excel Reporter                       |")
    print("  +---------------------------------------------------------+")
    print(f"\n  Log files found in  logs/\n")

    for i, fname in enumerate(jrn_files, start=1):
        size_kb = os.path.getsize(os.path.join(LOGS_DIR, fname)) // 1024
        print(f"    [{i}]  {fname}  ({size_kb:,} KB)")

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
            return [os.path.join(LOGS_DIR, f) for f in jrn_files]

        try:
            indices = [int(x.strip()) for x in raw.split(",") if x.strip()]
            selected = []
            valid = True
            for idx in indices:
                if 1 <= idx <= len(jrn_files):
                    selected.append(os.path.join(LOGS_DIR, jrn_files[idx - 1]))
                else:
                    print(f"\n  [!] '{idx}' is out of range. "
                          f"Please enter numbers between 1 and {len(jrn_files)}.\n")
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

def _process_file(input_path: str) -> bool:
    """Parse one .jrn file and write both Excel and CSV reports.

    Returns True on success, False on error.
    """
    log_filename = os.path.basename(input_path)
    xlsx_path, csv_path = _build_output_paths(input_path)

    print(f"\n  ---------------------------------------------------------")
    print(f"  File   : {log_filename}")
    print(f"  Excel  : {os.path.relpath(xlsx_path, _ROOT)}")
    print(f"  CSV    : {os.path.relpath(csv_path,  _ROOT)}")
    print()

    # Parse
    print("  Parsing log file ...    ", end="", flush=True)
    try:
        transactions, events = parse_jrn(input_path)
    except Exception as exc:
        print("FAILED")
        print(f"  [ERROR] {exc}")
        return False
    print("done.")

    session_count = max((t.session_no for t in transactions), default=0)
    print(f"  Sessions        : {session_count}")
    print(f"  Receipts parsed : {len(transactions)}")
    print(f"  Events captured : {len(events)}")

    if not transactions:
        print("  [WARNING] No receipt blocks found in this log.")

    # Excel
    print("  Writing Excel   ...    ", end="", flush=True)
    try:
        generate_report(transactions, events, xlsx_path, log_filename)
    except Exception as exc:
        print("FAILED")
        print(f"  [ERROR] {exc}")
        return False
    print("done.")

    # CSV
    print("  Writing CSV     ...    ", end="", flush=True)
    try:
        generate_csv(transactions, csv_path)
    except Exception as exc:
        print("FAILED")
        print(f"  [ERROR] {exc}")
        return False
    print("done.")

    return True


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    # Direct mode: a file path was passed as argument
    if len(sys.argv) > 1:
        input_path = os.path.abspath(sys.argv[1])
        if not os.path.isfile(input_path):
            print(f"\n  [ERROR] File not found: {input_path}\n")
            sys.exit(1)
        files_to_process = [input_path]
    else:
        # Interactive mode: show picker
        files_to_process = _pick_files()

    # Process each selected file
    success_count = 0
    for path in files_to_process:
        if _process_file(path):
            success_count += 1

    total = len(files_to_process)
    print(f"\n  ---------------------------------------------------------")
    print(f"  Done.  {success_count}/{total} file(s) processed successfully.")
    print(f"  Reports are in:  output/\n")


if __name__ == "__main__":
    main()
