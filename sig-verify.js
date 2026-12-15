'use strict';
/*
 * Signed-PDF verify + badge stamp for the Windows Agent (v2.2).
 *
 * Provenance: pdf-verify-core.js and pdf-trust-store.js in this folder are
 * byte-identical copies of the website's files (www-v153, therajesh.shop
 * "Verify PDF Signature" tool, itself the owner's uploaded tool). They are
 * pure JS, attach to globalThis in Node (WebCrypto via crypto.subtle,
 * Node >= 18), and their logic is NOT modified here - this file only loads
 * them, maps the result to the badge kind exactly like the website, and
 * stamps the same badge the website stamps:
 *   transparent, NO square border, heading on ONE line, tick/mark CENTRED
 *   behind the text block, badge width 130pt, body wrapped at ~82%.
 *
 * Everything here is fail-open by contract with the callers: any throw
 * means "print/send the original file exactly as before".
 *
 * CLI (used by printer_agent_gui.py print path for web/P2P orders):
 *   node sig-verify.js stamp <in.pdf> <out.pdf>
 *   exit 0 = stamped (JSON verdict on stdout), 3 = not signed / already
 *   stamped / encrypted without password (no output written), 1 = error.
 */
const fs = require('fs');
const path = require('path');

const MARKER = 'therajesh-sig-badge';
let coreLoaded = false;
function loadCore() {
  if (coreLoaded) return;
  require(path.join(__dirname, 'pdf-trust-store.js'));   // sets globalThis.CCA_TRUST
  require(path.join(__dirname, 'pdf-verify-core.js'));    // sets globalThis.PdfVerify
  if (!globalThis.PdfVerify || !globalThis.CCA_TRUST) throw new Error('signature verify core did not load');
  coreLoaded = true;
}

// Cheap gate so normal PDFs pay (almost) nothing: a signed PDF always has
// a /ByteRange and a /Sig dictionary. Already-stamped copies carry our
// marker (metadata) and are skipped - re-verifying them would read
// "invalid" because the stamp changed the signed bytes.
function looksSigned(buf) {
  if (!buf || buf.length < 200 || buf.slice(0, 4).toString() !== '%PDF') return false;
  if (buf.includes(MARKER)) return false;
  return buf.includes('/ByteRange') && (buf.includes('/Sig') || buf.includes('/ByteRange'));
}
function isEncrypted(buf) {
  const tail = buf.slice(-8192).toString('latin1');
  if (/\/Encrypt\s+\d+\s+\d+\s+R/.test(tail)) return true;
  const head = buf.toString('latin1'); let m; const rx = /\/Type\s*\/XRef/g;
  while ((m = rx.exec(head))) if (/\/Encrypt\s+\d+\s+\d+\s+R/.test(head.slice(Math.max(0, m.index - 500), m.index + 500))) return true;
  return false;
}

/* ---- status model: identical mapping to the website badge ---- */
function signatureCheck(sig) {
  if (sig.integrity === 'fail' || sig.signatureValid === 'fail') return 'fail';
  if (sig.integrity === 'pass' && sig.signatureValid === 'pass') return 'pass';
  return 'unknown';
}
function identityCheck(sig) {
  if (sig.trust === 'invalid' || signatureCheck(sig) === 'fail') return 'invalid';
  if (signatureCheck(sig) === 'pass' && sig.trust === 'trusted-cca' && sig.validityAtSigning === 'pass') return 'cca';
  if (signatureCheck(sig) === 'pass' && sig.trust === 'trusted-user') return 'user';
  return 'unknown';
}
function badgeKind(sig) {
  if (!sig) return 'none';
  if (signatureCheck(sig) === 'fail' || identityCheck(sig) === 'invalid') return 'invalid';
  const id = identityCheck(sig);
  if (signatureCheck(sig) === 'pass' && (id === 'cca' || id === 'user')) return 'valid';
  return 'notverified';
}
function overallKind(result) {
  const kinds = result.signatures.map(badgeKind);
  if (!kinds.length) return 'none';
  if (kinds.includes('invalid')) return 'invalid';
  if (kinds.every((k) => k === 'valid')) return 'valid';
  return 'notverified';
}
function badgeDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return '';
  const ist = new Date(d.getTime() + 330 * 60000);
  const pad = (n) => String(n).padStart(2, '0');
  return ist.getUTCFullYear() + '.' + pad(ist.getUTCMonth() + 1) + '.' + pad(ist.getUTCDate()) + ' ' +
    pad(ist.getUTCHours()) + ':' + pad(ist.getUTCMinutes()) + ':' + pad(ist.getUTCSeconds()) + ' IST';
}

// Verify the ORIGINAL bytes (password only used to recover the encrypted
// signing date, exactly like the website). Returns null when unsigned.
async function verifySignedPdf(buf, password) {
  if (!looksSigned(buf)) return null;
  loadCore();
  const trust = {
    roots: (globalThis.CCA_TRUST.roots || []).map((r) => ({ name: r.name, source: 'cca', fingerprint: r.fingerprint, der: r.der, validFrom: r.validFrom, validTo: r.validTo })),
    intermediates: globalThis.CCA_TRUST.intermediates || [],
  };
  const opts = { aia: true };
  if (password != null) opts.password = password;
  const result = await Promise.race([
    globalThis.PdfVerify.verifyPdf(new Uint8Array(buf), trust, opts),
    new Promise((_, rej) => setTimeout(() => rej(new Error('signature verify timed out')), 12000)),
  ]);
  if (!result || !result.signatures || !result.signatures.length) return null;
  return { result, kind: overallKind(result) };
}

/* ---- badge drawing (canvas PNG, vector fallback) ---- */
const HEADING = { valid: 'Signature valid', invalid: 'Signature Invalid', notverified: 'Signature Not Verified' };

/* Never print gibberish: encrypted-PDF dictionary strings that were
   not decrypted (or any non-text value) are suppressed entirely. */
function cleanBadgeText(s) {
  if (s == null) return null;
  s = String(s).replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();
  if (!s || s.length > 200) return null;
  if (!/^[\p{L}\p{M}\p{N} .,\-\/():;'"&+@#%₹_]+$/u.test(s)) return null;
  var letters = (s.match(/[\p{L}\p{M}]/gu) || []).length;
  if (!letters || letters / s.replace(/ /g, "").length < 0.35) return null;
  return s;
}
function badgeLayout(sig, kind, measure) {
  const w = 130, pad = Math.max(2.5, w * 0.035);
  const bodySize = Math.max(4.6, Math.min(7.2, w * 0.036));
  let headSize = bodySize * 2.45;
  const heading = HEADING[kind] || HEADING.notverified;
  while (headSize > 7 && measure(heading, headSize) > w - pad * 2) headSize = Math.round((headSize - 0.2) * 10) / 10;
  const signer = (sig.signer && sig.signer.name) || sig.name || 'signer';
  const raw = ['Digitally signed by ' + signer];
  if (sig.signingTime) { raw.push('Date: ' + badgeDate(sig.signingTime)); }
  const reason = cleanBadgeText(sig.reason), location = cleanBadgeText(sig.location);
  if (reason) raw.push('Reason: ' + reason);
  if (location) raw.push('Location: ' + location);
  const lines = [];
  for (const line of raw) {
    let cur = '';
    for (const word of String(line).split(/\s+/)) {
      const next = cur ? cur + ' ' + word : word;
      if (cur && measure(next, bodySize) > (w - pad * 2) * 0.82) { lines.push(cur); cur = word; } else cur = next;
    }
    if (cur) lines.push(cur);
  }
  const h = pad * 2 + headSize * 1.08 + bodySize * 0.7 + lines.length * bodySize * 1.25;
  return { w, h, pad, heading, headSize, bodySize, lines };
}
function drawMarkCanvas(ctx, kind, cx, cy, size) {
  ctx.save();
  ctx.globalAlpha = 0.92;
  ctx.translate(cx, cy);
  const s = size / 100;
  ctx.scale(s, s);
  if (kind === 'valid') {
    const tick = [[-42, 8], [-26, -6], [-6, 18], [40, -50], [58, -36], [-4, 48]];
    for (const [dx, dy, fill] of [[-8, 7, '#000'], [0, 0, '#0fae3d']]) {
      ctx.beginPath();
      tick.forEach(([x, y], i) => (i ? ctx.lineTo(x + dx, y + dy) : ctx.moveTo(x + dx, y + dy)));
      ctx.closePath(); ctx.fillStyle = fill; ctx.fill();
      ctx.strokeStyle = '#000'; ctx.lineWidth = 2.5; ctx.stroke();
    }
  } else if (kind === 'invalid') {
    for (const [lw, col] of [[20, '#000'], [13, '#d32f2f']]) {
      ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.lineCap = 'square';
      ctx.beginPath(); ctx.moveTo(-30, -30); ctx.lineTo(30, 30); ctx.moveTo(30, -30); ctx.lineTo(-30, 30); ctx.stroke();
    }
  } else {
    ctx.font = '900 92px Arial, Helvetica, sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.lineWidth = 10; ctx.strokeStyle = '#000'; ctx.strokeText('?', 3, 4);
    ctx.fillStyle = '#ffe94a'; ctx.fillText('?', 0, 0);
  }
  ctx.restore();
}
async function badgePng(sig, kind) {
  const { createCanvas } = require('@napi-rs/canvas');
  const meas = createCanvas(10, 10).getContext('2d');
  const measure = (t, size) => { meas.font = '400 ' + size + 'px Arial, Helvetica, sans-serif'; return meas.measureText(t).width; };
  const L = badgeLayout(sig, kind, measure);
  const S = 6;
  const canvas = createCanvas(Math.round(L.w * S), Math.round(L.h * S));
  const ctx = canvas.getContext('2d');
  ctx.scale(S, S);
  // Transparent, no border. Tick/mark CENTRED behind the text block.
  drawMarkCanvas(ctx, kind, L.w / 2, L.h / 2, L.h * 0.53);
  ctx.fillStyle = '#000';
  ctx.textBaseline = 'alphabetic';
  ctx.font = '400 ' + L.headSize + 'px Arial, Helvetica, sans-serif';
  ctx.fillText(L.heading, L.pad, L.pad + 0.85 * L.headSize * 1.08);
  const topY = L.pad + L.headSize * 1.08 + L.bodySize * 0.7;
  ctx.font = '400 ' + L.bodySize + 'px Arial, Helvetica, sans-serif';
  L.lines.forEach((line, i) => ctx.fillText(line, L.pad, topY + (i + 0.85) * L.bodySize * 1.25));
  return { png: await canvas.encode('png'), w: L.w, h: L.h };
}
async function drawBadgeVector(pdf, page, x, yTop, sig, kind) {
  const { StandardFonts, rgb } = require('pdf-lib');
  const font = await pdf.embedFont(StandardFonts.Helvetica);
  const measure = (t, size) => font.widthOfTextAtSize(t.replace(/[^\x20-\x7E]/g, '?'), size);
  const L = badgeLayout(sig, kind, measure);
  const y = yTop - L.h, cx = x + L.w / 2, cy = y + L.h / 2, s = L.h * 0.0092;
  const P = (px, py) => ({ x: cx + px * s, y: cy - py * s });
  if (kind === 'valid') {
    const pts = [[-42, 8], [-26, -6], [-6, 18], [40, -50], [58, -36], [-4, 48]];
    for (let i = 0; i < pts.length; i++) {
      const a = P(...pts[i]), b = P(...pts[(i + 1) % pts.length]);
      page.drawLine({ start: a, end: b, thickness: Math.max(2.2, L.h * 0.09), color: rgb(0.06, 0.68, 0.24), opacity: 0.92 });
    }
  } else if (kind === 'invalid') {
    for (const [a, b] of [[[-30, -30], [30, 30]], [[30, -30], [-30, 30]]]) {
      page.drawLine({ start: P(...a), end: P(...b), thickness: Math.max(2.4, L.h * 0.11), color: rgb(0.83, 0.18, 0.18), opacity: 0.92 });
    }
  } else {
    page.drawText('?', { x: cx - L.h * 0.22, y: cy - L.h * 0.3, size: L.h * 0.85, font, color: rgb(0.85, 0.65, 0), opacity: 0.92 });
  }
  const clean = (t) => t.replace(/[^\x20-\x7E]/g, '?');
  page.drawText(clean(L.heading), { x: x + L.pad, y: yTop - L.pad - 0.85 * L.headSize * 1.08 + L.headSize * 0.22, size: L.headSize, font, color: rgb(0, 0, 0) });
  const topY = yTop - L.pad - L.headSize * 1.08 - L.bodySize * 0.7;
  L.lines.forEach((line, i) => page.drawText(clean(line), {
    x: x + L.pad, y: topY - (i + 0.85) * L.bodySize * 1.25 + L.bodySize * 0.22,
    size: L.bodySize, font, color: rgb(0, 0, 0),
  }));
  return { w: L.w, h: L.h };
}

/* ---- stamp onto the printable copy ---- */
async function stampBadge(printBuf, verified) {
  const { PDFDocument, PDFName } = require('pdf-lib');
  const pdf = await PDFDocument.load(printBuf, { ignoreEncryption: true, updateMetadata: false });
  const pages = pdf.getPages();
  if (!pages.length) throw new Error('no pages');
  // Find signature widgets (page + rect) and remove their annotations so
  // the original appearance does not peek out behind our badge.
  const widgets = [];
  for (const page of pages) {
    const annots = page.node.Annots && page.node.Annots();
    if (!annots) continue;
    const keep = [];
    for (let i = 0; i < annots.size(); i++) {
      const ref = annots.get(i);
      const dict = pdf.context.lookup(ref);
      let isSig = false, rect = null;
      if (dict && typeof dict.get === 'function') {
        let d = dict, hops = 0;
        while (d && typeof d.get === 'function' && hops++ < 6) {
          const ft = d.get(PDFName.of('FT'));
          if (ft && String(ft) === '/Sig') isSig = true;
          const parent = d.get(PDFName.of('Parent'));
          d = parent ? pdf.context.lookup(parent) : null;
        }
        const r = pdf.context.lookup(dict.get(PDFName.of('Rect')));
        if (r && typeof r.size === 'function' && r.size() === 4) {
          const n = [0, 1, 2, 3].map((k) => { const v = pdf.context.lookup(r.get(k)); return v && v.asNumber ? v.asNumber() : NaN; });
          if (n.every(Number.isFinite)) rect = { x: Math.min(n[0], n[2]), y: Math.min(n[1], n[3]), w: Math.abs(n[2] - n[0]), h: Math.abs(n[3] - n[1]) };
        }
      }
      if (isSig) widgets.push({ page, rect }); else keep.push(ref);
    }
    if (keep.length !== annots.size()) {
      if (keep.length) page.node.set(PDFName.of('Annots'), pdf.context.obj(keep));
      else page.node.delete(PDFName.of('Annots'));
    }
  }
  const sigs = verified.result.signatures;
  for (let i = 0; i < sigs.length; i++) {
    const sig = sigs[i], kind = badgeKind(sig);
    if (kind === 'none') continue;
    const widget = widgets[Math.min(i, widgets.length - 1)];
    const page = widget ? widget.page : pages[pages.length - 1];
    const { width: pw, height: ph } = page.getSize();
    let x, yTop;
    if (widget && widget.rect && widget.rect.w >= 4) { x = widget.rect.x; yTop = widget.rect.y + widget.rect.h; }
    else { x = pw - 130 - 28; yTop = 28 + 54; }
    x = Math.max(10, Math.min(x, pw - 130 - 10));
    yTop = Math.max(64, Math.min(yTop, ph - 10));
    try {
      const b = await badgePng(sig, kind);
      const img = await pdf.embedPng(b.png);
      page.drawImage(img, { x, y: yTop - b.h, width: b.w, height: b.h });
    } catch (e) {
      await drawBadgeVector(pdf, page, x, yTop, sig, kind);   // canvas unavailable: vector badge
    }
  }
  try { pdf.setSubject(MARKER); } catch {}
  // Plain-text marker after %%EOF (pdf-lib hex-encodes metadata strings,
  // and overwrites Producer on save): lets intake/print skip re-stamping.
  return Buffer.concat([Buffer.from(await pdf.save()), Buffer.from('\n% ' + MARKER + '\n')]);
}

/* ---- one-call helper for intake: verify original, stamp printable ---- */
// -> null (unsigned / already stamped: leave file untouched)
// -> { buf, kind, signer, note }  (throws on error: caller fails open)
async function processSignedPdf(originalBuf, printBuf, password) {
  const verified = await verifySignedPdf(originalBuf, password);
  if (!verified) return null;
  if (isEncrypted(printBuf) && printBuf === originalBuf) {
    // Still locked (no unlocked copy): verifying is fine, stamping an
    // encrypted file with pdf-lib could corrupt it - leave it untouched.
    return { buf: printBuf, kind: verified.kind, signer: signerOf(verified), note: noteFor(verified.kind, signerOf(verified)), stamped: false };
  }
  const buf = await stampBadge(printBuf, verified);
  return { buf, kind: verified.kind, signer: signerOf(verified), note: noteFor(verified.kind, signerOf(verified)), stamped: true };
}
function signerOf(verified) {
  const sig = verified.result.signatures[verified.result.signatures.length - 1];
  return (sig && ((sig.signer && sig.signer.name) || sig.name)) || '';
}
function noteFor(kind, signer) {
  const who = signer ? ` (${signer})` : '';
  if (kind === 'valid') return `✅ *ডিজিটাল সিগনেচার যাচাই হয়েছে*${who} — Signature valid.\nপ্রিন্টে সিগনেচার ব্যাজসহ আসবে।\n_Digital signature verified. The print will carry the signature badge._`;
  if (kind === 'invalid') return `⚠️ *ডিজিটাল সিগনেচার মেলেনি*${who} — Signature Invalid.\nফাইলটি সইয়ের পর বদলানো হয়ে থাকতে পারে। তবু প্রিন্ট করা হবে; অনুগ্রহ করে দোকানে কথা বলে নিন।\n_The signature does not match. The file may have been changed after signing._`;
  return `⚠️ *ডিজিটাল সিগনেচার আছে, কিন্তু যাচাই সম্পূর্ণ হয়নি*${who} — Signature Not Verified.\nপ্রিন্টে ব্যাজসহ আসবে।\n_Signed PDF received; the identity could not be fully verified._`;
}

module.exports = { looksSigned, isEncrypted, verifySignedPdf, stampBadge, processSignedPdf, badgeKind, overallKind, noteFor, MARKER };

/* ---- CLI for printer_agent_gui.py ---- */
if (require.main === module) {
  (async () => {
    const [cmd, inFile, outFile] = process.argv.slice(2);
    if (cmd !== 'stamp' || !inFile || !outFile) { console.error('usage: node sig-verify.js stamp <in.pdf> <out.pdf>'); process.exit(1); }
    const buf = fs.readFileSync(inFile);
    if (!looksSigned(buf) || isEncrypted(buf)) process.exit(3);
    const r = await processSignedPdf(buf, buf, null);
    if (!r || !r.stamped) process.exit(3);
    fs.writeFileSync(outFile, r.buf);
    console.log(JSON.stringify({ kind: r.kind, signer: r.signer }));
    process.exit(0);   // verify core may leave timers/fetch handles open
  })().catch((e) => { console.error('sig-verify: ' + (e && e.message)); process.exit(1); });
}
