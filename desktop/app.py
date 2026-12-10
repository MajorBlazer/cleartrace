import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from queue import Empty, Queue
from threading import Thread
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
root.title("ClearTrace Desktop v0.5")
root.geometry("900x650")
root.minsize(650, 480)
frame = ttk.Frame(root, padding=18)
frame.pack(fill="both", expand=True)
ttk.Label(frame, text="ClearTrace — discovery and removal", font=("Segoe UI", 20)).pack(anchor="w")
ttk.Label(frame, text="Authorized household searches only. Search terms go to your selected search provider.\nNo saved profiles or reports. Browser and external sites may retain activity.").pack(anchor="w", pady=8)
ttk.Label(frame, text="Public name or username (optional until searching)").pack(anchor="w")
seed = ttk.Entry(frame)
seed.pack(fill="x", pady=4)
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


def run_brave(query):
    global brave_busy
    if brave_busy:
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

        window = tk.Toplevel(root)
        window.title("ClearTrace | Brave Search Results")
        window.geometry("720x320")
        panel = ttk.Frame(window, padding=12)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text=f"Brave returned {len(results)} results.").pack(anchor="w")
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


def search():
    i=selected()
    term=seed.get().strip().replace('"','')
    if i is None or not term:
        messagebox.showinfo("Search","Select a broker and enter a public name or username.")
        return
    domain=DATA[i]["domain"].strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]+",domain):
        messagebox.showerror("Invalid domain","This directory entry needs review.")
        return
    query = '"' + term + '" site:' + domain
    if brave_key:
        run_brave(query)
    else:
        open_url("https://duckduckgo.com/?" + urlencode({"q": query}))
def optout():
    i=selected()
    if i is not None:
        open_url(DATA[i]["optOutUrl"])
def reset():
    global brave_key
    brave_key = ""
    brave_button_label.set("Connect Brave Key")
    seed.delete(0,"end")
    filterbox.delete(0,"end")
    states.clear()
    status.set(STATES[0])
    refresh()
actions=ttk.Frame(frame)
actions.pack(fill="x",pady=8)
ttk.Button(actions,text="Search / recheck selected",command=search).pack(side="left",padx=3)
ttk.Button(actions,text="Open opt-out page",command=optout).pack(side="left",padx=3)
ttk.Button(actions,text="Clear session",command=reset).pack(side="right",padx=3)
brave_actions = ttk.Frame(frame)
brave_actions.pack(fill="x", pady=(0, 8))
ttk.Button(brave_actions, textvariable=brave_button_label, command=connect_brave).pack(side="left", padx=3)
ttk.Button(brave_actions, text="Test Brave Search", command=lambda: run_brave("Greenville SC")).pack(side="left", padx=3)
review=ttk.Frame(frame)
review.pack(fill="x")
ttk.Label(review,text="Manual review status:").pack(side="left")
combo=ttk.Combobox(review,textvariable=status,values=STATES,state="readonly")
combo.pack(side="left",padx=8)
combo.bind("<<ComboboxSelected>>",save_status)
table.bind("<<TreeviewSelect>>",sync)
filterbox.bind("<KeyRelease>",refresh)
ttk.Label(frame,textvariable=summary).pack(anchor="w",pady=8)
ttk.Label(frame,text="PersProtect directory (CC BY 4.0). Links unverified. No automated scanning or removal.").pack(anchor="w")
refresh()
root.mainloop()
