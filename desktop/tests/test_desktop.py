from datetime import datetime, timedelta
import os
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from app import DesktopApp
from discovery import Candidate, ScanResult


NAME = "Zinnelia Fictionvale"
LISTING = "https://www.spokeo.com/fictional/zinnelia-fictionvale"
DOMAINS = ("spokeo.com", "whitepages.com")


class DesktopTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        self.app = DesktopApp(self.root)
        self.addCleanup(self.app.close)
        self.app.seed.insert(0, NAME)
        self.root.update()

    def drain_worker(self):
        deadline = time.monotonic() + 3
        while self.app.job and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.015)
        self.assertIsNone(self.app.job)

    @patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "fictional-key"})
    @patch("app.messagebox.askyesno", return_value=True)
    @patch("app.scan_brokers")
    def test_multi_broker_scan_track_recurring_recheck_and_clear(self, scan, consent):
        app = self.app
        scan.side_effect = [
            iter([(DOMAINS[0], ScanResult((Candidate(LISTING, NAME),))), (DOMAINS[1], ScanResult())]),
            iter([(DOMAINS[0], ScanResult()), (DOMAINS[1], ScanResult(error="Unavailable"))]),
            iter([(DOMAINS[0], ScanResult((Candidate(LISTING, NAME),))), (DOMAINS[1], ScanResult())]),
        ]
        app.table.selection_set(DOMAINS)
        app.start_scan(app.table.selection())
        self.drain_worker()
        self.assertEqual(consent.call_count, 1)
        self.assertEqual(set(app.results), set(DOMAINS))
        self.assertEqual(app.table.set(DOMAINS[0], "search"), "1 candidate")
        self.assertEqual(app.table.set(DOMAINS[1], "search"), "No indexed candidates")

        app.table.selection_set(DOMAINS[0])
        app.show_results()
        with patch("app.simpledialog.askstring", return_value=LISTING):
            self.assertTrue(self.invoke_button(app.details, "Add reviewed URL"))
        tracked = app.tracked[DOMAINS[0]][LISTING]
        self.assertEqual(tracked.status, "Indexed")

        app.table.selection_set(DOMAINS)
        with patch("app.simpledialog.askinteger", return_value=7):
            app.toggle_monitor()
        self.drain_worker()
        self.assertEqual(tracked.status, "Not returned by index")
        self.assertEqual(app.index_status(DOMAINS[1]), "Could not check")

        self.root.after_cancel(app.timer)
        app.due = datetime.now().astimezone() - timedelta(seconds=1)
        app.check_schedule()
        self.drain_worker()
        self.assertEqual(tracked.status, "Indexed after a miss")
        self.assertEqual(consent.call_count, 3)
        self.assertEqual(app.states, {})

        app.reset()
        self.assertIsNone(app.timer)
        self.assertIsNone(app.details)
        self.assertEqual(app.results, {})
        self.assertEqual(app.tracked, {})
        self.assertEqual(app.token, "")
        self.assertEqual(app.seed.get(), "")

    @patch("app.scan_brokers")
    @patch("app.messagebox.askyesno", return_value=False)
    def test_declining_network_permission_leaves_manual_workflow_available(self, _, scan):
        self.app.table.selection_set(DOMAINS[0])
        self.app.start_scan(DOMAINS)
        scan.assert_not_called()
        with patch.object(self.app, "open_url") as open_url:
            self.app.manual_search()
            self.assertIn("duckduckgo.com", open_url.call_args.args[0])
            self.app.optout()
            self.assertEqual(open_url.call_args.args[0], "https://www.spokeo.com/optout")
        self.app.set_status(DOMAINS[0], "Removal verified")
        self.assertEqual(self.app.table.set(DOMAINS[0], "status"), "Removal verified")

    @patch.dict(os.environ, {"CLEARTRACE_SMTP_HOST": "smtp.example.test",
                            "CLEARTRACE_SMTP_FROM": "zinnelia@example.test",
                            "CLEARTRACE_SMTP_PASSWORD": "fictional-password"})
    @patch("app.submit_request", return_value="unknown")
    def test_removal_sends_only_after_confirmation_and_locks_uncertain_delivery(self, submit):
        self.app.table.selection_set("cognism.com")
        self.app.request_removal()
        submit.assert_not_called()
        self.assertTrue(self.invoke_button(self.root, "Send this request"))
        self.drain_worker()
        self.assertEqual(submit.call_count, 1)
        self.assertEqual(self.app.submissions["cognism.com"], "unknown")
        self.assertNotIn("cognism.com", self.app.states)
        self.assertEqual(str(self.app.removal_button["state"]), "disabled")

    def invoke_button(self, widget, label):
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton" and child.cget("text") == label:
                child.invoke()
                return True
            if self.invoke_button(child, label):
                return True
        return False
