import tkinter as tk
from tkinter import ttk, messagebox
from urllib.parse import urlencode
import threading
import queue
from playwright.sync_api import sync_playwright

SOURCES = ["spokeo.com", "whitepages.com", "fastpeoplesearch.com", "truthfinder.com", "intelius.com"]
events = queue.Queue()
def scan(term):
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            try:
                context = browser.new_context(accept_downloads=False)
                page = context.new_page()
                for domain in SOURCES:
                    try:
                        page.goto("https://www.google.com/search?" + urlencode({"q": '"' + term.replace('"', '') + '" site:' + domain}), wait_until="domcontentloaded", timeout=25000)
                        page.wait_for_timeout(1500)
                        if "sorry" in page.url or page.locator("iframe[src*='recaptcha']").count():
                            events.put(("line", domain + ": blocked by provider; scan stopped."))
                            break
                        links = page.locator("a:has(h3)").all()
                        found = 0
                        for link in links:
                            from urllib.parse import urlparse
                            href = link.get_attribute("href") or ""
                            host = urlparse(href).hostname or ""
                            if host == domain or host.endswith("." + domain):
                                events.put(("line", link.inner_text() + "\n" + href))
                                found += 1
                        if not found:
                            events.put(("line", domain + ": no extractable results; absence is not verified."))
                        page.wait_for_timeout(2000)
                    except Exception:
                        events.put(("line", domain + ": search unavailable; absence is not verified."))
                context.close()
            finally:
                browser.close()
    except Exception as exc:
        events.put(("line", "Browser could not complete scan: " + type(exc).__name__))
    finally:
        events.put(("done", ""))

root = tk.Tk()
root.title("ClearTrace Desktop — experimental discovery")
root.geometry("760x560")
frame = ttk.Frame(root, padding=18)
frame.pack(fill="both", expand=True)
ttk.Label(frame, text="ClearTrace Desktop", font=("Segoe UI", 22)).pack(anchor="w")
ttk.Label(frame, text="Authorized self/household searches only. Use a fictional name for testing.").pack(anchor="w")
ttk.Label(frame, text="Google receives search terms. No application database or saved reports.\nProvider restrictions may prevent automated results.", wraplength=680).pack(anchor="w", pady=8)
entry = ttk.Entry(frame)
entry.pack(fill="x", pady=8)
output = tk.Text(frame, wrap="word")
def start():
    term = entry.get().strip()
    if not term:
        return
    if not messagebox.askyesno("External search", "Send this public search term to Google for five source searches?"):
        return
    output.delete("1.0", "end")
    button.config(state="disabled")
    clear.config(state="disabled")
    threading.Thread(target=scan, args=(term,), daemon=True).start()
def reset():
    entry.delete(0, "end")
    output.delete("1.0", "end")
button = ttk.Button(frame, text="Run experimental scan", command=start)
button.pack(anchor="w")
clear = ttk.Button(frame, text="Clear session", command=reset)
clear.pack(anchor="w", pady=4)
output.pack(fill="both", expand=True, pady=8)
def poll():
    while not events.empty():
        kind, value = events.get()
        if kind == "done":
            button.config(state="normal")
            clear.config(state="normal")
            output.insert("end", "\nScan ended. Results are unverified potential matches.\n")
        else:
            output.insert("end", value + "\n\n")
    root.after(100, poll)
poll()
root.mainloop()
