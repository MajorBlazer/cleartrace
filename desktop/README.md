# ClearTrace Desktop

ClearTrace uses Python 3.10+ with Tkinter and the Python standard library. On Windows, install Python with the Python launcher and Tcl/Tk, then double-click `launch.bat`. The optional `setup.bat` checks those prerequisites. On Linux with Tkinter installed, run `python3 desktop/app.py` from the repository root.

## Discover listings

1. Enter a public name or username for yourself or someone you are authorized to help. For testing, use a fictional name such as **Zinnelia Fictionvale**.
2. Click **Scan common brokers** for Spokeo, Whitepages, FastPeopleSearch, TruthFinder, and Intelius. To choose a different batch, Ctrl-click or Shift-click up to 20 directory rows and click **Scan selected**.
3. Approve sending the name and selected domains to the Brave Search API. Enter your own API key in the masked prompt or set `BRAVE_SEARCH_API_KEY` before launch. Brave may charge for each request. A batch makes at most one request per broker. [Brave Search API plans](https://brave.com/search/api/) · [Terms of service](https://api-dashboard.search.brave.com/terms-of-service)
4. Select an individual broker and click **View results**. Candidate links can include unrelated people, search landing pages, and cached or stale results. Open and review listings before identifying a match.

The directory has 439 entries. Every valid listed domain can be queried through the search index. Broker search coverage varies, especially for marketing databases, paid results, and unindexed pages. **Search selected in browser**, **Open opt-out page**, and manual review remain available without an API key.

## Request removal

Select Cognism or LiveRamp and choose **Email deletion request**. Review the exact recipient and message before you send. The request contains the entered name and the sending mailbox. Use this action for your own data. LiveRamp's email channel in ClearTrace is for UK residents. [Cognism policy, section 9](https://www.cognism.com/en/privacy-policy) · [LiveRamp UK policy](https://liveramp.com/uk/privacy/service-privacy-policy)

For email submission, configure your own authenticated mail account in the environment that launches ClearTrace.

| Variable | Value |
| --- | --- |
| `CLEARTRACE_SMTP_HOST` | Your mail provider's SMTP hostname |
| `CLEARTRACE_SMTP_PORT` | `465` for implicit TLS (default) or `587` for required STARTTLS |
| `CLEARTRACE_SMTP_FROM` | Your sending mailbox address |
| `CLEARTRACE_SMTP_USER` | SMTP username if it differs from the sending address |
| `CLEARTRACE_SMTP_PASSWORD` | Your provider-issued SMTP credential |

Use a session-scoped environment variable for the credential. For example, in the PowerShell session where you set the other variables, prompt for the credential and then launch the app.

```powershell
$env:CLEARTRACE_SMTP_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'SMTP credential' -AsSecureString)).Password
py -3 desktop/app.py
Remove-Item Env:CLEARTRACE_SMTP_PASSWORD
```

Mail-server acceptance moves the row to **Removal requested**. The broker can ask for verification or decline a request. If the connection drops during sending, check with your mail provider or broker before trying again. ClearTrace suppresses repeat submissions for accepted or uncertain requests within the session. For other brokers, open the directory's opt-out page and follow the broker's instructions.

## Verify and monitor

In **View results**, select and track a listing after confirming ownership, or add a URL you reviewed in the browser. Select the broker and scan again. The app compares the exact HTTPS URL against the latest index results.

| Listing check | Meaning |
| --- | --- |
| Indexed / Still indexed | The index returned the reviewed URL |
| Not returned by index | A complete batch response for the broker omitted the reviewed URL |
| Inconclusive | The provider failed or the result set may be incomplete |
| Indexed after a miss | The index returned the URL after a previous check omitted it |

The app queries up to 20 results per broker. Changes in ranking, indexing, or listing URLs can affect the check. To verify removal, check the original listing and look for the broker's confirmation, then record **Removal verified** manually.

Select up to 20 brokers and click **Monitor selected** to run an immediate check and repeat it every 1–30 days. **Stop monitoring** cancels future checks. **Cancel scan** stops a running batch after any in-flight request completes. Keep ClearTrace open for scheduled checks. **Clear session** or closing ClearTrace removes the schedule and the application's session data.

## Privacy and security review

- Discovery sends the entered public term and broker domain to Brave over HTTPS after approval. Requests are serial and use a fixed API endpoint. Redirects are refused so the API key and query stay on the intended route.
- Candidate URLs must use HTTPS and match the requested broker's domain or a subdomain. ClearTrace opens external links only after confirmation. A destination can redirect after your browser opens it.
- Scan results, settings entered in the GUI, and review status stay in memory. ClearTrace writes no profiles, logs, exports, or credential files. Your OS, browser, network, search provider, mail provider, and brokers can retain activity. Use public search terms and keep sensitive identifiers out of the app.
- Deletion emails go to broker-published addresses, one request at a time after approval. SMTP authentication requires verified TLS. Credentials and raw provider errors stay out of the UI. Scheduled jobs perform discovery checks only.

## Development and validation

The scanner uses the documented Brave Web Search API. Broker forms that require CAPTCHA, login, or email or phone verification are completed in the browser. ClearTrace reuses the existing PersProtect CC BY 4.0 directory and uses Python's HTTPS, email, and SMTP libraries. [API reference](https://api-dashboard.search.brave.com/api-reference/web/search/get) · [Broker data notice](BROKER-DATA-NOTICE.md)

| Project reviewed | Approach and licensing |
| --- | --- |
| [Scrubbr](https://github.com/jamessk22/Scrubbr) | MIT. Local broker catalog, Playwright selectors, SMTP, and mailbox tracking. Its handling of incomplete results informed how ClearTrace reports checks. |
| [Afaro](https://github.com/afaro-ai/afaro) | MIT. Broker-specific browser workflows with approval gates and manual verification steps. |
| [OpenOptOut](https://github.com/rlnunez/OpenOptOut) | AGPL v3. Self-hosted service with workers and broker plugins. |
| [Big Ass Data Broker Opt-Out List](https://github.com/yaelwrites/Big-Ass-Data-Broker-Opt-Out-List) | CC BY-NC-SA. References for manual workflows and the limits of broker removal. |

Run the tests from `desktop` with `python -m unittest discover -s tests -v`. All 16 tests passed on Linux with Xvfb using fictional identities and controlled provider and mail responses. Separate loopback checks exercised HTTP response handling, redirect refusal, and authenticated TLS mail delivery. Tkinter workflow tests require a display.

The current milestone covers index-based discovery, email submission to two documented channels, and session-based rechecks. Live authenticated Brave coverage, real broker delivery and deletion outcomes, and physical Windows testing remain unverified. Direct broker verification and automated form submission depend on the broker providing a supported interface.
