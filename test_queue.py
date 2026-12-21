"""Queue state transitions in independent, disposable account databases."""
import sqlite3
import unittest

from fastapi import HTTPException
import automation


class QueueTests(unittest.TestCase):
    def workspace(self, state="Queued", result=None):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(automation.SCHEMA)
        with db:
            db.execute("INSERT INTO jobs(state,payload,result) VALUES(?,'test',?)", (state,result))
        return db

    def test_queued_cancel_only_affects_current_workspace(self):
        one, two = self.workspace(), self.workspace()
        for _ in range(2):
            with one:
                self.assertEqual(automation.cancel_job(one,1), "Cancelled")
        self.assertEqual(one.execute("SELECT state,payload FROM jobs").fetchone(), ("Cancelled",None))
        self.assertEqual(two.execute("SELECT state,payload FROM jobs").fetchone(), ("Queued","test"))

    def test_running_stops_at_checkpoint(self):
        db = self.workspace("Running")
        token = automation.current_job.set(1)
        self.addCleanup(automation.current_job.reset, token)
        automation.checkpoint(db)
        with db:
            self.assertEqual(automation.cancel_job(db,1), "Stopping")
        with self.assertRaises(automation.Cancelled):
            automation.checkpoint(db)

    def test_result_commit_wins(self):
        for state in ("Running","Passed","Failed"):
            db = self.workspace(state, 42)
            with self.assertRaises(HTTPException) as exc, db:
                automation.cancel_job(db,1)
            self.assertEqual(exc.exception.status_code,409)
            self.assertEqual(db.execute("SELECT state,result FROM jobs").fetchone(), (state,42))

    def test_missing_job(self):
        db = self.workspace()
        with self.assertRaises(HTTPException) as exc, db:
            automation.cancel_job(db,2)
        self.assertEqual(exc.exception.status_code,404)

