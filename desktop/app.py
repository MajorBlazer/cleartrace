import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
from contextlib import closing, contextmanager
from datetime import date
import os
import sqlite3
from urllib.parse import urlencode, urlparse
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from queue import Empty, Queue
from threading import Event, Thread
import json
import re
import webbrowser

DATA = json.loads(Path(__file__).with_name("brokers.json").read_text(encoding="utf-8"))
STATES = ("Not reviewed", "No match found", "Match confirmed", "Removal requested", "Removal verified")
root = tk.Tk()
style = ttk.Style(root)
style.theme_use("clam")
style.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", foreground="#202020", rowheight=26)
style.map("Treeview", background=[("selected", "#245a81")], foreground=[("selected", "#ffffff")])
root.title("ClearTrace Desktop v0.11")
root.geometry("1000x780")
root.minsize(740, 570)
frame = ttk.Frame(root, padding=18)
frame.pack(fill="both", expand=True)
ttk.Label(frame, text="ClearTrace — discovery and removal", font=("Segoe UI", 20)).pack(anchor="w")
ttk.Label(frame, text="Authorized household searches only. Search terms go to your selected search provider.\nThe Removal Tracker saves entries you add on this PC. Browser and external sites may retain activity.").pack(anchor="w", pady=8)
search_fields = ttk.Frame(frame)
search_fields.pack(fill="x", pady=(0, 6))
for column in range(3):
    search_fields.columnconfigure(column, weight=1)

search_modes = ("Name and optional city", "Phone", "Address", "Email")
search_mode = tk.StringVar(value=search_modes[0])
fields = {}
for label, row, column in (
    ("Name or username", 0, 0), ("City / area (optional)", 0, 1), ("Phone", 0, 2),
    ("Address", 2, 0), ("Email", 2, 1),
):
    ttk.Label(search_fields, text=label).grid(row=row, column=column, sticky="w", padx=(0, 8))
    entry = ttk.Entry(search_fields)
    entry.grid(row=row + 1, column=column, sticky="ew", padx=(0, 8), pady=(0, 4))
    fields[label] = entry
ttk.Label(search_fields, text="Search by").grid(row=2, column=2, sticky="w")
ttk.Combobox(search_fields, textvariable=search_mode, values=search_modes, state="readonly").grid(
    row=3, column=2, sticky="ew", padx=(0, 8), pady=(0, 4)
)

def selected_search():
    mode = search_mode.get()
    field = "Name or username" if mode == search_modes[0] else mode
    value = " ".join(fields[field].get().replace('"', '').split())
    if not value:
        messagebox.showinfo("Search", f"Fill in the {field.lower()} field first.", parent=root)
        fields[field].focus_set()
        return ""
    parts = [value]
    if mode == search_modes[0]:
        city = " ".join(fields["City / area (optional)"].get().replace('"', '').split())
        if city:
            parts.append(city)
    return " ".join(f'"{part}"' for part in parts)

ttk.Label(frame, text="Filter broker directory by company or domain").pack(anchor="w")
filterbox = ttk.Entry(frame)
filterbox.pack(fill="x", pady=4)
body = ttk.Frame(frame)
body.pack(fill="both",expand=True)
table = ttk.Treeview(body, columns=("company","domain","status"), show="headings", selectmode="browse")
for col, label, width in (("company","Broker",220),("domain","Domain",220),("status","Review status",150)):
    table.heading(col,text=label)
    table.column(col,width=width)
table.pack(side="left",fill="both",expand=True)
scroll = ttk.Scrollbar(body,orient="vertical",command=table.yview)
scroll.pack(side="right",fill="y")
table.configure(yscrollcommand=scroll.set)
states = {}
status = tk.StringVar(value=STATES[0])
summary = tk.StringVar()
def selected():
    ids = table.selection()
    return int(ids[0]) if ids else None
def refresh(*args):
    prior = selected()
    table.delete(*table.get_children())
    q = filterbox.get().strip().casefold()
    for i, row in enumerate(DATA):
        if q in (row["company"]+" "+row["domain"]).casefold():
            table.insert("", "end", iid=str(i), values=(row["company"],row["domain"],states.get(i,STATES[0])))
    if prior is not None and table.exists(str(prior)):
        table.selection_set(str(prior))
    summary.set(str(len(table.get_children()))+" visible / "+str(len(DATA))+" brokers | "+str(len(states))+" reviewed this session")
def sync(*args):
    i=selected()
    status.set(states.get(i,STATES[0]))
def save_status(*args):
    i=selected()
    if i is None:
        return
    if status.get()==STATES[0]:
        states.pop(i,None)
    else:
        states[i]=status.get()
    table.set(str(i),"status",status.get())
    summary.set(str(len(table.get_children()))+" visible / "+str(len(DATA))+" brokers | "+str(len(states))+" reviewed this session")
def open_url(url):
    p=urlparse(url)
    if p.scheme!="https" or not p.hostname or p.username or p.password:
        messagebox.showerror("Invalid link","Only HTTPS links without embedded credentials are allowed.")
        return
    if messagebox.askyesno("External website","Open this URL in your browser?\n"+url):
        webbrowser.open(url)
def fetch_brave(key, query):
    request = Request(
        "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": query, "count": 10}),
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
    )

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        data = json.load(response)
    return data.get("web", {}).get("results", [])


brave_key = ""
brave_button_label = tk.StringVar(value="Connect Brave Key")
brave_busy = False


def connect_brave():
    global brave_key
    key = simpledialog.askstring(
        "Connect Brave Search",
        "Paste your Brave Search API key. ClearTrace keeps it in memory until you close the app.\n"
        "A test search sends the key and the sample query to Brave.",
        show="*", parent=root,
    )
    if key and key.strip():
        brave_key = key.strip()
        brave_button_label.set("Change Brave Key")


def run_brave(query, *, connection_test=False, web_search=False):
    global brave_busy
    if brave_busy or batch_busy:
        return
    if not brave_key:
        connect_brave()
    if not brave_key:
        return

    brave_busy = True
    result_queue = Queue()

    def worker(key):
        try:
            result_queue.put((fetch_brave(key, query), ""))
        except HTTPError as exc:
            error = {
                401: "Brave rejected the key. Check your Search API key.",
                403: "Brave denied access. Check your key and Search plan.",
                429: "Brave reported a rate or usage limit.",
            }.get(exc.code, f"Brave returned HTTP {exc.code}.")
            result_queue.put(([], error))
        except (OSError, ValueError):
            result_queue.put(([], "Could not complete the request to Brave. Try again."))

    def show_results():
        global brave_busy
        try:
            results, error = result_queue.get_nowait()
        except Empty:
            root.after(100, show_results)
            return
        brave_busy = False
        if error:
            messagebox.showerror("Brave Search", error, parent=root)
            return

        if connection_test:
            messagebox.showinfo("Brave connection", "Brave accepted the test request. Use Search Brokers to look for listings.", parent=root)
            return

        window = tk.Toplevel(root)
        window.title("ClearTrace | Web Search Results" if web_search else "ClearTrace | Broker Search Results")
        window.geometry("720x320")
        panel = ttk.Frame(window, padding=12)
        panel.pack(fill="both", expand=True)
        result_message = f"Brave returned {len(results)} links."
        if web_search:
            result_message += " Review each link to verify who it refers to."
        ttk.Label(panel, text=result_message).pack(anchor="w")
        listing = tk.Listbox(panel)
        listing.pack(fill="both", expand=True, pady=8)
        for result in results:
            listing.insert("end", result.get("title") or result.get("url", ""))

        def open_selected():
            selected_result = listing.curselection()
            if selected_result:
                open_url(results[selected_result[0]].get("url", ""))

        listing.bind("<Double-1>", lambda event: open_selected())
        ttk.Button(panel, text="Open selected result", command=open_selected).pack(anchor="w")

    Thread(target=worker, args=(brave_key,), daemon=True).start()
    root.after(100, show_results)


PEOPLE_SEARCH_PRIORITY = {
    domain: rank for rank, domain in enumerate((
        "whitepages.com", "truepeoplesearch.com", "fastpeoplesearch.com",
        "spokeo.com", "beenverified.com", "peoplefinders.com", "intelius.com",
        "truthfinder.com", "instantcheckmate.com", "radaris.com",
    ))
}
searched_brokers = set()
review_queue = {}
dismissed_matches = set()
batch_busy = False
stop_scan = Event()
session_generation = 0
batch_status = tk.StringVar()


def scan_brokers():
    global batch_busy
    if batch_busy or brave_busy:
        return
    term = selected_search()
    if not term:
        return

    candidates = []
    domains = set()
    for iid in table.get_children():
        index = int(iid)
        domain = DATA[index]["domain"].strip().lower()
        if domain in domains or (term.casefold(), domain) in searched_brokers:
            continue
        if re.fullmatch(r"[a-z0-9.-]+", domain):
            candidates.append((index, domain))
            domains.add(domain)
    if not candidates:
        messagebox.showinfo("Batch search", "No unsearched brokers in this view for this name.", parent=root)
        return
    candidates.sort(key=lambda candidate: PEOPLE_SEARCH_PRIORITY.get(candidate[1], len(PEOPLE_SEARCH_PRIORITY)))
    limit = simpledialog.askinteger(
        "Search Brokers", f"How many of the {len(candidates)} remaining domains should ClearTrace search?",
        minvalue=1, maxvalue=len(candidates), initialvalue=min(25, len(candidates)), parent=root,
    )
    if limit is None:
        return
    candidates = candidates[:limit]
    if not brave_key:
        connect_brave()
    if not brave_key or not messagebox.askokcancel(
        "Search visible brokers",
        f"Send {len(candidates)} searches to Brave using your API plan?\n\n"
        f"Search terms: {term}\nEach request also includes the broker's domain.",
        parent=root,
    ):
        return

    batch_busy = True
    stop_scan.clear()
    stop_button.state(["!disabled"])
    batch_status.set(f"Searching 0 of {len(candidates)} brokers...")
    updates = Queue()
    generation = session_generation

    def worker(key):
        try:
            for offset, (index, domain) in enumerate(candidates):
                if offset and stop_scan.wait(1):
                    break
                if stop_scan.is_set():
                    break
                query = f'{term} site:{domain}'
                updates.put(("results", index, domain, fetch_brave(key, query)))
        except HTTPError as exc:
            updates.put(("error", f"Brave returned HTTP {exc.code}. Completed searches are kept."))
        except (OSError, ValueError):
            updates.put(("error", "The Brave request failed. Completed searches are kept."))
        finally:
            updates.put(("done",))

    completed = 0
    returned = 0
    queued = 0

    def apply_updates():
        nonlocal completed, returned, queued
        global batch_busy
        try:
            while True:
                event, *payload = updates.get_nowait()
                if event == "done":
                    batch_busy = False
                    stop_button.state(["disabled"])
                    if generation == session_generation:
                        batch_status.set(
                            f"Searched {completed} of {len(candidates)} domains. "
                            f"Brave returned {returned} links; {queued} new listings queued."
                        )
                    return
                if generation != session_generation:
                    continue
                if event == "error":
                    messagebox.showerror("Batch search", payload[0], parent=root)
                    continue
                index, domain, results = payload
                returned += len(results)
                for result in results:
                    if not isinstance(result, dict):
                        continue
                    url = result.get("url")
                    if not isinstance(url, str):
                        continue
                    try:
                        parsed = urlparse(url)
                        host = parsed.hostname or ""
                    except ValueError:
                        continue
                    if (parsed.scheme != "https" or parsed.username or parsed.password
                            or (host != domain and not host.endswith("." + domain))):
                        continue
                    match = (term.casefold(), domain, url)
                    if match not in dismissed_matches and match not in review_queue:
                        review_queue[match] = (index, term, result.get("title") or url)
                        queued += 1
                searched_brokers.add((term.casefold(), domain))
                completed += 1
                batch_status.set(
                    f"Searched {completed} of {len(candidates)} domains. "
                    f"{len(review_queue)} possible listings queued."
                )
        except Empty:
            root.after(100, apply_updates)

    Thread(target=worker, args=(brave_key,), daemon=True).start()
    root.after(100, apply_updates)


def review_matches():
    if not review_queue:
        messagebox.showinfo("Review matches", "There are no possible listings to review.", parent=root)
        return
    window = tk.Toplevel(root)
    window.title("ClearTrace | Review Possible Matches")
    window.transient(root)
    window.grab_set()
    panel = ttk.Frame(window, padding=16)
    panel.pack(fill="both", expand=True)
    details = tk.StringVar()
    ttk.Label(panel, textvariable=details, wraplength=600, justify="left").pack(anchor="w", pady=(0, 12))
    pending = list(review_queue)
    current = None

    def advance():
        nonlocal current
        while pending:
            current = pending.pop(0)
            if current in review_queue:
                index, term, title = review_queue[current]
                details.set(f"{DATA[index]['company']}  |  {term}\n{title}\n{current[2]}")
                return
        window.destroy()

    def decide(is_match):
        index, _, _ = review_queue.pop(current)
        dismissed_matches.add(current)
        if is_match:
            if states.get(index, STATES[0]) in STATES[:2]:
                states[index] = "Match confirmed"
            refresh()
            if table.exists(str(index)):
                table.selection_set(str(index))
                table.see(str(index))
            sync()
        batch_status.set(f"{len(review_queue)} possible listings ready to review.")
        advance()

    ttk.Button(panel, text="Open listing", command=lambda: open_url(current[2])).pack(side="left", padx=3)
    ttk.Button(panel, text="That's me", command=lambda: decide(True)).pack(side="left", padx=3)
    ttk.Button(panel, text="Not me", command=lambda: decide(False)).pack(side="left", padx=3)
    def track_listing():
        index, _, _ = review_queue[current]
        edit_case(window, broker_name=broker_case(index)[0], listing=current[2])
        if window.winfo_exists():
            window.grab_set()

    ttk.Button(panel, text="Track listing", command=track_listing).pack(side="left", padx=3)
    ttk.Button(panel, text="Skip for now", command=advance).pack(side="left", padx=3)
    advance()


def search_web():
    query = selected_search()
    if query and messagebox.askokcancel(
        "Search the web",
        f"Send one search to Brave using your API plan?\n\n{query}",
        parent=root,
    ):
        run_brave(query, web_search=True)


def search():
    i=selected()
    if i is None:
        messagebox.showinfo("Search", "Select a broker first.", parent=root)
        return
    term = selected_search()
    if not term:
        return
    domain=DATA[i]["domain"].strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]+",domain):
        messagebox.showerror("Invalid domain","This directory entry needs review.")
        return
    query = f'{term} site:{domain}'
    if brave_key:
        if messagebox.askokcancel("Search with Brave", f"Send this search to Brave?\n\n{query}", parent=root):
            run_brave(query)
    else:
        open_url("https://duckduckgo.com/?" + urlencode({"q": query}))
def optout():
    i=selected()
    if i is not None:
        open_url(DATA[i]["optOutUrl"])
TRACKER_GROUP = {
    "intelius.com", "instantcheckmate.com", "truthfinder.com", "ussearch.com",
}
TRACKER_STAGES = ("Ready to request", "Awaiting email verification", "Removal requested", "Removal verified")
TRACKER_ACTION = {
    "Ready to request": "Open the opt-out page and submit the request.",
    "Awaiting email verification": "Find the broker's verification email and follow its link.",
    "Removal requested": "Check the original listing after the broker has processed the request.",
    "Removal verified": "No action due.",
}
tracker_window = None


def broker_case(index):
    broker = DATA[index]
    domain = broker["domain"].strip().lower()
    if domain in TRACKER_GROUP:
        return "PeopleConnect (name-search reports)", "https://suppression.peopleconnect.us/"
    return f'{broker["company"]} ({domain})', broker.get("optOutUrl", "")


@contextmanager
def tracker_db():
    directory = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ClearTrace"
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "removals.sqlite3")) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS removal_cases (
                id INTEGER PRIMARY KEY,
                person TEXT NOT NULL,
                broker TEXT NOT NULL,
                listing TEXT NOT NULL,
                optout TEXT NOT NULL,
                stage TEXT NOT NULL,
                requested TEXT NOT NULL,
                UNIQUE (person, broker, listing)
            )
        """)
        yield db



def save_case(case_id, person, broker, listing, optout, stage):
    with tracker_db() as db:
        db.execute("BEGIN IMMEDIATE")
        if case_id is None:
            record = db.execute(
                "SELECT id, requested FROM removal_cases WHERE person = ? AND broker = ? AND listing = ?",
                (person, broker, listing),
            ).fetchone()
        else:
            record = db.execute("SELECT id, requested FROM removal_cases WHERE id = ?", (case_id,)).fetchone()
        requested = record[1] if record else ""
        if not requested and stage != TRACKER_STAGES[0]:
            requested = date.today().isoformat()
        if record:
            db.execute(
                "UPDATE removal_cases SET person=?, broker=?, listing=?, optout=?, stage=?, requested=? WHERE id=?",
                (person, broker, listing, optout, stage, requested, record[0]),
            )
        else:
            db.execute(
                "INSERT INTO removal_cases (person, broker, listing, optout, stage, requested) VALUES (?,?,?,?,?,?)",
                (person, broker, listing, optout, stage, requested),
            )


def edit_case(parent, *, broker_name="", listing="", stage="", existing=None):
    brokers = dict(broker_case(index) for index in range(len(DATA)))
    if existing:
        case_id, person, broker_name, listing, optout, stage, _ = existing
        brokers.setdefault(broker_name, optout)
    else:
        case_id, person = None, ""

    class CaseDialog(simpledialog.Dialog):
        def body(self, master):
            self.person = ttk.Entry(master, width=48)
            self.person.insert(0, person)
            self.broker = ttk.Combobox(
                master, values=sorted(brokers, key=str.casefold), width=46,
            )
            self.broker.set(broker_name)
            self.listing = ttk.Entry(master, width=48)
            self.listing.insert(0, listing)
            self.stage = ttk.Combobox(master, values=TRACKER_STAGES, state="readonly", width=46)
            self.stage.set(stage if stage in TRACKER_STAGES else TRACKER_STAGES[0])
            for row, (label, widget) in enumerate((
                ("Person (a nickname works)", self.person), ("Broker", self.broker),
                ("Original listing link (optional)", self.listing), ("Status", self.stage),
            )):
                ttk.Label(master, text=label).grid(row=row, column=0, sticky="w", padx=6, pady=4)
                widget.grid(row=row, column=1, sticky="ew", padx=6, pady=4)
            ttk.Label(master, text="Saved on this PC. The listing link may contain personal details.").grid(
                row=4, column=0, columnspan=2, sticky="w", padx=6, pady=6,
            )
            return self.person

        def validate(self):
            alias = self.person.get().strip()
            broker = self.broker.get().strip()
            url = self.listing.get().strip()
            if not alias or broker not in brokers:
                messagebox.showerror("Track removal", "Enter a person and pick a broker from the list.", parent=self)
                return False
            if url:
                try:
                    parsed = urlparse(url)
                    valid_url = parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                except ValueError:
                    valid_url = False
                if not valid_url:
                    messagebox.showerror("Track removal", "Enter an HTTPS listing link or leave it blank.", parent=self)
                    return False
            try:
                save_case(case_id, alias, broker, url, brokers[broker], self.stage.get())
            except (OSError, sqlite3.Error):
                messagebox.showerror("Track removal", "Could not save this entry. Check for an existing matching entry or try again.", parent=self)
                return False
            return True

    CaseDialog(parent, title="Track removal")


def open_tracker():
    global tracker_window
    if tracker_window and tracker_window.winfo_exists():
        tracker_window.lift()
        return
    window = tracker_window = tk.Toplevel(root)
    window.title("ClearTrace | Removal Tracker")
    window.geometry("930x410")
    panel = ttk.Frame(window, padding=12)
    panel.pack(fill="both", expand=True)
    grid = ttk.Treeview(panel, columns=("person", "broker", "stage", "date"), show="headings", selectmode="browse")
    for column, label, width in (
        ("person", "Person", 120), ("broker", "Broker", 310),
        ("stage", "Status", 220), ("date", "First requested", 120),
    ):
        grid.heading(column, text=label)
        grid.column(column, width=width)
    grid.pack(fill="both", expand=True)
    next_action = tk.StringVar(value="Select an entry to see what to do next.")
    ttk.Label(panel, textvariable=next_action).pack(anchor="w", pady=8)
    buttons = ttk.Frame(panel)
    buttons.pack(fill="x")
    cases = {}

    def load_cases():
        try:
            with tracker_db() as db:
                rows = db.execute(
                    "SELECT id, person, broker, listing, optout, stage, requested FROM removal_cases "
                    "ORDER BY stage = 'Removal verified', id DESC"
                ).fetchall()
        except (OSError, sqlite3.Error):
            messagebox.showerror("Removal Tracker", "Could not read the tracker on this PC.", parent=window)
            return
        previous = grid.selection()
        cases.clear()
        grid.delete(*grid.get_children())
        for row in rows:
            case_id, person, broker, _, _, stage, requested = row
            cases[str(case_id)] = row
            grid.insert("", "end", iid=str(case_id), values=(person, broker, stage, requested))
        if previous and previous[0] in cases:
            grid.selection_set(previous[0])
        show_action()

    def chosen_case():
        ids = grid.selection()
        return cases.get(ids[0]) if ids else None

    def show_action(event=None):
        row = chosen_case()
        next_action.set(TRACKER_ACTION[row[5]] if row else "Select an entry to see what to do next.")

    def add():
        edit_case(window)
        load_cases()

    def edit():
        row = chosen_case()
        if row:
            edit_case(window, existing=row)
            load_cases()

    def visit(column):
        row = chosen_case()
        if row and row[column]:
            open_url(row[column])
        elif row:
            messagebox.showinfo("Removal Tracker", "This entry has no link for that action.", parent=window)

    def forget():
        row = chosen_case()
        if not row or not messagebox.askyesno(
            "Remove tracker entry", "Remove this entry from the local tracker?", parent=window,
        ):
            return
        try:
            with tracker_db() as db:
                db.execute("DELETE FROM removal_cases WHERE id = ?", (row[0],))
        except (OSError, sqlite3.Error):
            messagebox.showerror("Removal Tracker", "Could not remove the entry.", parent=window)
        load_cases()

    ttk.Button(buttons, text="Remove tracker entry", command=forget).pack(side="right", padx=3)
    ttk.Button(buttons, text="Add entry", command=add).pack(side="left", padx=3)
    ttk.Button(buttons, text="Edit / change status", command=edit).pack(side="left", padx=3)
    ttk.Button(buttons, text="Open original listing", command=lambda: visit(3)).pack(side="left", padx=3)
    ttk.Button(buttons, text="Open opt-out page", command=lambda: visit(4)).pack(side="left", padx=3)
    grid.bind("<<TreeviewSelect>>", show_action)
    grid.bind("<Double-1>", lambda event: edit())
    window.bind("<FocusIn>", lambda event: load_cases() if event.widget == window else None)
    load_cases()


def track_selected():
    index = selected()
    if index is None:
        open_tracker()
        return
    edit_case(root, broker_name=broker_case(index)[0], stage=states.get(index, ""))
    open_tracker()


def reset():
    global brave_key, session_generation
    session_generation += 1
    stop_scan.set()
    searched_brokers.clear()
    review_queue.clear()
    dismissed_matches.clear()
    batch_status.set("")
    brave_key = ""
    brave_button_label.set("Connect Brave Key")
    for entry in fields.values():
        entry.delete(0, "end")
    search_mode.set(search_modes[0])
    filterbox.delete(0,"end")
    states.clear()
    status.set(STATES[0])
    refresh()
actions=ttk.Frame(frame)
actions.pack(fill="x",pady=8)
ttk.Button(actions,text="Search / recheck selected",command=search).pack(side="left",padx=3)
ttk.Button(actions,text="Open opt-out page",command=optout).pack(side="left",padx=3)
ttk.Button(actions,text="Track selected",command=track_selected).pack(side="left",padx=3)
ttk.Button(actions,text="Removal Tracker",command=open_tracker).pack(side="left",padx=3)
ttk.Button(actions,text="Clear session",command=reset).pack(side="right",padx=3)
brave_actions = ttk.Frame(frame)
brave_actions.pack(fill="x", pady=(0, 8))
ttk.Button(brave_actions, textvariable=brave_button_label, command=connect_brave).pack(side="left", padx=3)
ttk.Button(brave_actions, text="Check Brave Connection", command=lambda: run_brave("Greenville SC", connection_test=True)).pack(side="left", padx=3)
ttk.Button(brave_actions, text="Search Web", command=search_web).pack(side="left", padx=3)
ttk.Button(brave_actions, text="Search Brokers", command=scan_brokers).pack(side="left", padx=3)
ttk.Button(brave_actions, text="Review Matches", command=review_matches).pack(side="left", padx=3)
stop_button = ttk.Button(brave_actions, text="Stop Search", command=stop_scan.set, state="disabled")
stop_button.pack(side="left", padx=3)
ttk.Label(frame, textvariable=batch_status).pack(anchor="w")
review=ttk.Frame(frame)
review.pack(fill="x")
ttk.Label(review,text="Manual review status:").pack(side="left")
combo=ttk.Combobox(review,textvariable=status,values=STATES,state="readonly")
combo.pack(side="left",padx=8)
combo.bind("<<ComboboxSelected>>",save_status)
table.bind("<<TreeviewSelect>>",sync)
filterbox.bind("<KeyRelease>",refresh)
ttk.Label(frame,textvariable=summary).pack(anchor="w",pady=8)
ttk.Label(frame,text="PersProtect directory (CC BY 4.0). Opt-out links are unverified. Removal requests are manual.").pack(anchor="w")
refresh()
root.mainloop()
