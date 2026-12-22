# Windows Agent — rajeshshop.in

Shop-PC agent for [rajeshshop.in](https://rajeshshop.in) (Digital Seva Kendra · Instant Print Studio).

- WhatsApp (Baileys) + Telegram customer orders → website → silent auto-print
- Web / P2P / counter Manual orders print at the counter printer
- Digitally signed PDFs (e-Aadhaar etc.) verified, signature badge stamped before print
- Passport photo sheets, ID/PVC, A3, printer profiles, reprint hold 60 minutes
- Cash orders never auto-print before "Cash Received"; P2P always first priority
- Customer Wi-Fi Send (v2.36): Wi-Fi Share tab QR → customer on shop Wi-Fi sends files (no internet) to `Downloads\RajeshShare\Customer\<name-date>`; token link, LAN-only, 200 MB/file; `wifi_send` LAN URL rides the presence heartbeat for rajeshshop.in's Wi-Fi Send button
- v2.37: customer Wi-Fi Send page redesigned to match rajeshshop.in/wifi (cream/ink/orange, SVG icons, Bengali/English toggle); **no size limit** — unlimited file size, streamed chunk-by-chunk to disk (never held in RAM)
- v2.39: WhatsApp photo blank-print fix — customer photos are decoded (EXIF upright, transparency on white, CMYK/WebP/PNG handled) and printed as a clean PDF page (4x6: clean re-encoded JPEG), never raw image bytes to SumatraPDF/printer; unreadable photo gives a clear error instead of blank paper.
- v2.38: customer send needs owner confirmation — tapping Send only sends a request; the Agent pops up with **Accept/Reject** (customer name + file list) and files transfer only after Accept. Reject = no files, customer sees rejected; customer waits on a pending screen (5-minute expiry, cancel button). Uploads without an accepted request are refused.

## Automatic EXE build

Every push to `main` builds **WindowsAgent.exe** on GitHub Actions
(`.github/workflows/build-exe.yml`, Windows runner + PyInstaller, same flags as
`BUILD_EXE.bat`). Download it from the **Actions** tab → latest green run →
artifact **WindowsAgent** (EXE + full package zip).

## Install / update on the shop PC

1. Download the artifact, unzip.
2. Replace `WindowsAgent.exe` and the `.js` files in the agent folder.
3. **Never touch** `config.env`, `.wa-session\` or `node_modules\`.
4. Start the agent; WhatsApp stays connected, settings stay as they were.

## Run from source (optional)

```
py -m pip install -r requirements.txt
py printer_agent_gui.py
```

WhatsApp bot needs Node.js 18+ and `npm install` once in this folder.

## Files

| File | What it does |
| --- | --- |
| `printer_agent_gui.py` | Agent app (UI, printing, P2P receiver, counter) |
| `local-print-server.js` | WhatsApp/Telegram bot + print server |
| `wa-baileys.js` | WhatsApp connection (Baileys) |
| `sig-verify.js` | Signed-PDF verify + badge stamp |
| `pdf-verify-core.js`, `pdf-trust-store.js` | Signature verification core + CCA trust store |
| `passport_sheet.py` | Passport photo sheet builder |
| `pay-card.js` | UPI QR pay card |
| `BUILD_EXE.bat` | Local EXE build (GitHub Actions does this automatically) |

Private repository — shop use only. Secrets (`config.env`, WhatsApp session)
are never committed; see `.gitignore`.
