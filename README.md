# KSeFDownloader

Windows desktop app (Python 3.11 + PySide6) for browsing, downloading, previewing
and exporting invoices from the Polish **KSeF 2.0** API.

## Features

- Real KSeF 2.0 token authentication flow
  - `/auth/challenge` → public key fetch → RSA-OAEP(SHA-256) encryption of
    `token|timestampMs` → `/auth/ksef-token` → poll → `/auth/token/redeem`
    → refresh via `/auth/token/refresh`
- Invoice metadata query (`/invoices/query/metadata`) with role → `subjectType`
  mapping, pagination and retries
- XML invoice download (`/invoices/ksef/{ksefNumber}`) organized into
  `downloads/YYYY-MM/` folders
- FA XML parsing (FA‑2/FA‑3 compatible via local-name matching)
- HTML invoice preview opened in the system default browser
- Excel export (metadata + optional line items) via openpyxl
- Modern dark business UI (PySide6), with log panel and invoice detail summary
- Persistent local settings (JSON) and session tokens
- Windows EXE build via PyInstaller

## Requirements

- Python **3.11+** (Windows)
- Internet access to `ksef.mf.gov.pl` / `ksef-test.mf.gov.pl`
- A KSeF 2.0 token for the target company (generated in KSeF portal)

## Install & run (development)

```cmd
py -3 -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

Or simply run:

```cmd
run_windows.bat
```

The script creates a venv (if missing), installs dependencies and launches the
GUI.

## Build a Windows EXE

```cmd
build_windows.bat
```

The resulting binary lives at:

```
dist\KSeFDownloader\KSeFDownloader.exe
```

PyInstaller ships the preview template (`templates/invoice_preview.html`) and
all required libraries.

## Using the app

1. Pick **Environment** (Test or Production).
2. Fill **Company NIP** (10 digits).
3. Paste the **KSeF Token** and click **Authenticate**.
4. Choose **Role** (All / Seller / Buyer), a **date range** and optionally a
   **download folder**.
5. Click **Load invoices** to fetch metadata.
6. Select invoices via checkboxes or row selection and use:
   - **Preview selected** – generates HTML and opens it in the browser
   - **Download selected** / **Download all** – saves XML files
   - **Export selected to Excel** / **Export current view to Excel** – writes `.xlsx`

### Role → subjectType mapping

| UI role | KSeF subjectType                      |
|---------|---------------------------------------|
| Seller  | Subject2 + SubjectAuthorized          |
| Buyer   | Subject1 + SubjectAuthorized          |
| All     | Subject1 + Subject2 + SubjectAuthorized |

Invoice direction is also inferred from the XML — if the company NIP matches
the seller NIP, the invoice is SELL; if it matches the buyer NIP, it is BUY.

## Where files are saved

- **Downloaded invoices**: `./downloads/YYYY-MM/<KSeF-number>.xml` by default
  (configurable via the **Download folder** field).
- **App settings**: `%APPDATA%\KSeFDownloader\settings.json`.
- **Session tokens**: `%APPDATA%\KSeFDownloader\session.json` (chmod 600 on
  POSIX; kept locally on the user's machine).
- **Logs**: `%APPDATA%\KSeFDownloader\logs\ksef-downloader.log`.

## Project layout

```
app.py                     # entry point
ksef_client.py             # KSeF 2.0 REST client
parser.py                  # FA XML parser
preview.py                 # HTML preview renderer
export.py                  # Excel export (openpyxl)
config.py                  # settings + session persistence
models.py                  # dataclasses and constants
ui/
  main_window.py           # PySide6 main window
  styles.py                # dark business stylesheet
  workers.py               # QThread workers
templates/
  invoice_preview.html     # Jinja2 preview template
assets/                    # app icons and static assets
requirements.txt
KSeFDownloader.spec        # PyInstaller spec
run_windows.bat
build_windows.bat
```

## Notes & assumptions

- KSeF 2.0 is still evolving — the client uses lenient field names (e.g. both
  `accessToken` and `access_token`) so minor schema changes won't break auth.
- Tokens are generated in the official KSeF portal; no private key material is
  produced by this app. Public key for encryption is fetched from
  `/security/public-key-certificates`.
- On HTTP 429, the client honours `Retry-After` and falls back to exponential
  backoff with jitter.
- Preview rendering is done locally from the XML — no content is ever uploaded
  to third-party services.
