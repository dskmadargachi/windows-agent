# Windows Agent changes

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
