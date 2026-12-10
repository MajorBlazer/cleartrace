import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import urlencode
import webbrowser

from discovery import (COMMON_DOMAINS, DOMAIN, MAX_BROKERS, TrackedListing,
                       https_url, public_term, scan_brokers)
from removal import CHANNELS, MailSettings, build_request, submit_request


STATES = ("Not reviewed", "No match found", "Match confirmed", "Removal requested", "Removal verified")


class DesktopApp:
    def __init__(self, root):
        self.root = root
        rows = json.loads(Path(__file__).with_name("brokers.json").read_text(encoding="utf-8"))
        self.brokers = {row["domain"]: row for row in rows}
        self.states = {}
        self.results = {}
        self.tracked = {}
        self.submissions = {}
        self.events = Queue()
        self.cancelled = Event()
        self.job = None
        self.token = ""
        self.monitor = None
        self.timer = None
        self.details = None
        self.status = tk.StringVar(value=STATES[0])
        self.summary = tk.StringVar()
        self.activity = tk.StringVar(value="Ready")
        self.schedule_text = tk.StringVar()

        root.title("ClearTrace Desktop")
        root.geometry("980x690")
        root.minsize(720, 530)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", background="#ffffff", fieldbackground="#ffffff",
                        foreground="#202020", rowheight=26)
        style.map("Treeview", background=[("selected", "#245a81")],
                  foreground=[("selected", "#ffffff")])

        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="ClearTrace — discovery and removal",
                  font=("Segoe UI", 20)).pack(anchor="w")
        ttk.Label(frame, text="Search for yourself or someone you are authorized to help. "
                  "ClearTrace keeps results and review history in this session.").pack(anchor="w", pady=8)
        ttk.Label(frame, text="Public name or username").pack(anchor="w")
        self.seed = ttk.Entry(frame)
        self.seed.pack(fill="x", pady=4)
        ttk.Label(frame, text="Filter brokers by company or domain").pack(anchor="w")
        self.filterbox = ttk.Entry(frame)
        self.filterbox.pack(fill="x", pady=4)
        self.filterbox.bind("<KeyRelease>", self.refresh)

        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        self.table = ttk.Treeview(body, columns=("company", "domain", "status", "search"),
                                  show="headings", selectmode="extended")
        for column, label, width in (
            ("company", "Broker", 215), ("domain", "Domain", 195),
            ("status", "Manual review", 135), ("search", "Index check", 180),
        ):
            self.table.heading(column, text=label)
            self.table.column(column, width=width, minwidth=95)
        self.table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind("<<TreeviewSelect>>", self.sync)

        discovery = ttk.Frame(frame)
        discovery.pack(fill="x", pady=(8, 4))
        ttk.Button(discovery, text="Scan common brokers",
                   command=lambda: self.start_scan(COMMON_DOMAINS)).pack(side="left", padx=3)
        ttk.Button(discovery, text="Scan selected",
                   command=lambda: self.start_scan(self.table.selection())).pack(side="left", padx=3)
        ttk.Button(discovery, text="View results", command=self.show_results).pack(side="left", padx=3)
        self.monitor_button = ttk.Button(discovery, text="Monitor selected", command=self.toggle_monitor)
        self.monitor_button.pack(side="left", padx=3)
        self.cancel_button = ttk.Button(discovery, text="Cancel scan", command=self.cancel_scan,
                                        state="disabled")
        self.cancel_button.pack(side="left", padx=3)

        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=4)
        ttk.Button(actions, text="Search selected in browser", command=self.manual_search).pack(side="left", padx=3)
        ttk.Button(actions, text="Open opt-out page", command=self.optout).pack(side="left", padx=3)
        self.removal_button = ttk.Button(actions, text="Email deletion request", command=self.request_removal)
        self.removal_button.pack(side="left", padx=3)
        ttk.Button(actions, text="Clear session", command=self.reset).pack(side="right", padx=3)

        review = ttk.Frame(frame)
        review.pack(fill="x", pady=4)
        ttk.Label(review, text="Manual review status").pack(side="left")
        self.combo = ttk.Combobox(review, textvariable=self.status, values=STATES, state="readonly")
        self.combo.pack(side="left", padx=8)
        self.combo.bind("<<ComboboxSelected>>", self.save_status)
        ttk.Label(review, textvariable=self.summary).pack(side="right")
        ttk.Label(frame, textvariable=self.activity, wraplength=680).pack(anchor="w", pady=(6, 0))
        ttk.Label(frame, textvariable=self.schedule_text, wraplength=680).pack(anchor="w")
        ttk.Label(frame, text="Ctrl/Shift-click to select several brokers. "
                  "Directory from PersProtect (CC BY 4.0) with additions.").pack(anchor="w")
        self.refresh()
        self.poll()

    def selected_broker(self, *, explain=True):
        selected = self.table.selection()
        if len(selected) == 1:
            return selected[0]
        if explain:
            messagebox.showinfo("Select a broker", "Select one broker for this action.", parent=self.root)
        return None

    def summary_text(self):
        self.summary.set(f"{len(self.table.get_children())} visible / {len(self.brokers)} brokers"
                         f" | {len(self.states)} reviewed")

    def index_status(self, domain):
        if domain not in self.results:
            return "—"
        result, _ = self.results[domain]
        if result.error:
            return "Could not check"
        if result.candidates:
            count = len(result.candidates)
            return f"{count} candidate" if count == 1 else f"{count} candidates"
        return "Limited results" if result.limited else "No indexed candidates"

    def refresh(self, *_):
        prior = self.table.selection()
        self.table.delete(*self.table.get_children())
        query = self.filterbox.get().strip().casefold()
        for domain, row in self.brokers.items():
            if query in (row["company"] + " " + domain).casefold():
                self.table.insert("", "end", iid=domain, values=(
                    row["company"], domain, self.states.get(domain, STATES[0]), self.index_status(domain),
                ))
        self.table.selection_set([domain for domain in prior if self.table.exists(domain)])
        self.sync()
        self.summary_text()

    def sync(self, *_):
        domain = self.selected_broker(explain=False)
        self.status.set(self.states.get(domain, STATES[0]))
        self.combo.configure(state="readonly" if domain else "disabled")
        can_email = domain in CHANNELS and self.job is None and domain not in self.submissions
        self.removal_button.configure(state="normal" if can_email else "disabled")

    def save_status(self, *_):
        domain = self.selected_broker(explain=False)
        if domain:
            self.set_status(domain, self.status.get())

    def set_status(self, domain, status):
        if status == STATES[0]:
            self.states.pop(domain, None)
        else:
            self.states[domain] = status
        if self.table.exists(domain):
            self.table.set(domain, "status", status)
        self.summary_text()
        self.sync()

    def open_url(self, url, parent=None):
        # Keep the original query or fragment for manual handoffs.
        if not https_url(url):
            messagebox.showerror("Invalid link", "Only standard HTTPS links are allowed.",
                                 parent=parent or self.root)
            return
        if messagebox.askyesno("External website", f"Open this URL in your browser?\n\n{url}",
                               parent=parent or self.root):
            webbrowser.open(url)

    def manual_search(self):
        domain = self.selected_broker()
        term = self.seed.get().strip().replace('"', '')
        if not domain:
            return
        if not term:
            messagebox.showinfo("Search", "Enter a public name or username.", parent=self.root)
            return
        if not DOMAIN.fullmatch(domain):
            messagebox.showerror("Invalid domain", "This directory entry needs review.", parent=self.root)
            return
        self.open_url("https://duckduckgo.com/?" + urlencode({"q": f'"{term}" site:{domain}'}))

    def optout(self):
        domain = self.selected_broker()
        if domain:
            self.open_url(self.brokers[domain]["optOutUrl"])

    def get_term(self, parent=None):
        try:
            return public_term(self.seed.get())
        except ValueError as exc:
            messagebox.showinfo("Search identity", str(exc), parent=parent or self.root)
            return None

    def authorize_scan(self, domains, days=None):
        if self.job:
            messagebox.showinfo("Working", "Wait for the current task to finish.", parent=self.root)
            return None
        if not 1 <= len(domains) <= MAX_BROKERS:
            messagebox.showinfo("Broker selection", f"Select 1 to {MAX_BROKERS} brokers.", parent=self.root)
            return None
        term = self.get_term()
        if not term:
            return None
        cadence = " now" if days is None else f" now and every {days} day(s) while ClearTrace is open"
        if not messagebox.askyesno(
            "Send search queries to Brave?",
            f"Send “{term}” and {len(domains)} broker domains to the Brave Search API{cadence}?\n\n"
            "Each scan uses up to one billable request per broker. The provider may retain queries. "
            "Results may be incomplete and require review.",
            parent=self.root,
        ):
            return None
        token = self.token or os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
        if not token:
            token = simpledialog.askstring("Brave Search API key",
                                           "Enter your Brave Search API subscription key.",
                                           show="*", parent=self.root)
        if not token or not token.strip():
            return None
        if self.job:
            messagebox.showinfo("Working", "Wait for the current task to finish.", parent=self.root)
            return None
        self.token = token.strip()
        self.seed.configure(state="readonly")
        return term

    def start_scan(self, domains):
        term = self.authorize_scan(domains)
        if term:
            self.run_scan(term, domains)

    def run_scan(self, term, domains):
        self.job = "scan"
        self.cancelled.clear()
        self.sync()
        self.cancel_button.configure(state="normal")
        self.activity.set(f"Checking {len(domains)} brokers with the Brave Search API…")
        token = self.token

        def worker():
            try:
                for domain, result in scan_brokers(term, domains, token, self.cancelled):
                    self.events.put(("result", (domain, result)))
            finally:
                self.events.put(("scan_done", None))

        Thread(target=worker, daemon=True).start()

    def toggle_monitor(self):
        if self.monitor:
            self.stop_monitor()
            return
        domains = self.table.selection()
        if not 1 <= len(domains) <= MAX_BROKERS:
            messagebox.showinfo("Broker selection", f"Select 1 to {MAX_BROKERS} brokers.", parent=self.root)
            return
        days = simpledialog.askinteger("Recurring exposure checks", "Check every how many days?",
                                       minvalue=1, maxvalue=30, initialvalue=7, parent=self.root)
        if days is None:
            return
        term = self.authorize_scan(domains, days)
        if term:
            self.monitor = (term, domains, timedelta(days=days))
            self.monitor_button.configure(text="Stop monitoring")
            self.run_scan(term, domains)
            self.schedule_check()

    def schedule_check(self):
        _, domains, interval = self.monitor
        self.due = datetime.now().astimezone() + interval
        # Tk on Windows accepts signed millisecond delays. Check the clock in
        # short intervals so longer cadences and desktop sleep are supported.
        self.timer = self.root.after(60_000, self.check_schedule)
        self.schedule_text.set(f"Monitoring {len(domains)} broker(s) • "
                               f"Next check {self.due:%Y-%m-%d %H:%M %Z}")

    def check_schedule(self):
        self.timer = None
        term, domains, _ = self.monitor
        if not self.job and datetime.now().astimezone() >= self.due:
            self.run_scan(term, domains)
            self.schedule_check()
        else:
            self.timer = self.root.after(60_000, self.check_schedule)

    def stop_monitor(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.monitor = None
        self.monitor_button.configure(text="Monitor selected")
        self.schedule_text.set("")

    def cancel_scan(self):
        if self.job == "scan":
            self.cancelled.set()
            self.cancel_button.configure(state="disabled")
            self.activity.set("Cancelling the scan after any in-flight request finishes…")

    def record_result(self, domain, result):
        self.results[domain] = (result, datetime.now().astimezone())
        for url, listing in self.tracked.get(domain, {}).items():
            listing.update(url, result)
        if self.table.exists(domain):
            self.table.set(domain, "search", self.index_status(domain))
        if self.details:
            self.details.event_generate("<<ScanResult>>")

    def poll(self):
        try:
            while True:
                event, value = self.events.get_nowait()
                if event == "result" and not self.cancelled.is_set():
                    self.record_result(*value)
                elif event == "scan_done":
                    self.job = None
                    self.cancel_button.configure(state="disabled")
                    self.activity.set("Scan cancelled." if self.cancelled.is_set()
                                      else "Scan finished. Select a broker and open View results.")
                    self.sync()
                elif event == "removal_done":
                    self.removal_finished(*value)
        except Empty:
            pass
        self.poll_timer = self.root.after(100, self.poll)

    def show_results(self):
        domain = self.selected_broker()
        if not domain:
            return
        if self.details:
            self.details.destroy()
        window = tk.Toplevel(self.root)
        self.details = window
        window.title(f"ClearTrace — {domain}")
        window.geometry("860x460")
        window.minsize(550, 310)
        frame = ttk.Frame(window, padding=14)
        frame.pack(fill="both", expand=True)
        text = tk.StringVar()
        ttk.Label(frame, textvariable=text, wraplength=760).pack(anchor="w", pady=(0, 8))
        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        table = ttk.Treeview(body, columns=("title", "status", "url"), show="headings", selectmode="browse")
        for key, label, width in (("title", "Candidate", 230), ("status", "Listing check", 155),
                                  ("url", "URL", 440)):
            table.heading(key, text=label)
            table.column(key, width=width)
        table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(body, command=table.yview)
        scroll.pack(side="right", fill="y")
        table.configure(yscrollcommand=scroll.set)
        urls = []

        def refresh(*_):
            selected = selected_url()
            checked = self.results.get(domain)
            candidates = {}
            detail = "Run a scan to look for candidate listings."
            if checked:
                result, stamp = checked
                candidates = {candidate.url: candidate.title for candidate in result.candidates}
                detail = result.error or f"{len(candidates)} candidate link(s) from Brave Search API."
                if result.limited and not result.error:
                    detail += " The response may be incomplete."
                detail = f"{stamp:%Y-%m-%d %H:%M %Z} • {detail}"
            text.set(detail + " Review ownership before tracking. Index results cannot prove deletion.")
            tracked = self.tracked.get(domain, {})
            urls[:] = list(dict.fromkeys([*tracked, *candidates]))
            table.delete(*table.get_children())
            for index, url in enumerate(urls):
                status = tracked[url].status if url in tracked else "Needs review"
                table.insert("", "end", iid=str(index), values=(candidates.get(url, "Reviewed listing"), status, url))
            if selected in urls:
                table.selection_set(str(urls.index(selected)))

        def selected_url():
            selected = table.selection()
            return urls[int(selected[0])] if selected else None

        def add_listing(url):
            if not url:
                return
            url = https_url(url, domain)
            if not url:
                messagebox.showerror("Invalid listing", f"Enter an HTTPS listing URL on {domain}.", parent=window)
                return
            if self.get_term(window) and messagebox.askyesno(
                "Track this listing?",
                f"Confirm this listing belongs to the person you are authorized to help.\n\n{url}",
                parent=window,
            ):
                self.seed.configure(state="readonly")
                listings = self.tracked.setdefault(domain, {})
                if url not in listings:
                    listing = listings[url] = TrackedListing()
                    if domain in self.results:
                        listing.update(url, self.results[domain][0])
                refresh()

        def manual_add():
            add_listing(simpledialog.askstring("Track reviewed listing",
                                               "HTTPS URL of the listing you reviewed", parent=window))

        def open_listing():
            url = selected_url()
            if url:
                self.open_url(url, window)

        def close_results():
            self.details = None
            window.destroy()

        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=8)
        ttk.Button(actions, text="Open selected link", command=open_listing).pack(side="left", padx=3)
        ttk.Button(actions, text="Track selected listing",
                   command=lambda: add_listing(selected_url())).pack(side="left", padx=3)
        ttk.Button(actions, text="Add reviewed URL", command=manual_add).pack(side="left", padx=3)
        window.protocol("WM_DELETE_WINDOW", close_results)
        window.bind("<<ScanResult>>", refresh)
        refresh()

    def request_removal(self):
        domain = self.selected_broker()
        if domain not in CHANNELS or self.job or domain in self.submissions:
            return
        term = self.get_term()
        if not term:
            return
        channel = CHANNELS[domain]
        try:
            settings = MailSettings.from_environment()
            message = build_request(domain, term, settings)
        except ValueError as exc:
            messagebox.showinfo("Email setup", str(exc), parent=self.root)
            return
        window = tk.Toplevel(self.root)
        window.title("Review deletion request")
        window.transient(self.root)
        window.grab_set()
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Send this only for your own data. " + channel.eligibility,
                  wraplength=560).pack(anchor="w")
        ttk.Button(frame, text="Open broker's privacy policy",
                   command=lambda: self.open_url(channel.policy, window)).pack(anchor="w", pady=6)
        preview = tk.Text(frame, wrap="word", width=70, height=12)
        preview.insert("1.0", f"From: {message['From']}\nTo: {message['To']}\n"
                       f"Subject: {message['Subject']}\n\n{message.get_content()}")
        preview.configure(state="disabled")
        preview.pack(fill="both", expand=True)
        ttk.Label(frame, text="Your mail provider and the broker will receive this message. "
                  "The broker may ask you to verify your identity.", wraplength=560).pack(anchor="w", pady=8)

        def send():
            if channel.eligibility and not messagebox.askyesno(
                "Confirm eligibility", "Are you a UK resident requesting deletion of your own data?",
                parent=window,
            ):
                return
            if self.job:
                messagebox.showinfo("Working", "Wait for the scan to finish before sending.", parent=window)
                return
            window.destroy()
            self.seed.configure(state="readonly")
            self.job = "removal"
            self.sync()
            self.activity.set(f"Submitting the request to {domain}…")

            def worker():
                self.events.put(("removal_done", (domain, submit_request(message, settings))))

            Thread(target=worker, daemon=True).start()

        ttk.Button(frame, text="Send this request", command=send).pack(side="left")
        ttk.Button(frame, text="Cancel", command=window.destroy).pack(side="right")

    def removal_finished(self, domain, outcome):
        self.job = None
        if outcome == "sent":
            self.submissions[domain] = outcome
            self.set_status(domain, "Removal requested")
            self.activity.set(f"Mail server accepted the request for {domain}. Check your inbox for the broker's response.")
        elif outcome == "unknown":
            self.submissions[domain] = outcome
            self.activity.set(f"Delivery to {domain} is uncertain. Check your mail provider or broker before retrying.")
        elif outcome == "rejected":
            self.activity.set(f"The mail server refused the request for {domain}. Check your mail settings.")
        else:
            self.activity.set("Could not connect or sign in to the mail server. Check your mail settings.")
        self.sync()

    def reset(self):
        if self.job == "removal":
            messagebox.showinfo("Sending", "Wait for the email submission to finish.", parent=self.root)
            return
        self.stop_monitor()
        self.cancel_scan()
        if self.details:
            self.details.destroy()
            self.details = None
        self.seed.configure(state="normal")
        self.seed.delete(0, "end")
        self.filterbox.delete(0, "end")
        self.states.clear()
        self.results.clear()
        self.tracked.clear()
        self.submissions.clear()
        self.token = ""
        self.activity.set("Session cleared.")
        self.refresh()

    def close(self):
        if self.job == "removal":
            messagebox.showinfo("Sending", "Wait for the email submission to finish.", parent=self.root)
            return
        self.stop_monitor()
        self.cancelled.set()
        self.root.after_cancel(self.poll_timer)
        self.root.destroy()


def main():
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
