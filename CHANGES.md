# Windows Agent changes

## v2.92 (2027-01-02) — photo preview toggle in WhatsApp tab
- "Send photo preview to customer before payment" moved from Settings
  to WhatsApp & Telegram tab: new "Photo Preview to Customer" card
  right of WhatsApp Bot & Connection (fills the empty space, tidy
  7+5 / 7+5 grid). Same preview_on config key, default OFF, switch
  saves instantly. Duplicate checkbox removed from Settings.

## v2.91 (2027-01-02) — Live Queue owner choice + final-sheet Preview + sharp preview
- Live Queue: customer has not selected on WhatsApp -> owner selects
  1 B&W / 2 Color / 3 Passport, then size 1-5, from the queue card
  (POST /api/admin/wa-choice, same flow as customer reply).
- Preview shows the FINAL passport sheet as it will print (same cached
  sheet as print), not the raw photo, once passport/size is chosen.
- Preview rendering sharper: hi-res 2400px, higher JPEG quality,
  PDF zoom up to 4.5x.

## v2.90 (2027-01-02) — borderless printer exact size
- Rajesh printer is borderless: when driver reports hard margin 0,
  sheet prints at exact full-page size, no extra 0.08in safe inset
  (was shrinking sheet to ~96%, boxes smaller than nominal).
  Safe inset now applies only when a real hard margin exists.

## v2.89 (2027-01-02) — passport: background people cleared, batch, default 12 sheet one-click Print
- Background removal now keeps ONLY the main subject: OpenCV GrabCut
  inside the rembg alpha (main face/hair/torso sure-FG; other faces,
  edge foreground and silhouette cap sure/probable-BG), main-face
  component kept, neck remnants cleared, shoulder notch filled.
  opencv-python-headless<5 installs with rembg. Geodesic fallback.
- Sheet: gap 24px -> 12px (1mm), ~4.7mm safe edge margin, box nominal
  size unchanged (30x35mm 354x413px, 12/sheet), no cut bottom row.
  Print origin fixed: safe inset + hard margin (was clipping/shrinking).
- Batch: every portrait in the order gets its own sheet(s), built
  together, cached; preview (toggle ON) sends every full sheet image;
  print/P2P print every sheet. One order, one payment (website V12.52).
- Flow: arrival = no removal. Customer selects 3 (passport) ->
  background auto-removes + default 12-photo sheet built at once;
  order card button "Print 12-Photo Sheet" prints in one click.
  Customer size selection rebuilds that size; 5 = full photo original.

## v2.88 (2027-01-01) — WhatsApp HD photo counted twice: fixed
- A photo sent with WhatsApp's HD toggle arrives as two messages (standard
  copy + HD copy, different message ids, HD linked by messageAssociation
  HD_IMAGE_DUAL_UPLOAD). Both were counted, so one HD photo showed as 2.
- Now the pair merges into ONE file in the batch, keeping the larger HD
  copy for print quality. Normal photos unchanged; an intentional resend
  still counts as a new print. Album photos still count separately.

## v2.87 (2027-01-01) — WhatsApp photo preview toggle (default OFF)
- Settings: "Send photo preview to customer before payment" checkbox, default OFF.
  Off = customer gets no preview/confirm step, size goes straight to payment.
  Rajesh can turn it ON; the toggle rides the presence heartbeat (preview_on)
  and the website (V12.51) only then asks for a preview.
- Passport sizes: background auto-removed, no option. Full photo: original kept.

## v2.84 (2026-12-31) — pikepdf/qpdf PDF engine + missing buttons + passport print fix + Joint/Rotate/Crop
- New fast/light PDF engine inside the EXE: pikepdf (MPL-2.0, wraps qpdf;
  official PyPI wheel ~3.9 MB; lxml excluded to stay light). Same tool
  list, same design/icons, English UI. Merge (all-PDF), Split, Rotate,
  Lock/Unlock (AES-256), Watermark (overlay merge), Convert PDF->PDF
  (repair + optimise) and Print page-extract now run lossless through
  qpdf first — text, links and bookmarks kept, damaged PDFs repaired.
  Compress / Portal PDF try a lossless qpdf recompression first (text
  stays sharp) before any rasterising. Every PDF save tries the lossless
  squeeze and keeps it only when smaller. If pikepdf is missing/fails,
  each tool falls back to the proven PyMuPDF path automatically.
  E Sign unchanged (signed PDFs are never rewritten).
- Missing buttons fixed on every Cyber Tool: Back ("← All tools") is now
  on the LEFT; every result has Open + Save as… + Print, multi-results
  get Save all…, the saved-in folder is shown with Open folder; every
  tool gets Clear / Reset; running jobs get a Cancel button; file lists
  get Clear all files. Print and Mini Print gained the missing PDF
  password field; PDF Editor gained Previous/Next page + Clear
  corrections; Scan gained Clear pages; E Sign now previews the PDF
  even when there is no signature; Lock/Unlock now previews the result.
- Passport print cut-off fixed: the 4x6 GDI photo path drew edge-to-edge
  into the printer's unprintable hard margin, clipping outer photos.
  It now fits inside the printable area (hard margin + safety inset).
  Photo Print sheets use passport_sheet's own layout (25x35 no longer
  overflows a landscape sheet); Print result sends passport/joint
  sheets to 4x6 photo paper instead of shrinking them onto A4.
- Photo Print: Joint photo (two people side by side in one passport
  photo, own rotate/crop for the second person). Photo Print and
  Photo & Sign: Rotate 90/180/270, fine straighten, crop zoom +
  move X/Y, with Preview photo before making the sheet/file.
- Install over the previous version, never uninstall; config and
  .wa-session untouched. PC proof pending: update, check version
  v2.84, Merge/Split/Rotate/Lock/Watermark a sample PDF, Save as…,
  passport sheet print (nothing cut), Joint photo, Rotate/Crop.

## v2.83 (2026-12-30) — missing icons fixed everywhere (UI only)
- Root cause of the blank slots in Rajesh's v2.82 screenshot: the flat
  redesign removed gradient background-images but left white icon colour
  on tiles whose only background was that gradient (4 Live Queue KPI
  tiles, 4 WhatsApp KPI tiles, on-switches, job/section accent bars =
  white on white), and emoji stripped from JS label strings left empty
  slots (empty-queue box, sidebar sound/theme buttons whose SVG was
  overwritten with ""). Viewer icon box was never filled; printer
  profile icons relied on emoji (passport/ID had no SVG mapping).
- Fix at the root: every icon tile (KPI, counter KPI, card heads, rule
  rows, printer profiles, cyber tiles, viewer) now has an explicit flat
  tint background + contrasting icon colour in light AND dark; switches
  and accent bars restored flat; empty queue shows inbox/key/alert icon;
  sound = bell/bell-off and theme = moon/sun swap as SVG; pause/play,
  update, WhatsApp start/stop, pay badge, favourite star, viewer
  chevrons/zoom/rotate, header pills (Auto-Print/Shop/Sound/printer)
  and counter KPI icons added as modern Lucide-style stroke SVG
  (1.75 stroke, currentColor, no emoji UI icons). UPI KPI icon is now
  the rupee coin. Sidebar brand header resized so the v2.83 badge is
  never cut off at the edge.
- All ids, handlers, endpoints and logic unchanged; customer Bengali
  WhatsApp messages untouched; config/.wa-session untouched; install
  over previous version, never uninstall. English-only owner UI.
- PC proof pending: install over, check Live Queue KPI icons, empty
  queue icon, sound/theme buttons and the version badge, then every
  tab light+dark.

## v2.82 (2026-12-30) — GUI audit, redesign, button reorder (UI only)
- Audit with ui-ux-pro-max + unslop + hallmark + website_release_qa + EGM:
  emoji button/card icons, gradient/glow/blur layers, uneven radii,
  tracked uppercase labels, missing keyboard focus ring, icon-only
  buttons without aria-labels.
- Fixes together: emoji icons removed from owner UI (professional SVG
  icon set kept/extended to KPI + card heads), flat premium layer
  (no gradients/glow/blur/shine), one radius family, 40-44px controls,
  sentence-case labels, visible :focus-visible ring, aria-labels,
  tabular numbers, prefers-reduced-motion. Brand orange kept, both
  light and dark themes.
- Buttons reordered by daily use: sidebar Sync Now before Pause
  Printing; header Auto-Print before Shop before Sound. All ids,
  handlers, endpoints and logic unchanged; config/.wa-session untouched;
  install over previous version, never uninstall.
- Customer Bengali WhatsApp messages unchanged. English-only owner UI.
- PC proof pending: install over, check every tab light+dark, queue,
  WhatsApp, printers, cyber tools, pause/sync/settings/update.

## v2.81 (2026-12-26) — PVC front recovery + Windows OCR null-array fix
- Rajesh 15:53 log (Auto): Gemini roles photo/back/photo, name EMPTY -
  the PVC front was misread as a portrait, then perceptual dedupe dropped
  it as a duplicate and recovery excluded duplicates, so front/name could
  never come back. Fixes: stronger prompt (PVC front on table/keyboard is
  FRONT never photo; name = English printed name above DOB), 1024px OCR
  images, temperature 0, focused front-only name retry when name EMPTY,
  duplicate-photo dedupe only after front+back found, and duplicates are
  recovery candidates for a missing side.
- Windows OCR crashed every image: "Cannot index into a null array"
  (rajesh-win-ocr.ps1). The AsTask bridge lookup indexed a possibly-null
  pipeline result; now a guarded loop with distinct error codes
  (WINRT_ASYNC_BRIDGE_NOT_FOUND / null operation / bitmap / result),
  same fix in the GUI Cyber OCR script.
- tests-v281.js 4/4 (exact log shape) + v280 10/10. No OCR engine exists
  in the build environment, so real Gemini/Windows OCR on his card =
  his retest proof, not claimed here.

## v2.80 (2026-12-26) — Local OCR actually reads + Local-only zero network + PVC-size PDF
- Rajesh v2.79 log: Local only read NO text, and Gemini re-classify ran
  despite Local only. Root causes fixed: (1) explicit geminiKey:'' fell
  back to the env key (`opts.geminiKey || CFG.geminiKey`) - empty is now
  respected and OCR mode is a hard guard in re-classify, crop bbox and
  remove.bg routes; Local only = zero network calls, tested.
  (2) Windows OCR used TryCreateFromUserProfileLanguages only (null when
  the profile language has no OCR pack) on a 1600px whole photo (card
  text tiny on a table), with stderr swallowed. Now en-US/en-IN/bn-IN/
  hi-IN tried explicitly, the locally cropped card is upscaled to ~2000px
  grayscale contrast-stretched first (full frame second), Tesseract
  --psm 6 when installed, and failures log the real reason.
- Multi-layout Aadhaar parser (PVC card, paper letter/e-Aadhaar, masked,
  old card): classify by cues not position; name from Name: label, line
  above DOB, letter To-block, or printed name line - wherever it is.
- Local role completion: two card-rectangle images + least card-like
  spare resolve front/back/photo without Gemini.
- Aadhaar PDF: A4 page, each cropped side placed at actual PVC card size
  85.6 x 54 mm (fitted, never stretched/full-page; exact when crop
  aspect is card-like).
- tests-v280.js 10/10 (layouts, zero-network, PDF size) + v277/v278/v279
  suites still pass. Real Windows OCR on Rajesh's PC = his retest proof.

## v2.79 (2026-12-26) — OCR mode setting + local OCR fallback (includes v2.78 field fixes)
- Settings > Connection: Certificate OCR mode - Auto (default, Gemini
  primary, local OCR fallback when Gemini has no key / quota / error /
  offline or returns incomplete), Gemini only, Local only (secure,
  nothing leaves the PC). Persisted as OCR_MODE in config.env; changing
  it restarts the WhatsApp bot like the Gemini key.
- Local OCR engine: Tesseract if installed on the PC (eng+ben, else eng),
  else Windows built-in offline OCR (Windows.Media.Ocr via PowerShell).
  Classifies front/back/photo and reads name/DOB/gender/father/pin/
  Aadhaar last4 from card text. Honest limit: no Tesseract binary is
  bundled (release zip pack list is fixed in the workflow); Windows OCR
  language depends on PC language packs - English card text is enough,
  Bengali only if that pack is installed. Local-only also blocks the
  Gemini re-classification retry.
- Includes v2.78: round income, Email ID blank, Document 3 blank.
- tests-v279.js 6/6 + tests-v278.js 7/7 (stubbed engines, dummy data).

## v2.78 (2026-12-26) — cert field fixes: round income, email blank, Document 3 blank
- Rajesh test (v2.77 mostly working): Annual Family Income random ROUND
  numbers only (60000/70000/.../120000, step 10000; a stated odd income is
  rounded to nearest 10000, clamped 60000-120000).
- Email ID stays BLANK. Root cause: label "Email Address" matched the
  /address/ pattern and was filled with the village (Madargachi). Email
  fields are now skipped outright and email words are stripped from the
  label before field matching, so village/address cannot leak there.
  WhatsApp number field still gets the WhatsApp number.
- Supporting Document 3 completely blank: no document type, no document
  number, no file upload (only first two doc selects/numbers/PDF inputs
  are touched; CDP upload capped at 2 PDF fields as a second guard).
  Documents 1+2 unchanged: Aadhaar Card, same number, Aadhaar PDF.
- tests-v278.js fake-DOM harness 7/7.

## v2.77 (2026-12-26) — cert back re-classify, duplicate portrait dedupe, fast flow
- Rajesh v2.76 test: Aadhaar back (small card on wood) classified "photo",
  same portrait repeated = extra photo x3, gate stopped a complete bundle;
  batches replied in 4-11s, Done->result ~35s with no interim message.
- Role resolution before gate: perceptual dedupe of duplicate portraits
  (keep largest); missing front/back + spare photo/other re-examined by
  local card-rectangle score, then one focused Gemini re-classification
  (back = address/QR/UIDAI, no large face; photo = large face, no card);
  extra copies never block (keep largest, warn owner). OCR prompt now
  states card-on-table is never a photo.
- Gate stop: customer WhatsApp in Bengali naming exactly the missing
  document; Worker V11.72 reopens the session keeping existing files so
  only the missing one is resent, then done again.
- Speed: intake quiet 8s -> 3s; immediate "কাগজ যাচাই হচ্ছে" ack on Done;
  progress message if checking >10s; parallel bundle downloads, parallel
  OCR shrink (768px), PDF crop and photo bg-remove in parallel; timing
  log lines (⏱️) at each stage.

## v2.76 (2026-12-26) — tight Aadhaar crop on the table + photo background really white
- **Crop root cause (Rajesh's test: card photo on a wood table, PDF showed the
  full table, card small):** the old local crop compared pixels with the four
  corner colours — on textured wood the whole frame "differs", the box became
  the full frame, tightness validation rejected it, and that same untight box
  was still used as the "best crop". A near-full-frame Gemini box took the
  same path.
- **Crop fix:** two local detectors on a downscaled copy — (1) card-like
  projection (bright + low-saturation white card vs darker saturated wood,
  row/column density → dense rectangle, refined in-range), (2) edge-density
  (Sobel) projection — each expanded only over card interior (white/header/
  text, not wood) so the header is included and the table is not. Candidates
  carry area/aspect/fill/coverage/wood metrics. Tightness: bbox area ≤0.85
  accepted; >0.85 only when card-like pixels fill >70% of the frame with real
  card detail (already-tight photo); aspect 1.2–1.9 preferred. Order: Gemini
  → local card-like → local edge → Gemini retry (second model, stricter
  prompt) → flagged original full frame with a truthful warning. An untight
  candidate is never a "best crop" again.
- **Photo root cause (background did not become white on the PC):** the
  release zip pack list in `.github/workflows/build-exe.yml` never included
  `passport_sheet.py` — it existed only inside the .exe — so Node's
  `removeBgWhite()` could not find the script next to `local-print-server.js`
  and fell back to the original photo. Secondary gaps: no corner-white check
  on the claimed white-bg output, the remove.bg key from `config.env` was
  never passed to the script, and a system Python without Pillow crashed the
  cert filter before the one-time rembg install could run.
- **Photo fix:** `passport_sheet.py` ships in the zip (build fails if it is
  missing from the package) and the GUI extracts its bundled copy next to the
  .exe when missing/stale; the exact failure reason is logged and sent in the
  owner warning; white-bg is claimed only after `verifyWhiteBg()` (top
  corners >240, most of the border white, subject preserved) on the final
  compressed 15–95 KB file; when rembg cannot run, a flood-fill from the
  edges whitens plain backgrounds (busy background = original + alert, never
  a false white claim). Telegram states the actual method
  (rembg / flood-fill / original + reason).

## v2.75 (2026-12-26) — certificate image pipeline: black/blank can never pass
- **Root cause (Rajesh's test: PDF front slot solid black, photo 1.1 KB blank
  white claimed as white-bg):** canvases were left transparent and encoded
  straight to JPEG — transparent pixels become black in JPEG (alpha image /
  crop box outside the frame = solid black slot); a rembg result with alpha
  all-zero pasted on white became a blank white photo. No stage pixel-checked
  its output.
- **Fix:** every canvas is white-filled before drawing (alpha → white, never
  black); `imageStats()` pixel-checks the original, each crop, each PDF
  embed, the bg-removed photo and the compressed photo (near-black >85%,
  near-white >97%, transparent >97%, low variance = reject). A rejected crop
  retries the other route, then the original full frame (flagged, never
  black); if a side has no valid image the PDF is not made and the owner is
  alerted with the reason — no success claim. Card aspect 1.2–1.9 preferred,
  outside it flagged.
- **Photo truthful:** white background only when the bg-removed output is a
  real photo; otherwise the original portrait is compressed/pixel-checked
  and sent with the warning “background remove হয়নি, original photo দেওয়া
  হয়েছে নিজে দেখুন”. Compression aims a healthy 25–95 KB (re-encodes bigger
  instead of returning a tiny file), hard-rejects <5 KB/blank/black, always
  under 100 KB. Telegram summary/caption state the actual method + size.
- **passport_sheet.py `--cert-photo-filter`:** subject alpha coverage <2% or
  >98%, or a blank/black composite (variance check), exits 3 instead of
  emitting a blank white JPEG.

## v2.74 (2026-12-26) — certificate bundle truthfulness + one count message
- **One count message:** the Worker is the sole count-message sender. The Agent
  sends no batch count ack when the POST to the Worker succeeds; only if that
  POST fails does it send one fallback ack (count + please resend). WhatsApp
  and Telegram batches alike. Menu 4 (SVMCM) / 5 (certificate) unchanged.
- **Worker contract:** incoming POSTs carry `meta.agent='windows'`; outbox /
  owner-docs polls (and ack/tracking/file) add `?agent=windows`, and every
  Worker API call sends the `x-agent-id: windows` header.
- **Certificate classification gate:** bundle deduped by identical bytes /
  message id only (perceptual dedupe removed — it dropped pages). ALL images
  are classified (downscaled for Gemini, JSON mode); exactly front + back +
  photo and a read name are required before any PDF/portal step. Incomplete
  or ambiguous bundles STOP with an owner Telegram alert naming missing/extra
  — never sliced to the first two. OCR retries the next model when the name
  is empty; model + roles are logged, never the full Aadhaar number.
- **Crop:** path + bbox logged; near-full-frame boxes are rejected and retried
  via the other route (Gemini/local); if neither is tight the best crop is
  used but flagged to the owner. Images are downscaled before the bbox call.
- **Photo:** background removed to white FIRST through the passport
  `passport_sheet.py` ensure_rembg route (clean env), then compressed and
  hard-verified under 100 KB. If background removal fails the owner is
  alerted and the original photo is NOT uploaded as processed. The owner
  Telegram gets the processed PDF + processed photo + summary (no raw files).
- **Telegram bundle dedupe is persistent** (`owner-docs-delivered.json`); the
  bundle ack is sent only after delivery is recorded.
- **Portal truthfulness:** the "automatic form filling" claim is sent only
  after the portal form is detected and fields were actually filled (with the
  filled count). Missing browser / CDP failure returns false and alerts the
  owner truthfully. The bundle is not acked before the portal step is
  recorded. Captcha/OTP/Submit stay manual.

## v2.73 (2026-12-25)
- Batch intake: whole burst collected, all files forwarded together.
- Passport 4x6 full photo inside the passport flow, original background default.
