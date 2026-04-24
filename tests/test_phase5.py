import csv
import os
import sqlite3
import tempfile
import unittest

import openpyxl

from src.db import connect, init_schema, insert_events, insert_log_file, insert_transactions
from src.models import EventRecord, TransactionRecord
from src.parser import detect_log_format, parse_jrn, parse_log
from src.report import generate_csv, generate_report


class TestDbUnit(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("PRAGMA foreign_keys = ON")
        init_schema(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_init_schema_creates_required_tables(self):
        cur = self.conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type='table' AND name IN ('log_files', 'transactions', 'events')
            ORDER BY name
            """
        )
        names = [r[0] for r in cur.fetchall()]
        self.assertEqual(names, ["events", "log_files", "transactions"])

    def test_insert_mappings_persist_expected_values(self):
        log_id = insert_log_file(
            self.conn,
            file_name="sample.jrn",
            source_path="logs/sample.jrn",
            file_date="20251115",
            source_format="JRN",
            atm_vendor="JRN",
            status="SUCCESS",
            parser_version="1.0",
            ingest_version="2.0",
            file_hash="abc123",
        )

        tx = TransactionRecord(
            session_no=1,
            receipt_no=1,
            source_file="sample.jrn",
            date_time="2025/11/15 00:01:02",
            atm_id="ATM001",
            seq_no="0001",
            issuer_no="123",
            card_number="629110XXXXXX7479",
            account_no="000111222",
            transaction_type="WITHDRAWAL",
            amt_requested=5000.0,
            amt_authorized=5000.0,
            bnet_trace_no="998877",
            logkey="LOG123",
            dispense_details="3:3,5;",
            error_note="",
            session_start_time="00:01:00",
            session_end_time="00:01:20",
        )
        evt = EventRecord(session_no=1, timestamp="00:01:05", event_text="PIN ENTERED")

        tx_count = insert_transactions(self.conn, log_id, [tx])
        evt_count = insert_events(self.conn, log_id, [evt])
        self.conn.commit()

        self.assertEqual(tx_count, 1)
        self.assertEqual(evt_count, 1)

        tx_row = self.conn.execute(
            """
            SELECT session_no, receipt_no, source_file, transaction_type, amt_requested, amt_authorized, logkey, dispense_details
            FROM transactions
            WHERE log_file_id = ?
            """,
            (log_id,),
        ).fetchone()
        self.assertEqual(tx_row, (1, 1, "sample.jrn", "WITHDRAWAL", 5000.0, 5000.0, "LOG123", "3:3,5;"))

        evt_row = self.conn.execute(
            """
            SELECT session_no, timestamp, event_text
            FROM events
            WHERE log_file_id = ?
            """,
            (log_id,),
        ).fetchone()
        self.assertEqual(evt_row, (1, "00:01:05", "PIN ENTERED"))

        lf_row = self.conn.execute(
            """
            SELECT file_name, file_date, source_format, atm_vendor, ingest_version
            FROM log_files
            WHERE id = ?
            """,
            (log_id,),
        ).fetchone()
        self.assertEqual(lf_row, ("sample.jrn", "20251115", "JRN", "JRN", "2.0"))


class TestIntegrationParseInsert(unittest.TestCase):
    def test_parse_insert_and_query_totals(self):
        sample_jrn = """00:03:07 -> TRANSACTION START
    00:03:10 CASH 3:3,1;2:2,2;
**********.
DATE-TIME : 2025/11/15 00:03:09
ATM ID/SEQ NO. : ATM001/0001
ISSUER NO. : 123
CARD NUMBER : 629110XXXXXX7479
ACCOUNT NO. : 000111222
TRANSACTION : WITHDRAWAL
AMT REQ. : 5,000.00
AMT AUTH. : 5,000.00
BNET TRACE NO. : 998877
LOGKEY : LOG-A
00:03:14 PIN ENTERED
00:03:20 <- TRANSACTION END
00:05:07 -> TRANSACTION START
**********.
DATE-TIME : 2025/11/15 00:05:09
ATM ID/SEQ NO. : ATM001/0002
ISSUER NO. : 123
CARD NUMBER : 629110XXXXXX1111
ACCOUNT NO. : 000999888
TRANSACTION : BAL INQUIRY
AMT REQ. : 0.00
AMT AUTH. : 0.00
BNET TRACE NO. : 112233
LOGKEY : LOG-B
00:05:12 PIN ENTERED
00:05:18 <- TRANSACTION END
"""

        with tempfile.TemporaryDirectory() as td:
            jrn_path = os.path.join(td, "sample.jrn")
            db_path = os.path.join(td, "sample.db")

            with open(jrn_path, "w", encoding="utf-8") as fh:
                fh.write(sample_jrn)

            transactions, events = parse_jrn(jrn_path)
            self.assertEqual(len(transactions), 2)
            self.assertEqual(len(events), 7)
            self.assertEqual(transactions[0].dispense_details, "2:2,2; 3:3,1;")
            self.assertEqual(transactions[1].dispense_details, "")

            conn = connect(db_path)
            try:
                init_schema(conn)
                log_id = insert_log_file(
                    conn,
                    file_name="sample.jrn",
                    source_path=jrn_path,
                    file_date="20251115",
                    status="SUCCESS",
                    parser_version="1.0",
                    file_hash="integration-hash",
                )
                insert_transactions(conn, log_id, transactions)
                insert_events(conn, log_id, events)
                conn.commit()

                tx_total = conn.execute(
                    "SELECT COUNT(*) FROM transactions WHERE log_file_id = ?",
                    (log_id,),
                ).fetchone()[0]
                evt_total = conn.execute(
                    "SELECT COUNT(*) FROM events WHERE log_file_id = ?",
                    (log_id,),
                ).fetchone()[0]
                auth_total = conn.execute(
                    "SELECT COALESCE(SUM(amt_authorized), 0) FROM transactions WHERE log_file_id = ?",
                    (log_id,),
                ).fetchone()[0]

                self.assertEqual(tx_total, 2)
                self.assertEqual(evt_total, 7)
                self.assertAlmostEqual(auth_total, 5000.0)
            finally:
                conn.close()


class TestNcrParsing(unittest.TestCase):
    def test_parse_ncr_txt_extracts_receipt_and_dispense(self):
        sample_ncr = """[020t*603*11/15/2025*00:01*
     *TRANSACTION START*
[020t 00:00:05 PIN ENTERED
[020t 00:00:06 NOTES PRESENTED 1,0,1,0
**********.
DATE-TIME        : 11/15/25-00:05:35
ATM ID/SEQ NO.   : 05470547/8675
ISSUER NO.       : 460186
CARD NUMBER      : 0006864013
ACCOUNT NO.      : 164601860006864013
TRANSACTION      : CASH WITHDRAWAL
AMT REQ.      :       1,500.00
AMT AUTH.     :       1,515.00
BNET TRACE NO.: 054884
LOGKEY        : 651316233
[020t 00:00:14 TRANSACTION END
"""

        with tempfile.TemporaryDirectory() as td:
            ncr_path = os.path.join(td, "sample_ncr.txt")
            with open(ncr_path, "w", encoding="utf-8") as fh:
                fh.write(sample_ncr)

            self.assertEqual(detect_log_format(ncr_path), "ncr")
            transactions, events = parse_log(ncr_path)

            self.assertEqual(len(transactions), 1)
            self.assertGreaterEqual(len(events), 2)
            self.assertEqual(transactions[0].dispense_details, "1:1,1; 3:3,1;")
            self.assertEqual(transactions[0].session_end_time, "00:00:14")


class TestReportRegression(unittest.TestCase):
    def test_excel_csv_outputs_remain_consistent(self):
        transactions = [
            TransactionRecord(
                session_no=1,
                receipt_no=1,
                source_file="sample.jrn",
                date_time="2025/11/15 00:03:09",
                atm_id="ATM001",
                seq_no="0001",
                issuer_no="123",
                card_number="629110XXXXXX7479",
                account_no="000111222",
                transaction_type="WITHDRAWAL",
                amt_requested=5000.0,
                amt_authorized=5000.0,
                bnet_trace_no="998877",
                logkey="LOG-A",
                dispense_details="3:3,5;",
                error_note="",
                session_start_time="00:03:07",
                session_end_time="00:03:20",
            ),
            TransactionRecord(
                session_no=2,
                receipt_no=1,
                source_file="sample.jrn",
                date_time="2025/11/15 00:05:09",
                atm_id="ATM001",
                seq_no="0002",
                issuer_no="123",
                card_number="629110XXXXXX1111",
                account_no="000999888",
                transaction_type="BAL INQUIRY",
                amt_requested=0.0,
                amt_authorized=0.0,
                bnet_trace_no="112233",
                logkey="LOG-B",
                dispense_details="",
                error_note="",
                session_start_time="00:05:07",
                session_end_time="00:05:18",
            ),
        ]
        events = [
            EventRecord(session_no=1, timestamp="00:03:14", event_text="PIN ENTERED"),
            EventRecord(session_no=2, timestamp="00:05:12", event_text="PIN ENTERED"),
        ]

        with tempfile.TemporaryDirectory() as td:
            xlsx_path = os.path.join(td, "report.xlsx")
            csv_path = os.path.join(td, "report.csv")

            generate_report(transactions, events, xlsx_path, "sample.jrn")
            generate_csv(transactions, csv_path)

            with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.reader(fh))

            self.assertEqual(rows[0][0], "Session No.")
            self.assertEqual(rows[0][9], "Transaction Type")
            self.assertEqual(rows[0][2], "Source File")
            self.assertEqual(rows[1][2], "sample.jrn")
            self.assertIn("Dispense Breakdown", rows[0])
            breakdown_idx = rows[0].index("Dispense Breakdown")
            self.assertEqual(rows[1][breakdown_idx], "Bucket 3 x5 (1000)")
            self.assertEqual(len(rows), len(transactions) + 1)

            wb = openpyxl.load_workbook(xlsx_path, data_only=True)
            self.assertEqual(wb.sheetnames, ["Transactions", "Events", "Summary"])

            ws_tx = wb["Transactions"]
            self.assertTrue(str(ws_tx["A1"].value).startswith("ATM Transaction Log Report"))
            self.assertEqual(ws_tx["A3"].value, "Session No.")
            self.assertEqual(ws_tx["J3"].value, "Transaction Type")
            header_values = [ws_tx.cell(row=3, column=i).value for i in range(1, ws_tx.max_column + 1)]
            self.assertIn("Dispense Breakdown", header_values)

            # Locate first non-empty data row after the header.
            first_data_row = None
            for row_idx in range(4, ws_tx.max_row + 1):
                if ws_tx.cell(row=row_idx, column=1).value is not None:
                    first_data_row = row_idx
                    break

            self.assertIsNotNone(first_data_row)
            self.assertEqual(ws_tx.cell(row=first_data_row, column=1).value, 1)
            self.assertEqual(ws_tx.cell(row=first_data_row, column=10).value, "WITHDRAWAL")

            ws_summary = wb["Summary"]
            summary_total_row = ws_summary.max_row
            self.assertEqual(ws_summary.cell(summary_total_row, 1).value, "TOTAL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
