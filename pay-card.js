/*  pay-card.js – branded UPI / Razorpay QR card (PNG), @napi-rs/canvas, no browser.
 *  ONE shared generator: WhatsApp and Telegram send this exact same card (1:1).
 *  v1.6 design: cream + ink + orange (website theme), Option-4 logo in the header
 *  AND in the QR centre. Own QR uses error-correction H so the centre logo stays
 *  scannable; logo is ~18% of QR width on a white pad, quiet zone kept.
 */
'use strict';
const { createCanvas, loadImage } = require('@napi-rs/canvas');
const QR = require('qrcode');

const FONT = '"Segoe UI", "Nirmala UI", Arial, Helvetica, sans-serif';

async function fetchBuf(u) {
  const r = await fetch(u, { signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new Error('image HTTP ' + r.status);
  return Buffer.from(await r.arrayBuffer());
}

// Finds the QR inside a poster-style image (Razorpay's "image_url") by its 3 finder squares; returns a clean 1:1 PNG buffer, or null.
async function cropQr(buf) {
  const img = await loadImage(buf);
  const W = img.width, H = img.height;
  const c = createCanvas(W, H);
  const g = c.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, W, H); g.drawImage(img, 0, 0);
  const px = g.getImageData(0, 0, W, H).data, dk = new Uint8Array(W * H);
  for (let i = 0, p = 0; i < dk.length; i++, p += 4) dk[i] = (px[p] < 120 && px[p + 1] < 120 && px[p + 2] < 120) ? 1 : 0;   // black only (blue stripes / grey text are not "dark")
  const ok = (a, e, t) => Math.abs(a - e) <= t;
  const ratio = (r, m) => ok(r[0], m, m * .7) && ok(r[1], m, m * .7) && ok(r[2], 3 * m, m * 1.3) && ok(r[3], m, m * .7) && ok(r[4], m, m * .7);
  const cand = [];
  for (let y = 0; y < H; y++) {
    const runs = [], starts = []; let cur = dk[y * W], s = 0;
    for (let x = 1; x <= W; x++) { const v = x < W ? dk[y * W + x] : -1; if (v !== cur) { runs.push(x - s); starts.push(s); cur = v; s = x; } }
    const first = dk[y * W] ? 0 : 1;                                  // index of first dark run
    for (let i = first; i + 4 < runs.length; i += 2) {
      const r = runs.slice(i, i + 5), tot = r[0] + r[1] + r[2] + r[3] + r[4], m = tot / 7;
      if (m < 2 || !ratio(r, m)) continue;
      const cx = starts[i] + r[0] + r[1] + r[2] / 2;
      // vertical cross-check through the centre
      const xi = Math.round(cx); let up = y, dn = y;
      while (up > 0 && dk[(up - 1) * W + xi]) up--; while (dn < H - 1 && dk[(dn + 1) * W + xi]) dn++;
      let l1 = up - 1, l1s = 0; while (l1 >= 0 && !dk[l1 * W + xi]) { l1--; l1s++; }
      let d1 = 0; while (l1 >= 0 && dk[l1 * W + xi]) { l1--; d1++; }
      let l2 = dn + 1, l2s = 0; while (l2 < H && !dk[l2 * W + xi]) { l2++; l2s++; }
      let d2 = 0; while (l2 < H && dk[l2 * W + xi]) { l2++; d2++; }
      if (ratio([d1, l1s, dn - up + 1, l2s, d2], (d1 + l1s + (dn - up + 1) + l2s + d2) / 7)) cand.push({ x: cx, y: (up + dn) / 2, m });
    }
  }
  const cl = [];
  for (const p of cand) { const q = cl.find((k) => Math.hypot(k.x - p.x, k.y - p.y) < p.m * 3); if (q) { q.x = (q.x * q.n + p.x) / (q.n + 1); q.y = (q.y * q.n + p.y) / (q.n + 1); q.m = (q.m * q.n + p.m) / (q.n + 1); q.n++; } else cl.push({ ...p, n: 1 }); }
  let best = null;
  for (const a of cl) for (const b of cl) for (const d of cl) {
    if (a === b || a === d || b === d) continue;
    const m = a.m, sim = (k) => ok(k.m, m, m * .3);
    if (!sim(b) || !sim(d)) continue;
    if (!(ok(b.y, a.y, m * 2) && b.x > a.x + m * 10 && ok(d.x, a.x, m * 2) && d.y > a.y + m * 10)) continue;
    if (!ok(b.x - a.x, d.y - a.y, m * 3)) continue;
    const side = (b.x - a.x) + 7 * m; if (!best || side > best.side) best = { x: a.x - 3.5 * m, y: a.y - 3.5 * m, side, m };
  }
  if (!best) return null;
  const S = 640, pad = Math.round(S * 4 / (best.side / best.m + 8)), inner = S - 2 * pad;   // 4-module white quiet zone drawn by us
  const o = createCanvas(S, S);
  const t = o.getContext('2d'); t.fillStyle = '#fff'; t.fillRect(0, 0, S, S); t.imageSmoothingQuality = 'high';
  t.drawImage(img, best.x, best.y, best.side, best.side, pad, pad, inner, inner);
  return o.toBuffer('image/png');
}

function rr(ctx, x, y, w, h, r) {                                   // rounded-rectangle path
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

// Option-4 logo: orange tile, white printer, black cloud-upload badge. (x,y,size) box.
function drawLogo(g, x, y, s) {
  g.save(); g.translate(x, y); g.scale(s / 100, s / 100);
  g.fillStyle = '#EA580C'; rr(g, 0, 0, 100, 100, 22); g.fill();
  g.fillStyle = '#fff';
  rr(g, 31, 17, 34, 19, 3); g.fill();
  rr(g, 17, 34, 62, 30, 9); g.fill();
  rr(g, 31, 53, 34, 26, 3); g.fill();
  g.strokeStyle = '#EA580C'; g.lineWidth = 2.6; rr(g, 31, 53, 34, 26, 3); g.stroke();
  g.lineCap = 'round'; g.beginPath(); g.moveTo(38, 62); g.lineTo(58, 62); g.moveTo(38, 69); g.lineTo(53, 69); g.stroke();
  g.fillStyle = '#EA580C'; g.beginPath(); g.arc(70, 44, 3.4, 0, Math.PI * 2); g.fill();
  g.fillStyle = '#111110'; g.strokeStyle = '#FAFAF8'; g.lineWidth = 3;
  g.beginPath(); g.arc(76, 76, 17, 0, Math.PI * 2); g.fill(); g.stroke();
  g.strokeStyle = '#fff'; g.lineWidth = 4.4; g.lineJoin = 'round';
  g.beginPath(); g.moveTo(76, 85); g.lineTo(76, 68); g.moveTo(68.5, 75.5); g.lineTo(76, 68); g.lineTo(83.5, 75.5); g.stroke();
  g.restore();
}

// ---- small vector icons (drawn as shapes, so they never depend on emoji fonts). Each fits a 24x24 box scaled to size s at (x, y) ----
function icon(g, x, y, s, draw) { g.save(); g.translate(x, y); g.scale(s / 24, s / 24); g.lineJoin = 'round'; g.lineCap = 'round'; draw(g); g.restore(); }
const iStore = (g, x, y, s, c) => icon(g, x, y, s, (k) => {                       // shop front
  k.fillStyle = c; k.strokeStyle = c; k.lineWidth = 2;
  k.beginPath(); k.moveTo(2.5, 9); k.lineTo(5, 3); k.lineTo(19, 3); k.lineTo(21.5, 9); k.closePath(); k.fill();
  k.strokeRect(4.5, 10.5, 15, 10.5); k.fillRect(10, 14.5, 4, 6.5);
});
const iTicket = (g, x, y, s, c, bg) => icon(g, x, y, s, (k) => {                  // token ticket (bg = colour behind it, for the notches)
  k.fillStyle = c; rr(k, 1.5, 5, 21, 14, 2.5); k.fill();
  k.fillStyle = bg; k.beginPath(); k.arc(1.5, 12, 2.6, 0, Math.PI * 2); k.fill(); k.beginPath(); k.arc(22.5, 12, 2.6, 0, Math.PI * 2); k.fill();
  k.strokeStyle = bg; k.lineWidth = 1.6; k.setLineDash([1.6, 2.2]); k.beginPath(); k.moveTo(8, 7); k.lineTo(8, 17); k.stroke(); k.setLineDash([]);
});
const iCoin = (g, x, y, s, c) => icon(g, x, y, s, (k) => {                         // rupee coin
  k.fillStyle = c; k.beginPath(); k.arc(12, 12, 10.5, 0, Math.PI * 2); k.fill();
  k.strokeStyle = '#fff'; k.lineWidth = 2; k.beginPath(); k.moveTo(8, 7.5); k.lineTo(16, 7.5); k.moveTo(8, 11); k.lineTo(16, 11);
  k.moveTo(8, 7.5); k.quadraticCurveTo(15, 7.5, 15, 11); k.moveTo(8, 11); k.lineTo(14, 17.5); k.stroke();
});
const iScan = (g, x, y, s, c) => icon(g, x, y, s, (k) => {                         // QR-scan frame
  k.strokeStyle = c; k.fillStyle = c; k.lineWidth = 2.4;
  for (const [cx, cy, dx, dy] of [[3, 3, 1, 1], [21, 3, -1, 1], [3, 21, 1, -1], [21, 21, -1, -1]]) {
    k.beginPath(); k.moveTo(cx + 6 * dx, cy); k.lineTo(cx, cy); k.lineTo(cx, cy + 6 * dy); k.stroke();
  }
  k.fillRect(8.5, 8.5, 7, 7);
});
const iShield = (g, x, y, s, c) => icon(g, x, y, s, (k) => {                       // shield with a tick
  k.fillStyle = c; k.beginPath(); k.moveTo(12, 1.5); k.lineTo(20.5, 5); k.lineTo(20.5, 12); k.quadraticCurveTo(20.5, 19.5, 12, 22.5);
  k.quadraticCurveTo(3.5, 19.5, 3.5, 12); k.lineTo(3.5, 5); k.closePath(); k.fill();
  k.strokeStyle = '#fff'; k.lineWidth = 2.4; k.beginPath(); k.moveTo(8, 12); k.lineTo(11, 15); k.lineTo(16.5, 9); k.stroke();
});

async function renderPayCard(card, log = () => {}) {
  // 1) QR source: Razorpay poster image (cropped to just the QR, 1:1)  ->  otherwise our own QR from card.url
  let qrBuf = null, sideBySide = false;
  if (card.qrImage) {
    try {
      const raw = await fetchBuf(card.qrImage);
      qrBuf = await cropQr(raw);
      if (qrBuf) log('✅ payment QR cropped from the Razorpay image (1:1)');
      else { log('⚠️  could not find the QR inside the Razorpay image – showing the image un-stretched'); qrBuf = raw; sideBySide = true; }
    } catch (e) { log('⚠️  Razorpay image failed (' + e.message + ') – drawing the QR from the link instead'); qrBuf = null; }
  }
  if (!qrBuf) qrBuf = await QR.toBuffer(card.url, { margin: 2, width: 720, errorCorrectionLevel: 'H' });   // H = centre logo stays scannable
  const qrImg = await loadImage(qrBuf);

  const amt = Number(card.amount) % 1 ? Number(card.amount).toFixed(2) : String(Number(card.amount));
  const S = 2, W = 640, PAD = 14, BORDER = 5;                         // S = pixel density (sharp on phones)
  const qw = 400, qh = sideBySide ? Math.min(560, Math.round(qw * qrImg.height / qrImg.width)) : 400;
  const boxW = qw + 2 * PAD + 2 * BORDER, boxH = qh + 2 * PAD + 2 * BORDER;
  const headH = 116, rowTop = headH + 26, boxTop = rowTop + 90;
  const H = boxTop + boxH + 22 + 26 + 30 + 30;

  const cv = createCanvas(W * S, H * S), g = cv.getContext('2d');
  g.scale(S, S);
  g.fillStyle = '#FAFAF8'; g.fillRect(0, 0, W, H);                    // page colour around the card
  g.save(); rr(g, 0, 0, W, H, 34); g.clip();
  g.fillStyle = '#fff'; g.fillRect(0, 0, W, H);
  g.fillStyle = '#FAFAF8'; g.fillRect(0, 0, W, headH);
  g.fillStyle = '#EA580C'; g.fillRect(0, headH - 4, W, 4);
  g.textBaseline = 'alphabetic';
  // header: shop badge + name
  drawLogo(g, 34, 26, 64);
  g.fillStyle = '#111110'; g.font = 'bold 34px ' + FONT; g.textAlign = 'left'; g.fillText(String(card.shop || 'therajesh.shop'), 116, 62);
  g.fillStyle = '#78716C'; g.font = '19px ' + FONT; g.fillText('Digital Seva Kendra · UPI Payment', 116, 94);
  // token (left) and amount (right)
  g.fillStyle = '#64748b'; g.font = '17px ' + FONT; g.textAlign = 'left';
  iTicket(g, 36, rowTop - 3, 24, '#64748b', '#fff'); g.fillText('Token', 66, rowTop + 14);
  g.textAlign = 'right'; g.fillText('Amount', W - 36, rowTop + 14);
  iCoin(g, W - 36 - g.measureText('Amount').width - 32, rowTop - 3, 24, '#64748b');
  g.fillStyle = '#C2410C'; g.font = 'bold 38px ' + FONT; g.textAlign = 'left'; g.fillText('#' + String(card.token), 36, rowTop + 56);
  g.fillStyle = '#0f172a'; g.font = 'bold 50px ' + FONT; g.textAlign = 'right'; g.fillText('₹' + amt, W - 36, rowTop + 60);
  // QR box
  const bx = (W - boxW) / 2;
  g.fillStyle = '#fff'; rr(g, bx, boxTop, boxW, boxH, 28); g.fill();
  g.lineWidth = BORDER; g.strokeStyle = '#111110'; rr(g, bx + BORDER / 2, boxTop + BORDER / 2, boxW - BORDER, boxH - BORDER, 26); g.stroke();
  g.imageSmoothingEnabled = true;
  g.drawImage(qrImg, bx + BORDER + PAD, boxTop + BORDER + PAD, qw, qh);
  if (!sideBySide) {                                   // Option-4 logo in the QR centre (white pad = safe quiet area)
    const ls = Math.round(qw * 0.18), pad2 = Math.round(ls * 0.16);
    const cx = bx + BORDER + PAD + qw / 2, cy = boxTop + BORDER + PAD + qh / 2;
    g.fillStyle = '#fff'; rr(g, cx - ls / 2 - pad2, cy - ls / 2 - pad2, ls + 2 * pad2, ls + 2 * pad2, 14); g.fill();
    drawLogo(g, cx - ls / 2, cy - ls / 2, ls);
  }
  // footer lines, each centred together with its icon
  const line = (text, font, color, ic, y) => {
    g.font = font; g.textAlign = 'left'; g.fillStyle = color;
    const tw = g.measureText(text).width, x0 = (W - (26 + 10 + tw)) / 2;
    ic(g, x0, y - 20, 26, color); g.fillText(text, x0 + 36, y);
  };
  line('Scan with any UPI app', '19px ' + FONT, '#475569', iScan, boxTop + boxH + 38);
  line('Secure · GPay · PhonePe · Paytm · BHIM', 'bold 19px ' + FONT, '#16a34a', iShield, boxTop + boxH + 68);
  g.restore();
  return cv.toBuffer('image/png');
}

module.exports = { renderPayCard };
