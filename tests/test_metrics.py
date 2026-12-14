from __future__ import annotations

import sqlite3
import unittest

from helpers import N1TestCase
from n1 import metrics
from n1.config import Config
from n1.store import read_jsonl


class MetricsTests(N1TestCase):
    def _config(self):
        return Config(
            home=self.home,
            runtime=self.runtime,
            config_path=self.config_path,
        )

    def test_append_event_is_idempotent(self):
        config = self._config()
        self.assertTrue(
            metrics.append_event(config, "dispatch", event_id="dispatch:fixed")
        )
        self.assertFalse(
            metrics.append_event(config, "dispatch", event_id="dispatch:fixed")
        )
        records = read_jsonl(config.metrics_file)
        self.assertEqual(len(records), 1)

    def test_summary_reports_unknown_usage(self):
        config = self._config()
        metrics.append_event(config, "test", event_id="a")
        metrics.append_event(
            config,
            "test",
            usage={"input_tokens": 10, "output_tokens": 2, "cost_usd": 0.5},
            event_id="b",
        )
        document = metrics.summary(config)
        self.assertEqual(document["events"], 2)
        self.assertEqual(document["usage"]["known_events"], 1)
        self.assertEqual(document["usage"]["unknown_events"], 1)
        self.assertEqual(document["usage"]["input_tokens"], 10)

    def test_sqlite_import_reads_only_finalized_assistant_rows(self):
        database = self.root / "usage.db"
        connection = sqlite3.connect(database)
        connection.execute(
            """
            CREATE TABLE usage_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                role TEXT,
                finalized INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cost_usd REAL
            )
            """
        )
        connection.executemany(
            "INSERT INTO usage_messages VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("m1", "s1", "assistant", 1, 10, 5, 0.01),
                ("m2", "s1", "assistant", 0, 99, 99, 9.99),
                ("m3", "s1", "user", 1, 7, 7, 7.77),
            ],
        )
        connection.commit()
        connection.close()

        first = self.ok(
            "metrics",
            "import-usage",
            "--sqlite",
            str(database),
            "--table",
            "usage_messages",
        )
        self.assertIn("imported=1", first.stdout)
        second = self.ok(
            "metrics",
            "import-usage",
            "--sqlite",
            str(database),
            "--table",
            "usage_messages",
        )
        self.assertIn("imported=0", second.stdout)
        self.assertIn("skipped=1", second.stdout)

        summary = metrics.summary(self._config())
        self.assertEqual(summary["usage"]["input_tokens"], 10)
        self.assertEqual(summary["usage"]["output_tokens"], 5)
        self.assertEqual(summary["by_event"]["usage_import"], 1)

    def test_import_rejects_invalid_table_name(self):
        database = self.root / "usage.db"
        sqlite3.connect(database).close()
        result = self.fails(
            "metrics",
            "import-usage",
            "--sqlite",
            str(database),
            "--table",
            "usage; DROP TABLE x",
        )
        self.assertIn("invalid table name", result.stderr)


if __name__ == "__main__":
    unittest.main()
