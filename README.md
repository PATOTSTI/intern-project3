# ATM JRN Excel Reporter

A Python tool that reads an ATM journal log file (`.jrn`) and generates a
detailed Excel report with three sheets: **Transactions**, **Events**, and a
**Summary** of totals per transaction type.

---

## Table of Contents

1. [Requirements](#1-requirements)
2. [Installation](#2-installation)
3. [Folder Structure](#3-folder-structure)
4. [How to Run](#4-how-to-run)
5. [Understanding the .jrn Log File](#5-understanding-the-jrn-log-file)
6. [Python Code Explained](#6-python-code-explained)
7. [Excel Report Output](#7-excel-report-output)
8. [Troubleshooting](#8-troubleshooting)

---

## 1. Requirements

| Requirement | Version |
|-------------|---------|
| Python      | 3.8 or higher |
| openpyxl    | 3.1.0 or higher |

---

## 2. Installation

**Step 1 – Make sure Python is installed.**

Open a terminal (Command Prompt or PowerShell) and run:

```
python --version
```

You should see something like `Python 3.8.x` or higher.  
If Python is not installed, download it from https://www.python.org/downloads/

---

**Step 2 – Install the required library.**

In your terminal, navigate to the project folder and run:

```
pip install openpyxl
```

That is the only external library needed.

---

## 3. Folder Structure

```
intern-project3/
├── logs/                       <- place your .jrn files here
│   └── 00870087_20251115.jrn
├── output/                     <- reports are saved here (created automatically)
│   └── 20251115/               <- date folder, extracted from the log filename
│       ├── 00870087_20251115.xlsx
│       └── 00870087_20251115.csv
├── runtime/                    <- runtime artifacts (non-report outputs)
│   ├── db/
│   │   └── atm_reports.db
│   └── errors/
│       └── error_YYYYMMDD.jsonl
├── main.py
├── requirements.txt
├── README.md
└── src/
    ├── models.py
    ├── parser.py
    └── report.py
```

- **`logs/`** — Copy all your `.jrn` files here before running.
- **`output/`** — Created automatically.  Inside it, a subfolder named after the date (e.g. `20251115`) is created for each log.  Each date folder contains one `.xlsx` and one `.csv` report only.
- **`runtime/db/`** — Default location of the SQLite database (`atm_reports.db`).
- **`runtime/errors/`** — Structured JSONL error logs.

---

## 4. How to Run

### Interactive mode (recommended)

Just run the program with no arguments:

```
python main.py
```

You will see a menu listing all `.jrn` files in the `logs/` folder:

```
  +---------------------------------------------------------+
  |           ATM JRN Excel Reporter                       |
  +---------------------------------------------------------+

  Log files found in  logs/

    [1]  00870087_20251115.jrn  (257 KB)
    [2]  00870087_20251116.jrn  (198 KB)

  Options:
    * Enter a number                   ->  process one file     e.g.  1
    * Enter numbers separated by comma ->  process several      e.g.  1,3
    * Type  all                        ->  process all files
    * Type  exit                       ->  quit

  Your choice:
```

Enter your choice and press Enter.  The reports are saved to `output/<date>/`.

---

### Direct mode (for scripting or quick single-file runs)

Pass the file path as an argument:

```
python main.py logs/00870087_20251115.jrn
```

The output is still placed in `output/<date>/` automatically.

### Runtime artifact paths

By default, runtime artifacts are written to fixed folders:

- Database: `runtime/db/atm_reports.db`
- Structured error logs: `runtime/errors/error_YYYYMMDD.jsonl`

If needed, you can still override the database file directly using `--db-path`.

---

### What you will see in the terminal

```
  ---------------------------------------------------------
  File   : 00870087_20251115.jrn
  Excel  : output\20251115\00870087_20251115.xlsx
  CSV    : output\20251115\00870087_20251115.csv

  Parsing log file ...    done.
  Sessions        : 246
  Receipts parsed : 342
  Events captured : 3814
  Writing Excel   ...    done.
  Writing CSV     ...    done.

  ---------------------------------------------------------
  Done.  1/1 file(s) processed successfully.
  Reports are in:  output/
```

---

## 4.1 Run Tests (Phase 5)

The project now includes automated test coverage for database and report flows.

Run all tests from the project root:

```
python -m unittest discover -s tests -v
```

Test suite coverage:

- Unit tests for schema initialization and DB insert field mappings
- Integration test for `parse_jrn -> insert -> query totals`
- Regression test for Excel/CSV report structure and row counts

---

## 5. Understanding the .jrn Log File

The `.jrn` file is a plain-text log automatically written by the ATM machine.
It records every action that happens at the machine in time order.

### 5.1 Line Types

Below is a description of every kind of line you will find in the file.

---

#### Heartbeat / Service Command

```
*685*00:01:59 GO IN SERVICE COMMAND
```

- Appears regularly every few minutes while the ATM is idle.
- The number between the asterisks (`685`) is an internal counter.
- `00:01:59` is the time of day (HH:MM:SS).
- **Not a transaction.** The reporter ignores these lines.

---

#### Transaction Start

```
00:03:07 -> TRANSACTION START
```

- Marks the beginning of a customer interaction.
- Everything between this line and `TRANSACTION END` belongs to one session.
- The timestamp (`00:03:07`) is saved as the **Session Start Time** in the report.

---

#### Track 2 Card Data

```
00:03:07 TRACK 2 DATA: 629110XXXXXX7479
```

- The card was inserted or tapped.
- The card number is **already masked** by the ATM (the middle digits are hidden and replaced with `XXXXXX`).
- Only the first 6 digits (bank issuer code) and last 4 digits are visible.

---

#### EMV Chip Detection

```
00:03:08 EMV CANDIDATES: 1
```

- The ATM detected 1 chip application on the card (EMV = chip standard).
- Normal value is `1`. Higher values are rare.

---

#### PIN Entered

```
00:03:14 PIN ENTERED
```

- The customer successfully keyed in their PIN.
- The actual PIN is never stored in the log.

---

#### Amount Entered

```
00:03:27 AMOUNT 500000 ENTERED
```

- The customer entered an amount.
- The number is in **centavo units** (no decimal point), so `500000` = **₱5,000.00**.
  - Divide by 100 to get the peso amount.
- This raw event value is captured in the **Events sheet**.  The peso amount with
  decimal is in the **Transactions sheet** under *Amt Requested*.

---

#### EMV Application Started

```
00:03:27 EMV AID A000000333010101 / 629110XXXXXX7479 STARTED
```

- The ATM started communication with the chip using a specific payment application.
- `A000000333010101` is the Application Identifier (AID) — different for each bank network.

---

#### Transaction Request / Reply

```
00:03:28 TRANSACTION REQUEST AA A   B
00:03:28 TRANSACTION REPLY NEXT 553 FUNCTION A531
```

- The ATM sent a request to the bank network and received a reply.
- The reply code (`553`, `FUNCTION A531`) is internal routing information.

---

#### TVR / TSI

```
00:03:28 TVR: 8000040000, TSI: 7000
```

- **TVR** (Terminal Verification Results) and **TSI** (Transaction Status Information) are EMV chip verification codes.
- These are technical codes used by the chip to confirm the transaction passed security checks.

---

#### Cash Request

```
00:03:35 CASH REQUEST: 000005
```

- The ATM cassette controller was asked to prepare bills.
- The number is a cassette code; the actual amount is decided by the bank reply.

---

#### Cash Dispensed

```
00:03:35 CASH 3:3,5;
```

- Internal bill-dispense instruction (cassette number : number of bills).
- Example: `3:3,5;` = cassette 3, dispense 3 bills of denomination 5 (₱500 × 3 = ₱1,500 per stack — actual meaning depends on ATM configuration).

---

#### Card Taken

```
00:03:40 CARD(629110XXXXXX7479) TAKEN
```

- The customer's card was ejected and the customer took it.

---

#### Cash Presented

```
00:03:43 CASH PRESENTED
```

- The cash was pushed out of the dispenser and is now visible to the customer.

---

#### Receipt Separator (`**********. `)

```
**********. 
```

- A line of asterisks followed by a dot.
- This marks the beginning of a **receipt block** — the printed slip data.
- Everything after this line (until the next event line) contains the transaction receipt fields.

---

#### Receipt Fields

After the separator line, the ATM writes the receipt in key: value format:

```
DATE-TIME        : 11/15/25-00:09:16
ATM ID/SEQ NO.   : 00870087/1329
ISSUER NO.       : 629110
CARD NUMBER      : XXXXXX7479    
ACCOUNT NO.      : TEST00120014800260032556  
TRANSACTION      : CASH WITHDRAWAL  
AMT REQ.      :       5,000.00
AMT AUTH.     :       5,015.00
BNET TRACE NO.: 054911
LOGKEY        : 651316427
```

| Field | Description |
|-------|-------------|
| `DATE-TIME` | Date and time from the **bank/host** system (often differs from ATM session times—see **Why session times and DATE-TIME can differ** below). Format: MM/DD/YY-HH:MM:SS |
| `ATM ID/SEQ NO.` | ATM machine identifier / sequential transaction counter for the day |
| `ISSUER NO.` | First 6 digits of the card — identifies the issuing bank |
| `CARD NUMBER` | Masked card number (middle digits hidden by ATM) |
| `ACCOUNT NO.` | Account number linked to the card.  May include a type suffix: `SA` = Savings, `CA` = Current/Checking, `XX` = unknown |
| `TRANSACTION` | Transaction type: `CASH WITHDRAWAL`, `BAL INQUIRY`, `FAST CASH`, `PIN CHANGE`, or `CHECKBOOK` |
| `AMT REQ.` | Amount the customer requested in pesos |
| `AMT AUTH.` | Amount the bank actually authorized (may include service fee) |
| `BNET TRACE NO.` | Bank network trace number — used to look up the transaction in bank records.  `000000` means no network authorization was issued (e.g. PIN CHANGE) |
| `LOGKEY` | ATM internal log key number |

---

### Why session times and `DATE-TIME` can differ (two clocks)

You may see **different times** for the same transaction—for example session start at `00:03:07`, session end at `00:03:55`, but `DATE-TIME` on the receipt at `11/15/25-00:09:16`. That is normal: the log uses **two independent time sources**.

| Time source | Where it appears | What it represents |
|-------------|------------------|--------------------|
| **ATM clock** | Timestamps on lines like `-> TRANSACTION START`, `PIN ENTERED`, `<- TRANSACTION END` | When each physical step happened **at the machine**, using the ATM’s own internal clock. These become **Session Start** and **Session End** in the report. |
| **Bank / host clock** | `DATE-TIME` in the receipt block | When the **bank’s system** recorded or stamped the transaction after the request traveled over the network. This is the usual **official** time for banking records and statements. |

Why they do not always match:

- **Network and processing delay** — The ATM sends the authorization request to the bank; the host validates it and may queue work. The receipt `DATE-TIME` reflects when the host finalized that step, which can be seconds or minutes after the ATM-side events.
- **Separate clocks** — The ATM and the bank server each maintain their own clock. If the ATM is not regularly synchronized (for example with NTP), **clock drift** can add several minutes of difference even on the same calendar day.

**What to use when:**

- Use **Session Start / End** (and the Events sheet) to reconstruct **what happened at the ATM and in what order** (e.g. how long before cash was taken).
- Use **`DATE-TIME`** from the receipt for **reconciliation with bank records**, audits, and anything that must align with the host’s transaction time.

---

#### Error Lines (inside a receipt block)

```
(NAK) COMMUNICATION ERROR
CURRENT ACCOUNT NOT FOUND
```

- These appear after the receipt fields when the transaction failed.
- `(NAK) COMMUNICATION ERROR` — the ATM received a negative acknowledgement from the bank network (communication problem).  The ATM usually retries.
- `CURRENT ACCOUNT NOT FOUND` — the account type (e.g. checking) was not found for that card.
- These are captured in the **Error / Note** column of the report.

---

#### Cash Taken

```
00:03:48 CASH TAKEN
```

- The customer took the dispensed cash.
- If this line is **absent** after `CASH PRESENTED`, the cash was not taken and should be retracted by the ATM.

---

#### Transaction End

```
00:03:55 <- TRANSACTION END
```

- The session is complete.  The timestamp is saved as **Session End Time**.

---

### 5.2 A Complete Transaction Example

```
00:03:07 -> TRANSACTION START          ← session opens
00:03:07 TRACK 2 DATA: 629110XXXXXX7479
00:03:08 EMV CANDIDATES: 1
00:03:14 PIN ENTERED
00:03:27 AMOUNT 500000 ENTERED         ← ₱5,000.00
00:03:27 EMV AID A000000333010101 / 629110XXXXXX7479 STARTED
00:03:28 TRANSACTION REQUEST AA A   B
00:03:28 TRANSACTION REPLY NEXT 553 FUNCTION A531
00:03:28 TVR: 8000040000, TSI: 7000
00:03:35 CASH REQUEST: 000005
00:03:35 CASH 3:3,5;
00:03:40 CARD(629110XXXXXX7479) TAKEN
00:03:43 CASH PRESENTED
**********. ← receipt block starts
DATE-TIME        : 11/15/25-00:09:16
ATM ID/SEQ NO.   : 00870087/1329
ISSUER NO.       : 629110
CARD NUMBER      : XXXXXX7479    
ACCOUNT NO.      : TEST00120014800260032556  
TRANSACTION      : CASH WITHDRAWAL  
AMT REQ.      :       5,000.00
AMT AUTH.     :       5,015.00
BNET TRACE NO.: 054911
LOGKEY        : 651316427
00:03:48 CASH TAKEN                    ← customer took cash
00:03:55 <- TRANSACTION END            ← session closes
```

---

### 5.3 Transaction Types

| Type | Description |
|------|-------------|
| `CASH WITHDRAWAL` | Customer withdrew a manually entered amount |
| `FAST CASH` | Customer withdrew a pre-set quick amount |
| `BAL INQUIRY` | Customer checked their account balance |
| `PIN CHANGE` | Customer changed their ATM PIN |
| `CHECKBOOK` | Customer requested a checkbook (passbook update or similar) |

---

## 6. Python Code Explained

The project is organized into four files:

```
intern-project3/
├── main.py          ← entry point, handles CLI arguments
├── requirements.txt ← library dependencies
└── src/
    ├── models.py    ← data containers (classes)
    ├── parser.py    ← reads the .jrn file and extracts records
    └── report.py    ← writes the Excel workbook
```

---

### `src/models.py` — Data Containers

Defines two simple data classes that hold the parsed information.

**`TransactionRecord`**  
Holds all the data from one receipt block.

| Attribute | What it stores |
|-----------|----------------|
| `session_no` | Which session (START/END pair) this receipt is from |
| `receipt_no` | Order of this receipt within its session (1, 2, 3 …) |
| `date_time` | Date and time from the receipt |
| `atm_id` | ATM machine ID |
| `seq_no` | Transaction sequence number |
| `issuer_no` | Card issuer bank code |
| `card_number` | Masked card number |
| `account_no` | Account number with optional type suffix |
| `transaction_type` | Type of transaction |
| `amt_requested` | Amount in pesos (float) or None if absent |
| `amt_authorized` | Authorized amount in pesos (float) or None if absent |
| `bnet_trace_no` | Bank network trace number |
| `logkey` | ATM log key |
| `error_note` | Any error messages found inside the receipt block |
| `session_start_time` | Time the session started |
| `session_end_time` | Time the session ended |

**`EventRecord`**  
Holds one timestamped action line.

| Attribute | What it stores |
|-----------|----------------|
| `session_no` | Which session this event belongs to |
| `timestamp` | HH:MM:SS from the log line |
| `event_text` | The rest of the line after the timestamp |

---

### `src/parser.py` — Log File Reader

The main function is `parse_jrn(filepath)`.

**How it works step by step:**

1. Opens the `.jrn` file and reads it line by line.
2. Each line is cleaned (whitespace stripped).
3. The function checks the line against several patterns in this order:

   | Pattern matched | Action |
   |-----------------|--------|
   | `**********. ` (receipt separator) | Start a new receipt block; save the previous one if any |
   | `HH:MM:SS -> TRANSACTION START` | Open a new session, increment session counter |
   | `HH:MM:SS <- TRANSACTION END` | Close the session; save end time to all receipts in that session |
   | Any `HH:MM:SS ...` line | Record an event; if inside a receipt block, close and save it first |
   | `FIELDNAME : VALUE` line (inside receipt) | Store the field in a temporary dictionary |
   | Anything else (inside receipt) | Treat as an error/note line |

4. At the end of the file, any open receipt block is saved.
5. Returns two lists: `transactions` and `events`.

**Key helper functions:**

| Function | What it does |
|----------|-------------|
| `_parse_amount(raw)` | Removes commas, converts `"5,000.00"` to float `5000.0`.  Returns `None` for empty/invalid values. |
| `_parse_atm_seq(raw)` | Splits `"00870087/1329"` into ATM ID `"00870087"` and seq no `"1329"`. |
| `_make_record(...)` | Assembles a `TransactionRecord` from the collected fields dictionary. |
| `flush_receipt()` | Inner function that saves the in-progress receipt to the results list and resets state. |

---

### `src/report.py` — Excel Writer

Two public functions are exposed: `generate_report()` (Excel) and `generate_csv()` (CSV).

**What it creates:**

| Sheet | Content |
|-------|---------|
| `Transactions` | One row per receipt block; 16 columns of parsed fields |
| `Events` | One row per event line; 3 columns (Session No., Timestamp, Event) |
| `Summary` | Count and total amounts grouped by transaction type |

**Key helper functions:**

| Function | What it does |
|----------|-------------|
| `generate_report(transactions, events, path, filename)` | Builds a 3-sheet `.xlsx` workbook (Transactions, Events, Summary) and saves it. |
| `generate_csv(transactions, path)` | Writes the Transactions list as a flat `.csv` file (UTF-8 with BOM for Excel compatibility). |
| `_write_title(ws, title, span)` | Writes a bold, merged title row at the top of a sheet. |
| `_style_header_row(ws, row_num)` | Applies dark-blue background and white bold font to the header row. |
| `_apply_column_widths(ws, col_specs)` | Sets column widths based on the column definition list. |
| `_build_transactions(ws, ...)` | Fills the Transactions sheet with all receipt records. |
| `_build_events(ws, events)` | Fills the Events sheet with all event lines. |
| `_build_summary(ws, transactions)` | Groups transactions by type and writes counts/totals. |

---

### `main.py` — Entry Point

Handles command-line arguments and coordinates the two main steps.

**Flow:**
```
main.py
  │
  ├─► if no argument given: show interactive file picker (scans logs/ folder)
  ├─► if argument given: use that file directly
  ├─► for each selected file:
  │     ├─► call parse_jrn()          ->  get transactions + events
  │     ├─► call generate_report()    ->  save .xlsx to output/<date>/
  │     └─► call generate_csv()       ->  save .csv  to output/<date>/
  └─► print summary of results
```

---

## 7. Excel Report Output

### Sheet 1 — Transactions

| Column | Description |
|--------|-------------|
| Session No. | The session counter (each START/END pair is one session) |
| Receipt No. | Which receipt this is within the session (1 = first) |
| Date / Time | From the receipt header |
| ATM ID | ATM machine identifier |
| Seq No. | Daily transaction counter |
| Issuer No. | Card issuer bank code |
| Card Number | Masked card number as shown in log |
| Account No. | Account number (may include type suffix SA/CA/XX) |
| Transaction Type | CASH WITHDRAWAL, BAL INQUIRY, etc. |
| Amt Requested | Customer-requested amount in pesos |
| Amt Authorized | Bank-authorized amount in pesos |
| BNET Trace No. | Bank network trace reference |
| Log Key | ATM internal log key |
| Error / Note | Error messages from the receipt block, if any |
| Session Start | Time the transaction session started |
| Session End | Time the transaction session ended |

### Sheet 2 — Events

Each row is one timestamped line from inside a session.

| Column | Description |
|--------|-------------|
| Session No. | Links back to the Transactions sheet |
| Timestamp | HH:MM:SS |
| Event | Full text of the action |

### Sheet 3 — Summary

One row per transaction type with total count and total amounts.

---

## 8. Troubleshooting

| Problem | Likely Cause | Solution |
|---------|-------------|----------|
| `ModuleNotFoundError: No module named 'openpyxl'` | Library not installed | Run `pip install openpyxl` |
| `[ERROR] File not found: ...` | Wrong path in direct mode | Check the path or use interactive mode instead |
| `No .jrn files found in: logs/` | The `logs/` folder is empty | Copy your `.jrn` log files into the `logs/` folder and run again |
| `Receipts parsed: 0` | Log file format is different | Open the `.jrn` file in a text editor and check if receipt separator lines (`**********. `) are present |
| Excel or CSV file won't write | Output file is open in Excel | Close the file in Excel and run the program again |
| Amounts show `None` in Excel | That receipt had no AMT fields | Normal for some BAL INQUIRY records — the ATM omits them when no amount is involved |
| Many `(NAK) COMMUNICATION ERROR` records | Network issues on that day | Normal; the ATM retried and the successful attempt appears as a separate receipt in the same session |
