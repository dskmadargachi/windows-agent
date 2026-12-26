Windows Agent v2.76 - tight Aadhaar crop on table backgrounds (card-like + edge projection, >85% frame crop rejected unless already card-filled, no untight best-crop) and verified white-background certificate photo (passport_sheet.py now in the zip + GUI extracts bundled copy, corner-white check, flood-fill plain-background fallback, truthful reason when it cannot whiten). v2.75 - certificate image pipeline pixel-checked (black/blank never passes; truthful original-photo fallback). v2.74 - certificate gate (front+back+photo+name or stop+owner alert), Worker sole count sender (fallback ack only on POST failure), tight-crop validation, photo white-bg via passport ensure_rembg then <100KB hard-verified, persistent Telegram bundle dedupe (ack after delivery recorded), portal claim only after form detected + fields filled. Menu 4/5 unchanged, captcha/OTP/Submit manual. See CHANGES.md.

Windows Agent v2.10 - real Live Queue previews: WhatsApp/Telegram/web image + PDF first-page thumbnails (PyMuPDF bundled), multi-file grouped box with stacked effect, mini-thumb grid and +N badge.

Windows Agent v2.8 - Counter redesigned like the website (today stat cards, statement, bot status, suggestion read/delete, no top header), Update button beside Settings, faster WhatsApp intake + Live Queue (instant ack fire-and-forget, parallel download, 2s queue refresh).

Windows Agent v2.7 - NATIVE Counter tab (no web page load): announcement send/clear, manual document/photo print, prices editor (A3 highlighted), shop rules, visitors, suggestions, WhatsApp restart, remove-all. Web counter button kept for Manual Studio passport/ID/scanner.

Windows Agent v2.6 - Live Queue: newest order first, print-complete at bottom; yesterday's finished orders + collections auto-clear at midnight (IST). Unfinished orders stay until done.

Windows Agent v2.5 - tray menu: Pause Printing, Shop Closed toggle, Open Counter/Website/Agent Folder, Download Latest EXE.

Windows Agent v2.4 - signature tick 20% smaller (matches website badge).
Install from v2.3: replace sig-verify.js + printer_agent_gui.py (BUILD_EXE.bat optional). Keep config/session/node_modules.

Windows Agent v2.3 - WhatsApp instant reply fix
- WhatsApp file now gets an INSTANT "file received" reply before download/
  verify/upload (Telegram already had it, WhatsApp did not - customers met
  silence). Batch files: one ack per 8 seconds per customer.
- One customer's slow file no longer blocks other customers (per-chat queue).
- Download/contact/signature-verify timeouts; download or order failure now
  replies to the customer instead of silence.
Install from v2.2: replace local-print-server.js + sig-verify.js +
printer_agent_gui.py (BUILD_EXE.bat optional). Keep config/session/node_modules.
From v2.1 or older: also add pdf-verify-core.js + pdf-trust-store.js (v2.2 files).

rajeshshop.in - Windows Agent update (v2.2)
================================================================

What changed in v2.2
------------------------------------------
Signed PDFs (e-Aadhaar, ration card, birth certificate...)
are now verified by the Agent itself, with the same badge
as the website: transparent, no square border, heading
on one line ("Signature valid" / "Signature Not Verified"
/ "Signature Invalid"), tick centred behind the text.

- WhatsApp / Telegram: when a customer sends a signed
  PDF, the bot verifies it, stamps the badge onto the
  printable copy, and tells the customer the result in
  Bengali + English. Password-protected signed PDFs work
  through the existing password question: the original
  file is verified with that password, and the badge is
  stamped on the unlocked copy.
- Website / P2P / counter document orders: the badge is
  stamped at print time in the Agent.
- Fail-open: if anything goes wrong, the original file
  prints exactly as before. Orders are never blocked,
  cash orders still never auto-print, P2P stays first.
- Normal (unsigned) PDFs are untouched.

How to install (1 minute) - folder: therajesh\print-agent
-----------------------------------------------------------
1. Quit the running agent completely (tray icon -> Quit).
2. Replace these files in print-agent with the ones in
   this zip:
      printer_agent_gui.py
      local-print-server.js
   And ADD these three new files next to them:
      sig-verify.js
      pdf-verify-core.js
      pdf-trust-store.js
   (BUILD_EXE.bat is also updated to say v2.2 - replace
   it too if you like.)
3. Keep everything else - do NOT delete:
      config.env            (your Agent key lives here)
      config                (your settings folder, if present)
      .wa-session           (WhatsApp login)
      node_modules, SumatraPDF.exe, qpdf, icons, bak
   No new npm packages are needed (pdf-lib and the canvas
   library are already in node_modules).
4. If you use the .exe: run BUILD_EXE.bat to rebuild, then
   run the new WindowsAgent.exe.
   If you run with Python, just start it again.
5. Check: send a signed PDF (e-Aadhaar) to the shop
   WhatsApp. The bot should reply that the signature is
   verified, and the print should carry the badge.

Everything from v2.1 stays (dark Scan-to-Print poster,
Tools / Dependencies check, passport page count, Sync
button, Offline flap fix, Counter tab fix, Telegram
buttons + #TG- token, thumbnails, printer profiles,
pay card, P2P first, English-only interface).

----------------------------------------------------------------
Previous update (v2.1), for reference:


What changed in v2.1
------------------------------------------
1. The "Scan to Print" poster card in the left sidebar is
   now dark, matching the black sidebar theme (charcoal
   card, orange top edge, light text). It no longer looks
   like a bright white card. Only a small white pad stays
   immediately around the QR code itself, so customers can
   still scan it reliably from the screen. Clicking the
   poster still opens the big QR with the
   "Open / Print poster" button, and on short windows it
   still shrinks / hides so Pause always stays visible.
2. New "Tools / Dependencies" button in the left sidebar,
   just below Settings. It checks everything this agent
   needs on this PC and shows Installed / Missing for
   each one, with its version or folder:
     Required: Edge WebView2 Runtime, Agent app parts,
       SumatraPDF, Printer(s), Node.js, WhatsApp parts
       (Baileys + packages)
     Optional: QPDF (password PDFs), Python, rembg +
       onnxruntime (passport background removal),
       LibreOffice (Word/Excel/PowerPoint), PyMuPDF
       (PDF thumbnails), OpenCV (face crop)
   Checking never interrupts printing, P2P or WhatsApp.
   If something is missing, its "Download / Install"
   button first explains exactly what will happen and
   asks you to confirm - then it either opens the
   official download page, runs INSTALL_QPDF.bat if it
   is in the folder, or installs the package for you
   (npm / pip). Nothing is downloaded silently. After
   installing, press Recheck to see the new status.

Everything from v2.0 stays (passport page count fixed,
Sync button next to "Last sync", Offline flap fix,
Counter tab fix, Telegram buttons + #TG- token, WhatsApp
status, thumbnails, printer profiles, pay card, P2P
first, English-only interface, Pause button bottom-left).

How to install (1 minute) - folder: therajesh\print-agent
-----------------------------------------------------------
1. Quit the running agent completely (tray icon -> Quit).
2. Replace ONLY this one file in print-agent with the one
   in this zip:
      printer_agent_gui.py
   (BUILD_EXE.bat is also updated to say v2.1 - replace it
   too if you like. No other file changed in this update,
   so local-print-server.js does not need replacing.
   If you are coming from v1.9 or older, replace
   local-print-server.js from this zip as well, so you
   also get the v2.0 fixes.)
3. Keep everything else - do NOT delete:
      config.env            (your Agent key lives here)
      config                (your settings folder, if present)
      .wa-session           (WhatsApp login)
      node_modules, SumatraPDF.exe, qpdf, icons, bak
   Your settings and printer profiles stay as they are.
4. If you use the .exe: run BUILD_EXE.bat to rebuild, then
   run the new WindowsAgent.exe.
   If you run with Python, just start it again.
5. Check: the Scan to Print poster in the left sidebar is
   now dark like the rest of the sidebar, with the QR on a
   small white pad. Scan it once with your phone - it
   should open rajeshshop.in.
6. Then press "Tools / Dependencies" (below Settings) and
   see the list. Everything Required should say
   Installed. If anything says Missing, press its
   Download / Install button, read the note, confirm,
   and press Recheck when it finishes.
