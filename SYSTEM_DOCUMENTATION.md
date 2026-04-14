# ATM Journal Reporting System

## 1. Purpose and Scope

This system reads ATM journal log files (`.jrn`) and produces:

1. Report files (`.xlsx` and `.csv`) for operations and reconciliation
2. Database records in SQLite for searchable history and analytics

The system supports:

1. Interactive file selection from the `logs` folder
2. Direct single-file processing from command line
3. Three output modes:
   - `both` (database + reports)
   - `db-only`
   - `report-only`


## 2. System Requirements

### 2.1 Software Requirements

1. Python 3.8 or higher
2. `openpyxl>=3.1.0` (for Excel generation)
3. Operating system: Windows (current deployment environment)

### 2.2 Python Dependencies

Install from project root:

```bash
pip install -r requirements.txt
```

Current required package:

1. `openpyxl>=3.1.0`

Note:

1. SQLite support is built into Python (`sqlite3`), so no extra DB package is required.


## 3. Project Structure

```text
intern-project3/
├── logs/                     <- JRN input files only
├── output/
│   └── YYYYMMDD/             <- CSV/XLSX report output only
├── runtime/
│   ├── db/
│   │   └── atm_reports.db    <- SQLite database
│   └── errors/
│       └── error_YYYYMMDD.jsonl <- structured error logs
├── src/
│   ├── parser.py             <- JRN parser
│   ├── report.py             <- CSV/XLSX report generator
│   ├── db.py                 <- DB schema and insert layer
│   └── models.py             <- data models
├── main.py                   <- program entry point
├── requirements.txt
└── SYSTEM_DOCUMENTATION.md
```

Insert Screenshot 1:

1. VS Code Explorer showing `logs`, `output`, `runtime/db`, and `runtime/errors`


## 4. How to Run the Program

### 4.1 Preparation

1. Open terminal in project root folder.
2. (Recommended) activate virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Copy target `.jrn` files into `logs/`.


### 4.2 Interactive Mode (Recommended for operations)

Run:

```bash
python main.py
```

What happens:

1. Program scans `logs/` for `.jrn` files.
2. Program displays numbered options.
3. User selects one file, multiple files, or `all`.
4. Program parses each selected file.
5. Program writes outputs based on selected mode (default `both`).

Insert Screenshot 2:

1. Interactive menu showing detected `.jrn` files and input options


### 4.3 Direct Mode (single file)

Run:

```bash
python main.py logs/00870087_20251115.jrn
```


### 4.4 Output Mode Options

Default mode is `both`.

1. Both outputs:

```bash
python main.py --output-mode both
```

2. Database only:

```bash
python main.py --output-mode db-only
```

3. Reports only:

```bash
python main.py --output-mode report-only
```

Optional database override file path:

```bash
python main.py --output-mode db-only --db-path runtime/db/custom_name.db
```


## 5. End-to-End Processing Flow

### 5.1 High-Level Pipeline

1. Read selected `.jrn` file
2. Parse into structured in-memory records:
   - transactions
   - events
3. If DB mode enabled:
   - compute file SHA-256 fingerprint
   - check if already processed successfully (idempotency)
   - insert log metadata and detail rows in one DB transaction
4. If report mode enabled:
   - generate Excel workbook (`Transactions`, `Events`, `Summary`)
   - generate CSV flat report
5. Print reconciliation summary in terminal


### 5.2 Idempotency and Reliability Behavior

1. Each file has SHA-256 hash computed before DB insert.
2. If same hash already exists with `SUCCESS`, DB insert is skipped.
3. DB writes are done per file with explicit transaction:
   - begin
   - insert parent (`log_files`) + children (`transactions`, `events`)
   - commit on success
   - rollback on error
4. Inserted row counts are validated against parsed row counts.

Insert Screenshot 3:

1. Terminal output showing `Writing DB ... skipped (already processed).`


## 6. How Logs Become Reports and DB Records

### 6.1 Parsing Layer

Parser reads each `.jrn` line and identifies:

1. Transaction session boundaries:
   - `-> TRANSACTION START`
   - `<- TRANSACTION END`
2. Receipt blocks marked by `**********.`
3. Timestamped events (`HH:MM:SS <event text>`)
4. Receipt fields:
   - `DATE-TIME`
   - `ATM ID/SEQ NO.`
   - `ISSUER NO.`
   - `CARD NUMBER`
   - `ACCOUNT NO.`
   - `TRANSACTION`
   - `AMT REQ.`
   - `AMT AUTH.`
   - `BNET TRACE NO.`
   - `LOGKEY`

Output objects:

1. `TransactionRecord` (one row per receipt block)
2. `EventRecord` (one row per event line)


### 6.2 Excel and CSV Report Generation

Report generator creates:

1. Excel file (`.xlsx`)
   - Sheet 1: `Transactions`
   - Sheet 2: `Events`
   - Sheet 3: `Summary` (counts and totals by transaction type)
2. CSV file (`.csv`)
   - Flat export of transaction records

Insert Screenshot 4:

1. `output/YYYYMMDD/` folder showing generated `.xlsx` and `.csv`

Insert Screenshot 5:

1. Opened Excel file showing three tabs: `Transactions`, `Events`, `Summary`


### 6.3 Database Storage

Default database file:

1. `runtime/db/atm_reports.db`

Main tables:

1. `log_files`
   - one row per processed source file
   - includes processing metadata and file hash
2. `transactions`
   - one row per parsed receipt block
3. `events`
   - one row per timestamped event line

Insert Screenshot 6:

1. DB Browser for SQLite view of tables `log_files`, `transactions`, `events`


## 7. What Is Inside a JRN File

`.jrn` files are ATM machine journal logs in plain text, containing chronological machine and transaction activity.

Typical content types:

1. Service/heartbeat lines (machine state)
2. Transaction start/end markers
3. Card and EMV handling events
4. PIN and authorization events
5. Receipt data fields (financial and reference data)
6. Operational or communication errors (for example NAK messages)

Important notes:

1. One session can contain multiple receipt blocks.
2. A session can also contain events without a valid receipt block.
3. Some lines are ignored by parser if not relevant to report fields.

Insert Screenshot 7:

1. A sample `.jrn` excerpt showing `TRANSACTION START`, `TRACK 2 DATA`, `PIN ENTERED`, receipt fields, and `TRANSACTION END`


## 8. Outputs and Where to Find Them

1. Input files:
   - `logs/*.jrn`
2. Report outputs:
   - `output/YYYYMMDD/<filename>.xlsx`
   - `output/YYYYMMDD/<filename>.csv`
3. Database:
   - `runtime/db/atm_reports.db`
4. Structured errors:
   - `runtime/errors/error_YYYYMMDD.jsonl`


## 9. Error Handling and Observability

### 9.1 Structured Error Logs

When failures happen, one JSON line is appended with:

1. UTC timestamp
2. source file
3. stage (`parse`, `db`, `report_excel`, `report_csv`, `db_init`)
4. mode
5. error type and message
6. traceback

### 9.2 End-of-Run Reconciliation Summary

Terminal prints:

1. files total, succeeded, failed, skipped
2. parsed transaction/event counts
3. inserted transaction/event counts
4. mismatch count

Insert Screenshot 8:

1. Final terminal summary block with reconciliation metrics


## 10. Testing and Verification

Run all tests:

```bash
python -m unittest discover -s tests -v
```

Current automated coverage includes:

1. Unit tests for DB schema initialization and insert mappings
2. Integration test (`parse -> insert -> query totals`)
3. Regression test for report generation (CSV/XLSX structure)

Insert Screenshot 9:

1. Terminal test result showing all tests passed (`OK`)


## 11. Quick Handover Checklist

Before turnover, confirm:

1. `pip install -r requirements.txt` completed
2. `python -m unittest discover -s tests -v` passes
3. At least one production `.jrn` file processed successfully
4. Files generated under `output/YYYYMMDD/`
5. Rows inserted into `runtime/db/atm_reports.db`
6. Supervisor has this document and sample screenshots attached
