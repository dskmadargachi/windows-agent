# Windows Agent changes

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
