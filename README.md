<p align="center">
  <img src="assets/banner.svg" alt="Windows Agent — rajeshshop.in Digital Seva Kendra" width="100%">
</p>

<p align="center">
  <strong>The shop-PC agent for <a href="https://rajeshshop.in">rajeshshop.in</a></strong><br>
  Orders come in on WhatsApp and the website, print at the counter, and customers collect.
</p>

<p align="center">
  <a href="https://github.com/dskmadargachi/windows-agent/releases/latest"><strong>Download the latest release</strong></a>
  ·
  <a href="https://rajeshshop.in">rajeshshop.in</a>
</p>

---

<img src="assets/features.svg" alt="What it does — live print queue, WhatsApp bot, passport and ID/PVC, scanner, Wi-Fi share, counter and tray" width="100%">

- **WhatsApp + Telegram orders** — the customer sends a PDF or photo first, the bot replies with options and price, the customer pays by UPI or at the counter, and the order enters the live queue. It runs on **Baileys**, linked like WhatsApp Web — no WhatsApp Business API and no per-message cost.
- **Signed PDFs verified** — digitally signed PDFs (e-Aadhaar and similar) are verified and stamped with a signature badge before printing.
- **Cash never auto-prints** — a cash order prints only after the owner confirms cash received. P2P orders always go first.
- **Customer Wi-Fi Send** — a customer on the shop Wi-Fi sends files from the phone with no internet; the owner taps **Accept/Reject** first and files transfer only after Accept.
- **Passport, ID/PVC, scanner, counter** — passport photo sheets with AI background change, ID front/back sheets, PVC cards, scanning, manual counter orders and a 60-minute reprint hold.
- **Tray icon + auto update** — the Agent sits in the Windows tray and updates itself from GitHub Releases.

<img src="assets/flow.svg" alt="How an order flows — customer sends, bot replies, queue prints, collect at counter" width="100%">

---

<img src="assets/cyber-tools.svg" alt="Cyber Tools — 20 offline counter tools" width="100%">

The **Cyber Tools** tab (v2.43) puts 20 offline counter tools inside the Agent. Each tool loads only when opened and heavy work runs off the main thread, so the live queue, WhatsApp bot and printing never stall.

| Tool | What it does |
| --- | --- |
| **Print** | B&W, colour, duplex |
| **Scan** | Installed scanner, multi-page PDF |
| **PVC Tool** | Auto-crop ID front/back for PVC printing |
| **Auto ID Card** | Front/back on A4, large and small |
| **E Sign** | Verify signed PDFs, badge-stamped copy, original untouched |
| **Auto Crop** | Photo/scan to a clean, straight PDF, front/back |
| **Portal PDF — Under 500 KB** | Merge mixed photos/PDF/Word and fit under 500 KB |
| **PDF Editor** | Click text and change it, matching font and place |
| **Edit Screenshot** | Click text in a picture and replace it |
| **Photo Print** | Passport-photo sheets with AI background change |
| **Photo & Sign** | Exact pixel/cm/inch size and exact KB, white background option |
| **PAN Tool** | Photo and signature auto-size, form assembly, auto-compress |
| **Merge Tool** | Mixed files into one PDF |
| **Compress** | PDF/image down to a target size |
| **Convert** | JPG, PNG, PDF, Word, Excel |
| **Mini Print** | 2–16 pages per sheet |
| **QR Generator** | PNG, JPG, SVG |
| **Resume Maker** | Templates, live preview, PDF + Word, find by mobile number |
| **Bill Maker** | Invoice templates, saved shop details, UPI QR, print/PDF |
| **Screen Recording** | Record the screen, with hide-private-areas option |

Plain limits, stated honestly:

- Screen recording captures picture only, **no sound**.
- Old `.doc` / `.xls` files need LibreOffice installed; PDF → Word layout is close, not exact.
- E Sign verification needs the Node.js bot setup (below).

---

## v2.76

Tight Aadhaar crop on table backgrounds: a card-like (bright/low-saturation) projection detector plus an edge-density detector find the card on a wood table at any position/scale (landscape card in a portrait photo included); a crop covering >85% of the frame is rejected unless the photo is already card-filled, and an untight box is never used as a "best crop" - Gemini, both local methods and a stricter Gemini retry run before a flagged original fallback. Certificate photo white background is now corner/border pixel-verified, `passport_sheet.py` ships in the release zip (its absence was why the background did not become white on the PC; the GUI also extracts its bundled copy), and a flood-fill fallback whitens plain backgrounds when rembg cannot run - otherwise the original photo goes with a truthful warning naming the reason. See `CHANGES.md`.

## v2.75

Certificate image pipeline is pixel-checked at every stage: a black/blank crop or photo is rejected and the next route is tried (other crop, then the original full frame); the photo is white-background only when the background-removed output is a real photo, otherwise the original photo is sent with a clear warning. See `CHANGES.md`.

## v2.74

Certificate bundles are gate-checked (exactly Aadhaar front + back + photo, name read) before any PDF/portal step; the Worker alone sends the file-count message (Agent fallback ack only if the Worker POST fails); owner Telegram gets the processed PDF + white-background photo; portal fill is claimed only after the form is detected and fields are filled. See `CHANGES.md`.

## Install / update on the shop PC

1. In the Agent, use **Check for Update** — or download `WindowsAgent.zip` from the [latest release](https://github.com/dskmadargachi/windows-agent/releases/latest) and unzip it.
2. Install **over the previous version**. Never uninstall.
3. **Never touch** `config.env`, `.wa-session\` or `node_modules\` — WhatsApp stays connected and settings stay as they were.
4. Start the Agent. The tray icon shows it is running.

> **One-time setup:** the WhatsApp bot needs **Node.js 18+** installed once on the PC, and `npm install` once in the agent folder. Everything else is in the package. It is not a Docker setup and needs no server.

Every push to `main` builds **WindowsAgent.exe** on GitHub Actions (Windows runner + PyInstaller, onefile) and publishes it to Releases for the in-app updater.

## Run from source (optional)

```
py -m pip install -r requirements.txt
py printer_agent_gui.py
```

## Files

| File | What it does |
| --- | --- |
| `printer_agent_gui.py` | Agent app (UI, printing, queue, counter, Cyber Tools) |
| `local-print-server.js` | WhatsApp/Telegram bot + print server |
| `wa-baileys.js` | WhatsApp connection (Baileys) |
| `sig-verify.js` | Signed-PDF verify + badge stamp |
| `pdf-verify-core.js`, `pdf-trust-store.js` | Signature verification core + CCA trust store |
| `passport_sheet.py` | Passport photo sheet builder |
| `pay-card.js` | UPI QR pay card |
| `assets/` | App icon and README graphics |
| `BUILD_EXE.bat` | Local EXE build (GitHub Actions does this automatically) |

Secrets (`config.env`, the WhatsApp session) are never committed; see `.gitignore`.

---

<p align="center"><strong>Windows Agent · by rajeshshop.in</strong></p>
