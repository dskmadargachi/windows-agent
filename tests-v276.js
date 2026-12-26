'use strict';
/* V2.76 dummy tests (synthetic images only, stubbed Gemini/CDP/rembg - no real
 * customer data, no network). Inputs are GENERATED here with @napi-rs/canvas.
 * Run:  node tests-v276.js [proofDir]
 * Focus: tight Aadhaar crop on wood-table backgrounds (no untight best-crop) +
 * verified white-background certificate photo; black/blank can never pass. */
const fs = require('fs'), path = require('path'), assert = require('assert');
const { execFileSync } = require('child_process');
const pa = require('./portal-auto');
const agent = require('./local-print-server');
const proofDir = process.argv[2] || path.join(__dirname, '..', 'agent-v276-proof');
const inputsDir = path.join(proofDir, 'inputs');
fs.mkdirSync(inputsDir, { recursive: true });
const results = [];
const test = async (name, fn) => {
  try { const note = await fn(); results.push({ name, ok: true, note: note || '' }); console.log('PASS', name, note || ''); }
  catch (e) { results.push({ name, ok: false, note: e.message }); console.log('FAIL', name, '-', e.message); }
};

// ---------- generate dummy inputs (seeded, deterministic) ----------
const { createCanvas, loadImage } = require('@napi-rs/canvas');
let seed = 42;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
function speckle(x, W, H, n, alpha) {
  for (let i = 0; i < n; i++) {
    x.fillStyle = `rgba(${Math.floor(rnd() * 255)},${Math.floor(rnd() * 255)},${Math.floor(rnd() * 255)},${alpha})`;
    x.fillRect(rnd() * W, rnd() * H, 2, 2);
  }
}
function drawCard(x, cx, cy, cw, ch, title) {
  x.fillStyle = '#eef2e8'; x.fillRect(cx, cy, cw, ch);
  x.fillStyle = '#f59e0b'; x.fillRect(cx, cy, cw, ch * 0.16);
  x.fillStyle = '#16a34a'; x.fillRect(cx, cy + ch * 0.16, cw, 6);
  x.strokeStyle = '#334155'; x.lineWidth = 4; x.strokeRect(cx + 2, cy + 2, cw - 4, ch - 4);
  x.fillStyle = '#1e3a8a'; x.font = `bold ${Math.round(ch * 0.09)}px sans-serif`;
  x.fillText(title, cx + cw * 0.06, cy + ch * 0.34);
  x.fillStyle = '#cbd5e1'; x.fillRect(cx + cw * 0.06, cy + ch * 0.42, cw * 0.2, ch * 0.42);   // photo box
  x.fillStyle = '#94a3b8'; x.beginPath();
  x.arc(cx + cw * 0.16, cy + ch * 0.58, cw * 0.05, 0, 7); x.fill();
  x.fillStyle = '#334155';
  for (let i = 0; i < 5; i++) x.fillRect(cx + cw * 0.32, cy + ch * (0.44 + i * 0.1), cw * (0.55 - i * 0.06), 7);
  x.font = `bold ${Math.round(ch * 0.08)}px monospace`; x.fillStyle = '#111827';
  x.fillText('XXXX XXXX 0000', cx + cw * 0.32, cy + ch * 0.95);
}
function cardOnTable(title, table) {
  const c = createCanvas(1200, 900), x = c.getContext('2d');
  x.fillStyle = table; x.fillRect(0, 0, 1200, 900);
  speckle(x, 1200, 900, 2500, 0.12);
  drawCard(x, 150, 166, 900, 567, title);   // real card aspect 1.586
  speckle(x, 1200, 900, 1200, 0.06);
  return c.toBuffer('image/jpeg', 90);
}
function portrait(W, H, noiseN) {
  const c = createCanvas(W, H), x = c.getContext('2d');
  const g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, '#b8c8d8'); g.addColorStop(1, '#7d94ad');
  x.fillStyle = g; x.fillRect(0, 0, W, H);
  x.fillStyle = '#28418c'; x.beginPath();                                   // shirt
  x.moveTo(W * 0.12, H); x.lineTo(W * 0.22, H * 0.68); x.lineTo(W * 0.78, H * 0.68); x.lineTo(W * 0.88, H); x.fill();
  x.strokeStyle = 'rgba(255,255,255,0.35)'; x.lineWidth = Math.max(2, W * 0.008);
  for (let i = 0; i < 6; i++) { x.beginPath(); x.moveTo(W * 0.15, H * (0.74 + i * 0.05)); x.lineTo(W * 0.85, H * (0.74 + i * 0.05)); x.stroke(); }
  x.fillStyle = '#d9a066'; x.beginPath(); x.ellipse(W / 2, H * 0.42, W * 0.19, H * 0.2, 0, 0, 7); x.fill();  // face
  x.fillStyle = '#1f2937'; x.beginPath(); x.ellipse(W / 2, H * 0.27, W * 0.2, H * 0.1, 0, Math.PI, 0); x.fill(); // hair
  x.fillStyle = '#111827';
  x.beginPath(); x.arc(W * 0.43, H * 0.42, W * 0.018, 0, 7); x.fill();
  x.beginPath(); x.arc(W * 0.57, H * 0.42, W * 0.018, 0, 7); x.fill();
  x.strokeStyle = '#7c2d12'; x.lineWidth = Math.max(2, W * 0.006);
  x.beginPath(); x.arc(W / 2, H * 0.5, W * 0.07, 0.15 * Math.PI, 0.85 * Math.PI); x.stroke();
  speckle(x, W, H, noiseN, 0.1);
  return c;
}
function saveInput(name, buf) { fs.writeFileSync(path.join(inputsDir, name), buf); return buf; }
const frontBuf = saveInput('dummy-front.jpg', cardOnTable('DUMMY CARD FRONT', '#7a5c3e'));
const backBuf = saveInput('dummy-back.jpg', cardOnTable('DUMMY CARD BACK', '#6b5138'));
const portraitBuf = saveInput('dummy-portrait.jpg', portrait(800, 1000, 6000).toBuffer('image/jpeg', 90));
const smallPortraitBuf = saveInput('dummy-portrait-small.jpg', portrait(240, 300, 250).toBuffer('image/jpeg', 88));
{ // noisy huge photo
  const c = createCanvas(1600, 2000), x = c.getContext('2d');
  const id = x.createImageData(1600, 2000);
  for (let i = 0; i < id.data.length; i += 4) {
    id.data[i] = rnd() * 255; id.data[i + 1] = rnd() * 255; id.data[i + 2] = rnd() * 255; id.data[i + 3] = 255;
  }
  x.putImageData(id, 0, 0);
  saveInput('dummy-noisy.jpg', c.toBuffer('image/jpeg', 92));
}
{ const c = createCanvas(800, 600), x = c.getContext('2d');
  x.fillStyle = '#9db3c8'; x.fillRect(0, 0, 800, 600); speckle(x, 800, 600, 300, 0.05);
  saveInput('dummy-solid.jpg', c.toBuffer('image/jpeg', 90)); }
{ const c = createCanvas(1200, 900), x = c.getContext('2d');          // alpha card on transparent bg
  drawCard(x, 150, 166, 900, 567, 'ALPHA DUMMY CARD');
  saveInput('dummy-alpha-card.png', c.toBuffer('image/png')); }
{ const c = createCanvas(800, 600); saveInput('dummy-transparent.png', c.toBuffer('image/png')); }
{ const c = createCanvas(800, 600), x = c.getContext('2d');
  x.fillStyle = '#000'; x.fillRect(0, 0, 800, 600); saveInput('dummy-black.jpg', c.toBuffer('image/jpeg', 90)); }
{ const c = createCanvas(800, 1000), x = c.getContext('2d');
  x.fillStyle = '#fff'; x.fillRect(0, 0, 800, 1000); saveInput('dummy-white.jpg', c.toBuffer('image/jpeg', 90)); }
{ const c = createCanvas(1200, 900), x = c.getContext('2d');          // card on BLACK table
  x.fillStyle = '#0a0a0a'; x.fillRect(0, 0, 1200, 900);
  drawCard(x, 250, 250, 700, 400, 'BLACK TABLE CARD');
  saveInput('dummy-black-table.jpg', c.toBuffer('image/jpeg', 90)); }

const img = (n) => ({ name: n, mime: n.endsWith('.png') ? 'image/png' : 'image/jpeg',
  buf: fs.readFileSync(path.join(inputsDir, n)), path: path.join(inputsDir, n) });
const front = img('dummy-front.jpg'), back = img('dummy-back.jpg'),
  portraitI = img('dummy-portrait.jpg'), noisy = img('dummy-noisy.jpg');
const geminiReply = (obj) => ({ ok: true, json: async () => ({ candidates: [{ content: { parts: [{ text: JSON.stringify(obj) }] } }] }) });
const kb = (b) => Math.round(b.length / 1024);

(async () => {
  // ----- v2.74 behaviour kept -----
  await test('dedupe 6-image duplicate bundle -> 3 distinct', () => {
    const six = [front, back, portraitI, { ...front, name: 'front-copy.jpg' }, { ...back, name: 'back-copy.jpg' }, { ...portraitI, name: 'photo-copy.jpg' }];
    const r = pa.dedupeBundleFiles(six, () => {});
    assert.strictEqual(r.files.length, 3); assert.strictEqual(r.dropped, 3);
    return '6 -> 3, dropped 3 identical';
  });
  await test('gate ok / missing / extra / name-empty', () => {
    assert.ok(pa.classifyGate([portraitI, back, front], { roles: ['photo', 'back', 'front'], name: 'TEST PERSON' }).ok);
    assert.ok(!pa.classifyGate([front, portraitI], { roles: ['front', 'photo'], name: 'TEST' }).ok);
    assert.ok(!pa.classifyGate([front, front, back, portraitI], { roles: ['front', 'front', 'back', 'photo'], name: 'TEST' }).ok);
    assert.ok(!pa.classifyGate([front, back, portraitI], { roles: ['front', 'back', 'photo'], name: '' }).ok);
  });
  await test('OCR: ALL 6 images, JSON mode, retry next model when name empty', async () => {
    const bodies = [];
    const replies = [
      { roles: ['front', 'back', 'photo', 'front', 'back', 'photo'], name: '', aadhaar_last4: '0000' },
      { roles: ['front', 'back', 'photo', 'front', 'back', 'photo'], name: 'TEST PERSON', aadhaar_last4: '0000' }];
    const fetchImpl = async (url, opt) => { bodies.push(JSON.parse(opt.body)); return geminiReply(replies[bodies.length - 1]); };
    const ocr = await pa.ocrAadhaar('dummy-key', 'model-a', [front, back, portraitI, front, back, portraitI], () => {}, { fetchImpl });
    assert.strictEqual(ocr.name, 'TEST PERSON'); assert.strictEqual(bodies.length, 2);
    assert.strictEqual(bodies[0].contents[0].parts.length, 7);
    assert.strictEqual(bodies[0].generationConfig.responseMimeType, 'application/json');
    return 'model=' + ocr._model + ' parts=7';
  });
  await test('crop validation: near-full-frame rejected, tight accepted', () => {
    assert.ok(!pa.validateCropBox({ x: 0, y: 0, w: 1, h: 1 }).ok);
    assert.ok(pa.validateCropBox({ x: 0.125, y: 0.24, w: 0.75, h: 0.51 }).ok);
  });
  await test('crop: Gemini near-full-frame -> local tight crop', async () => {
    const c = await pa.cropCard(front.buf, front.mime, { label: 'dummy-front.jpg (front)', geminiKey: 'k', model: 'm', fetchImpl: async () => geminiReply({ x: 0, y: 0, w: 1, h: 1 }) });
    assert.strictEqual(c.source, 'local'); assert.ok(!c.flagged && c.buf); assert.ok(c.bbox.w*c.bbox.h<=0.85, 'tight area');
    fs.writeFileSync(path.join(proofDir, 'crop-front-local.jpg'), c.buf);
    return 'bbox=' + JSON.stringify(c.bbox) + ' stats=' + JSON.stringify(c.stats);
  });
  await test('crop: Gemini tight box used (downscaled call, JSON mode)', async () => {
    let sent = null;
    const fetchImpl = async (url, opt) => { sent = JSON.parse(opt.body); return geminiReply({ x: 0.125, y: 0.184, w: 0.75, h: 0.63 }); };
    const c = await pa.cropCard(back.buf, back.mime, { label: 'dummy-back.jpg (back)', geminiKey: 'k', model: 'm', fetchImpl });
    assert.strictEqual(c.source, 'gemini'); assert.ok(!c.flagged);
    assert.strictEqual(sent.generationConfig.responseMimeType, 'application/json');
    fs.writeFileSync(path.join(proofDir, 'crop-back-gemini.jpg'), c.buf);
    return 'bbox=' + JSON.stringify(c.bbox);
  });
  await test('crop: solid/blank image -> flagged invalid, never a black success', async () => {
    const solid = img('dummy-solid.jpg');
    const c = await pa.cropCard(solid.buf, solid.mime, { label: 'solid', geminiKey: 'k', model: 'm', fetchImpl: async () => geminiReply({ x: 0, y: 0, w: 1, h: 1 }) });
    assert.ok(c.flagged);
    if (c.buf) { const st = await pa.imageStats(c.buf); assert.ok(pa.validateImageStats(st).ok, JSON.stringify(st)); }
    return 'source=' + c.source + ' invalid=' + !!c.invalid + ' reason=' + c.reason;
  });

  // ----- V2.75 image sanity -----
  await test('imageStats: black/white/transparent rejected, real card+portrait ok', async () => {
    for (const n of ['dummy-black.jpg', 'dummy-white.jpg', 'dummy-transparent.png']) {
      const st = await pa.imageStats(img(n).buf);
      assert.ok(st && !pa.validateImageStats(st).ok, n + ' ' + JSON.stringify(st));
    }
    for (const im of [front, portraitI]) {
      const st = await pa.imageStats(im.buf);
      assert.ok(pa.validateImageStats(st).ok, JSON.stringify(st));
      assert.ok(st.mean > 0 && st.stddev > 5 && st.width > 0 && st.aspect > 0);
    }
    const bst = await pa.imageStats(img('dummy-black.jpg').buf);
    const wst = await pa.imageStats(img('dummy-white.jpg').buf);
    const tst = await pa.imageStats(img('dummy-transparent.png').buf);
    return `black pctBlack=${bst.pctBlack} white pctWhite=${wst.pctWhite} transp pctTransparent=${tst.pctTransparent}`;
  });
  await test('alpha PNG card: crop is white-flattened, NOT black', async () => {
    const alpha = img('dummy-alpha-card.png');
    const c = await pa.cropCard(alpha.buf, alpha.mime, { label: 'alpha-card (front)', geminiKey: '' });
    assert.ok(c.buf, 'crop buf');
    const st = await pa.imageStats(c.buf);
    assert.ok(pa.validateImageStats(st).ok && st.pctBlack < 10, JSON.stringify(st));
    fs.writeFileSync(path.join(proofDir, 'crop-alpha-card.jpg'), c.buf);
    return 'source=' + c.source + ' pctBlack=' + st.pctBlack + ' pctWhite=' + st.pctWhite;
  });
  await test('encodeJpeg: transparent -> white corners (alpha never black)', async () => {
    const alpha = img('dummy-alpha-card.png');
    const r = await pa.encodeJpeg(alpha.buf, 1200, 88, false);
    const im = await loadImage(r.buf);
    const c = createCanvas(im.width, im.height), x = c.getContext('2d'); x.drawImage(im, 0, 0);
    const d = x.getImageData(5, 5, 1, 1).data;
    assert.ok(d[0] > 240 && d[1] > 240 && d[2] > 240, 'corner=' + [d[0], d[1], d[2]]);
    return 'corner rgb=' + [d[0], d[1], d[2]].join(',');
  });
  await test('cropWithBox: box outside frame throws (no black JPEG)', async () => {
    await assert.rejects(() => pa.cropWithBox(front.buf, { x: 0.99, y: 0.99, w: 0.5, h: 0.5 }));
    await assert.rejects(() => pa.cropWithBox(front.buf, { x: 2, y: 2, w: 0.5, h: 0.5 }));
  });
  await test('crop: Gemini box over BLACK table rejected -> local card crop', async () => {
    const bt = img('dummy-black-table.jpg');
    const fetchImpl = async () => geminiReply({ x: 0.01, y: 0.01, w: 0.45, h: 0.25 });   // all-black region
    const c = await pa.cropCard(bt.buf, bt.mime, { label: 'black-table (front)', geminiKey: 'k', model: 'm', fetchImpl });
    assert.ok(c.buf && c.source === 'local', 'source=' + c.source);
    const st = await pa.imageStats(c.buf);
    assert.ok(pa.validateImageStats(st).ok && st.pctBlack < 40, JSON.stringify(st));
    fs.writeFileSync(path.join(proofDir, 'crop-black-table-local.jpg'), c.buf);
    return 'source=local pctBlack=' + st.pctBlack + ' aspect=' + st.aspect;
  });
  await test('crop: black original -> invalid, buf null', async () => {
    const c = await pa.cropCard(img('dummy-black.jpg').buf, 'image/jpeg', { label: 'black (front)', geminiKey: '' });
    assert.ok(c.invalid && !c.buf && c.flagged);
    return c.reason;
  });

  // ----- PDF -----
  await test('PDF: front+back, <2MB, embedded images + rendered page pixel-checked', async () => {
    const fetchImpl = async () => geminiReply({ x: 0.125, y: 0.184, w: 0.75, h: 0.63 });
    const r = await pa.combineAadhaarPdf([front, back], { geminiKey: 'k', model: 'm', fetchImpl });
    assert.ok(r && r.buf.length > 1000 && r.buf.length < 2 * 1024 * 1024 && !r.flagged);
    const pdfPath = path.join(proofDir, 'aadhaar-front-back-dummy.pdf');
    fs.writeFileSync(pdfPath, r.buf);
    // extract embedded JPEG XObjects with pdf-lib and pixel-check each
    const { PDFDocument, PDFName, PDFRawStream } = require('pdf-lib');
    const doc = await PDFDocument.load(r.buf);
    const embedded = [];
    for (const [, obj] of doc.context.enumerateIndirectObjects()) {
      if (obj instanceof PDFRawStream) {
        const sub = obj.dict.get(PDFName.of('Subtype'));
        if (sub && sub.toString() === '/Image') embedded.push(Buffer.from(obj.getContents()));
      }
    }
    assert.strictEqual(embedded.length, 2, 'embedded images=' + embedded.length);
    const stats = [];
    for (const [i, b] of embedded.entries()) {
      const st = await pa.imageStats(b);
      assert.ok(pa.validateImageStats(st).ok, 'embedded ' + i + ' ' + JSON.stringify(st));
      stats.push(`img${i} ${st.width}x${st.height} black=${st.pctBlack}% white=${st.pctWhite}% std=${st.stddev}`);
      fs.writeFileSync(path.join(proofDir, 'pdf-embedded-' + i + '.jpg'), b);
    }
    // render the real PDF page (pdftoppm when available) and check halves
    let pageNote = 'pdftoppm unavailable, embedded-image check only';
    try {
      execFileSync('pdftoppm', ['-png', '-r', '80', '-f', '1', '-l', '1', pdfPath, path.join(proofDir, 'pdf-page')], { timeout: 60000 });
      const pagePng = fs.readdirSync(proofDir).find((n) => /^pdf-page.*\.png$/.test(n));
      const pageBuf = fs.readFileSync(path.join(proofDir, pagePng));
      const im = await loadImage(pageBuf);
      for (const [label, y0] of [['top(front)', 0], ['bottom(back)', Math.floor(im.height / 2)]]) {
        const c = createCanvas(im.width, Math.floor(im.height / 2)), x = c.getContext('2d');
        x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height);
        x.drawImage(im, 0, y0, im.width, c.height, 0, 0, c.width, c.height);
        const st = await pa.imageStats(c.toBuffer('image/png'));
        assert.ok(st.pctBlack < 30 && st.stddev > 5 && st.pctWhite < 97, label + ' ' + JSON.stringify(st));
        stats.push(`${label} black=${st.pctBlack}% white=${st.pctWhite}% std=${st.stddev}`);
      }
      pageNote = 'rendered ' + pagePng + ' ' + im.width + 'x' + im.height;
    } catch (e) { if (!/ENOENT/.test(e.message)) throw e; }
    return kb(r.buf) + ' KB; ' + stats.join('; ') + '; ' + pageNote;
  });
  await test('PDF: refuses 1 or 3 images (never slice first-two)', async () => {
    assert.strictEqual(await pa.combineAadhaarPdf([front], { geminiKey: '' }), null);
    assert.strictEqual(await pa.combineAadhaarPdf([front, back, portraitI], { geminiKey: '' }), null);
  });
  await test('PDF: black front / white back / transparent front -> null + reason, no black slot', async () => {
    for (const [bad, label] of [[img('dummy-black.jpg'), 'black-front'], [img('dummy-transparent.png'), 'transparent-front']]) {
      let reason = '';
      const r = await pa.combineAadhaarPdf([bad, back], { geminiKey: '', onInvalid: (x) => { reason = x; } });
      assert.strictEqual(r, null, label); assert.ok(reason.includes('front'), label + ' reason=' + reason);
    }
    let reason = '';
    const r = await pa.combineAadhaarPdf([front, img('dummy-white.jpg')], { geminiKey: '', onInvalid: (x) => { reason = x; } });
    assert.strictEqual(r, null); assert.ok(reason.includes('back'), reason);
    return 'all null with owner-alert reason';
  });
  await test('PDF: alpha-card front + back -> valid PDF, no black slot', async () => {
    const r = await pa.combineAadhaarPdf([img('dummy-alpha-card.png'), back], { geminiKey: '' });
    assert.ok(r && r.buf.length > 1000, 'pdf made');
    for (const c of r.crops) assert.ok(c.stats && c.stats.pctBlack < 40, JSON.stringify(c.stats));
    fs.writeFileSync(path.join(proofDir, 'aadhaar-alpha-front-dummy.pdf'), r.buf);
    return kb(r.buf) + ' KB crops=' + r.crops.map((c) => c.source + '(black ' + c.stats.pctBlack + '%)').join('+');
  });

  // ----- photo -----
  await test('photo compress: noisy huge -> 15-95KB hard-verified', async () => {
    const cp = await pa.compressPhotoUnder100KB(noisy.buf, noisy.mime);
    assert.ok(cp.buf.length < 100 * 1024 && cp.buf.length >= 15 * 1024, kb(cp.buf) + ' KB');
    return kb(noisy.buf) + ' KB -> ' + kb(cp.buf) + ' KB';
  });
  await test('photo compress: portrait -> 15-95KB, pixel-checked', async () => {
    const cp = await pa.compressPhotoUnder100KB(portraitI.buf, portraitI.mime);
    assert.ok(cp.buf.length >= 15 * 1024 && cp.buf.length < 100 * 1024, kb(cp.buf) + ' KB');
    assert.ok(pa.validateImageStats(cp.stats).ok);
    fs.writeFileSync(path.join(proofDir, 'processed-photo-dummy.jpg'), cp.buf);
    return kb(cp.buf) + ' KB std=' + cp.stats.stddev;
  });
  await test('photo compress: small portrait re-encoded bigger -> 15-95KB (no tiny file)', async () => {
    const small = img('dummy-portrait-small.jpg');
    const cp = await pa.compressPhotoUnder100KB(small.buf, small.mime);
    assert.ok(cp.buf.length >= 15 * 1024 && cp.buf.length < 100 * 1024, kb(small.buf) + ' -> ' + kb(cp.buf) + ' KB');
    fs.writeFileSync(path.join(proofDir, 'processed-photo-small.jpg'), cp.buf);
    return kb(small.buf) + ' KB -> ' + kb(cp.buf) + ' KB ' + cp.stats.width + 'x' + cp.stats.height;
  });
  await test('photo compress: blank white / black input throws', async () => {
    await assert.rejects(() => pa.compressPhotoUnder100KB(img('dummy-white.jpg').buf, 'image/jpeg'));
    await assert.rejects(() => pa.compressPhotoUnder100KB(img('dummy-black.jpg').buf, 'image/jpeg'));
  });
  const stubScript = (name, lines) => {
    const f = path.join(proofDir, name);
    fs.writeFileSync(f, lines.join('\n') + '\n');
    return f;
  };
  await test('bg removal: stub exit3 -> null', async () => {
    const stub = stubScript('stub-passport_sheet.py', ['import sys; sys.exit(3)']);
    assert.strictEqual(await pa.removeBgWhite(portraitI.buf, { scriptPath: stub, pythonTries: [['python3', []]] }), null);
  });
  await test('bg removal: stub blank-white ~1KB output -> null (Rajesh failure case)', async () => {
    const stub = stubScript('stub-passport_sheet-blank.py', [
      'import sys, io', 'from PIL import Image', 'sys.stdin.buffer.read()',
      'buf = io.BytesIO(); Image.new("RGB", (400, 500), (255,255,255)).save(buf, "JPEG", quality=80)',
      'sys.stdout.buffer.write(buf.getvalue())']);
    assert.strictEqual(await pa.removeBgWhite(portraitI.buf, { scriptPath: stub, pythonTries: [['python3', []]] }), null);
    return 'blank white rejected';
  });
  await test('bg removal: stub black output -> null', async () => {
    const stub = stubScript('stub-passport_sheet-black.py', [
      'import sys, io', 'from PIL import Image', 'sys.stdin.buffer.read()',
      'buf = io.BytesIO(); Image.new("RGB", (400, 500), (0,0,0)).save(buf, "JPEG", quality=80)',
      'sys.stdout.buffer.write(buf.getvalue())']);
    assert.strictEqual(await pa.removeBgWhite(portraitI.buf, { scriptPath: stub, pythonTries: [['python3', []]] }), null);
    return 'black rejected';
  });
  await test('bg removal: stub valid white-bg jpeg -> accepted', async () => {
    const stub = stubScript('stub-passport_sheet-ok.py', [
      'import sys, io', 'from PIL import Image',
      'im = Image.open(io.BytesIO(sys.stdin.buffer.read())).convert("RGB")',
      'out = Image.new("RGB", im.size, (255,255,255))',
      'out.paste(im.resize((int(im.width*0.7), int(im.height*0.8))), (int(im.width*0.15), int(im.height*0.1)))',
      'buf = io.BytesIO(); out.save(buf, "JPEG", quality=92)',
      'sys.stdout.buffer.write(buf.getvalue())']);
    const r = await pa.removeBgWhite(portraitI.buf, { scriptPath: stub, pythonTries: [['python3', []]] });
    assert.ok(r && r.buf.length > 8 * 1024 && r.stats && pa.validateImageStats(r.stats).ok && r.whiteStats && r.whiteStats.cornerWhite[0] && r.whiteStats.cornerWhite[1]);
    return 'stub filter -> ' + kb(r.buf) + ' KB (real rembg unproven here)';
  });
  await test('prepareCertPhoto: blank bg result -> ORIGINAL fallback + truthful warning, 15-95KB', async () => {
    const blank = img('dummy-white.jpg').buf;
    const prep = await pa.prepareCertPhoto(portraitI, { noFlood: true, removeBgImpl: async () => ({ buf: blank, mime: 'image/jpeg' }) });
    assert.strictEqual(prep.method, 'original');
    assert.ok(prep.warning.includes('background remove হয়নি, original photo দেওয়া হয়েছে নিজে দেখুন'), prep.warning);
    assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024, kb(prep.buf) + ' KB');
    assert.ok(pa.validateImageStats(prep.stats).ok);
    fs.writeFileSync(path.join(proofDir, 'photo-original-fallback.jpg'), prep.buf);
    return 'method=original ' + prep.sizeKB + ' KB warning ok';
  });
  await test('prepareCertPhoto: bg removal null/black -> original fallback', async () => {
    for (const impl of [async () => null, async () => ({ buf: img('dummy-black.jpg').buf, mime: 'image/jpeg' })]) {
      const prep = await pa.prepareCertPhoto(portraitI, { noFlood: true, removeBgImpl: impl });
      assert.strictEqual(prep.method, 'original');
      assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024);
    }
  });
  await test('prepareCertPhoto: valid white-bg -> method white-bg, no warning, 15-95KB', async () => {
    // simulate a real cut-out on white: portrait pasted smaller on white canvas
    const im = await loadImage(portraitI.buf);
    const c = createCanvas(800, 1000), x = c.getContext('2d');
    x.fillStyle = '#fff'; x.fillRect(0, 0, 800, 1000); x.drawImage(im, 100, 60, 600, 750);
    const whiteBg = c.toBuffer('image/jpeg', 92);
    const prep = await pa.prepareCertPhoto(portraitI, { removeBgImpl: async () => ({ buf: whiteBg, mime: 'image/jpeg' }) });
    assert.strictEqual(prep.method, 'white-bg', JSON.stringify({ m: prep.method, w: prep.warning }));
    assert.strictEqual(prep.warning, '');
    assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024, kb(prep.buf) + ' KB');
    fs.writeFileSync(path.join(proofDir, 'photo-white-bg.jpg'), prep.buf);
    return 'method=white-bg ' + prep.sizeKB + ' KB pctWhite=' + prep.stats.pctWhite;
  });
  await test('prepareCertPhoto: blank original photo -> buf null + warning', async () => {
    const prep = await pa.prepareCertPhoto(img('dummy-white.jpg'), { removeBgImpl: async () => null });
    assert.ok(!prep.buf && prep.method === 'invalid' && prep.warning.includes('আবার photo চান'));
    return prep.warning;
  });
  await test('passport_sheet.py cert_photo_white: alpha-zero/opaque rejected, subject ok', () => {
    const code = [
      'import passport_sheet as ps',
      'from PIL import Image, ImageDraw',
      'assert ps.cert_photo_white(Image.new("RGBA",(400,500),(120,80,60,0)))[0] is None, "alpha-zero"',
      'assert ps.cert_photo_white(Image.new("RGBA",(400,500),(120,80,60,255)))[0] is None, "opaque"',
      'im = Image.new("RGBA",(400,500),(0,0,0,0)); d = ImageDraw.Draw(im)',
      'd.ellipse([120,60,280,260], fill=(200,150,120,255)); d.rectangle([80,260,320,500], fill=(40,60,140,255))',
      'jpg, why = ps.cert_photo_white(im); assert jpg and len(jpg) > 3000, why',
      'print("py-gate-ok", len(jpg)//1024, "KB")',
    ].join('\n');
    const out = execFileSync('python3', ['-c', code], { cwd: __dirname, timeout: 60000 }).toString().trim();
    assert.ok(out.includes('py-gate-ok'), out);
    return out;
  });

  // ----- portal / contracts (v2.74 kept) -----
  await test('portal: no browser -> false + failed event', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '', profileDir: proofDir, customer: {}, log: () => {}, onEvent: (e) => evs.push(e.type) });
    assert.strictEqual(ok, false); assert.deepStrictEqual(evs, ['failed']);
  });
  await test('portal: CDP never answers -> false (no silent success claim)', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '/bin/true', profileDir: path.join(proofDir, 'profile'),
      customer: {}, log: () => {}, onEvent: (e) => evs.push(e.type),
      spawnImpl: () => ({ on() {}, unref() {} }), targetsImpl: async () => [], pollMs: 40, cdpFailMs: 200, deadlineMs: 5000 });
    assert.strictEqual(ok, false); assert.ok(evs.includes('opened') && evs.includes('failed') && !evs.includes('form-filled'));
    return 'events=' + evs.join(',');
  });
  await test('portal: claim only after form detected + fields filled (count)', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '/bin/true', profileDir: path.join(proofDir, 'profile'),
      customer: { name: 'TEST PERSON' }, log: () => {}, onEvent: (e) => evs.push(e),
      spawnImpl: () => ({ on() {}, unref() {} }),
      targetsImpl: async () => [{ type: 'page', url: 'https://wbpms.in/citizen/', webSocketDebuggerUrl: 'ws://dummy' }],
      evalImpl: async (ws, expr) => expr.startsWith('document.body') ? '' : JSON.stringify({ filled: 12, total: 12, form: true, otp: false }),
      pollMs: 40, cdpFailMs: 2000, deadlineMs: 600 });
    assert.strictEqual(ok, true);
    const types = evs.map((e) => e.type);
    assert.ok(types.indexOf('cdp-ok') < types.indexOf('form-filled'));
    assert.strictEqual(evs.find((e) => e.type === 'form-filled').total, 12);
    return 'events=' + types.join(',');
  });
  await test('persistent delivered ids: record -> reload -> present', () => {
    const f = path.join(proofDir, 'delivered-test.json');
    try { fs.unlinkSync(f); } catch {}
    agent.recordDeliveredId('DOC-TEST-1', 'form-filled', f);
    assert.ok(agent.loadDeliveredIds(f)['DOC-TEST-1']);
  });
  await test('contracts: v2.76 versions, Worker count contract, truthful Telegram photo line', () => {
    const src = fs.readFileSync(path.join(__dirname, 'local-print-server.js'), 'utf8');
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(__dirname, 'package.json'), 'utf8')).version, '2.76.0');
    assert.ok(src.includes("version: '2.76'"), 'presence version 2.76');
    assert.ok(fs.readFileSync(path.join(__dirname, 'printer_agent_gui.py'), 'utf8').includes('APP_VERSION = "2.76"'));
    assert.ok(!/sendMessage\(chat, batchCountText/.test(src) && !/tgSendText\(chat, batchCountText/.test(src));
    assert.ok(/batchFallbackText\(items\.length, batch\.failed\)/.test(src));
    assert.ok(agent.batchFallbackText(11, 0).includes('11'));
    assert.ok(/meta\.agent = 'windows'/.test(src) && src.includes("'x-agent-id': 'windows'"));
    for (const q of ['agent/wa/outbox?agent=windows', 'agent/owner-docs/ack?agent=windows', 'agent/owner-docs/file?agent=windows', 'watch=outbox&agent=windows'])
      assert.ok(src.includes(q), q);
    // Telegram photo line reflects actual method; warning text present
    assert.ok(src.includes("photoMethod === 'white-bg'"), 'photo method branch');
    assert.ok(src.includes('Photo: original (background remove হয়নি)'), 'truthful original line');
    assert.ok(src.includes('background remove হয়নি, original photo দেওয়া হয়েছে নিজে দেখুন'), 'fallback warning');
    assert.ok(!src.includes("'Photo: সাদা background, ' + Math.round(photoBuf.length / 1024) + ' KB' : '⚠️ Photo তৈরি হয়নি')"),
      'no unconditional white-bg claim');
    return 'versions + count contract + truthful photo line ok';
  });

  // ----- V2.76 tight crop on wood table + verified white-bg photo -----
  function drawWood(x, W, H) {
    x.fillStyle = '#7c5a36'; x.fillRect(0, 0, W, H);
    const plankH = Math.round(H / 5);
    for (let p = 0; p < 5; p++) {
      x.fillStyle = ['#86643c', '#75522f', '#8a683f', '#6f4e2c', '#7f5e38'][p];
      x.fillRect(0, p * plankH, W, plankH);
      x.fillStyle = 'rgba(40,24,10,0.55)'; x.fillRect(0, p * plankH, W, 3);
      for (let gline = 0; gline < 26; gline++) {   // grain stripes
        x.strokeStyle = `rgba(${52 + Math.floor(rnd() * 40)},${34 + Math.floor(rnd() * 26)},${14 + Math.floor(rnd() * 16)},${0.25 + rnd() * 0.4})`;
        x.lineWidth = 1 + rnd() * 2.5;
        x.beginPath();
        const gy = p * plankH + rnd() * plankH;
        x.moveTo(0, gy);
        for (let gx = 0; gx <= W; gx += 80) x.lineTo(gx, gy + Math.sin(gx / 130 + gline) * 5 + (rnd() - 0.5) * 4);
        x.stroke();
      }
      for (let knot = 0; knot < 2; knot++) {
        const kx = rnd() * W, ky = p * plankH + plankH * (0.25 + rnd() * 0.5);
        x.strokeStyle = 'rgba(48,30,14,0.7)'; x.lineWidth = 2;
        for (let r = 4; r < 20; r += 5) { x.beginPath(); x.ellipse(kx, ky, r * 1.7, r, 0, 0, 7); x.stroke(); }
      }
    }
    speckle(x, W, H, 3500, 0.1);
  }
  function drawCardSide(x, cx, cy, cw, ch, side) {
    x.fillStyle = 'rgba(0,0,0,0.35)'; x.fillRect(cx + 10, cy + 12, cw, ch);   // shadow
    x.fillStyle = '#f4f6ef'; x.fillRect(cx, cy, cw, ch);
    x.fillStyle = '#f59e0b'; x.fillRect(cx, cy, cw, ch * 0.15);
    x.fillStyle = '#ffffff'; x.font = `bold ${Math.round(ch * 0.085)}px sans-serif`;
    x.fillText(side === 'front' ? 'DUMMY CARD FRONT' : 'DUMMY CARD BACK', cx + cw * 0.3, cy + ch * 0.105);
    x.fillStyle = '#16a34a'; x.fillRect(cx, cy + ch * 0.15, cw, Math.max(4, ch * 0.015));
    x.strokeStyle = '#334155'; x.lineWidth = 3; x.strokeRect(cx + 2, cy + 2, cw - 4, ch - 4);
    if (side === 'front') {
      x.fillStyle = '#c7d2e0'; x.fillRect(cx + cw * 0.05, cy + ch * 0.24, cw * 0.2, ch * 0.52);
      x.fillStyle = '#d9a066'; x.beginPath(); x.ellipse(cx + cw * 0.15, cy + ch * 0.44, cw * 0.055, ch * 0.13, 0, 0, 7); x.fill();
      x.fillStyle = '#28418c'; x.fillRect(cx + cw * 0.08, cy + ch * 0.58, cw * 0.14, ch * 0.18);
      x.fillStyle = '#1f2937';
      for (let i = 0; i < 5; i++) x.fillRect(cx + cw * 0.31, cy + ch * (0.28 + i * 0.1), cw * (0.58 - i * 0.07), Math.max(5, ch * 0.022));
      x.font = `bold ${Math.round(ch * 0.09)}px monospace`; x.fillStyle = '#111827';
      x.fillText('XXXX XXXX 0000', cx + cw * 0.31, cy + ch * 0.92);
    } else {
      x.fillStyle = '#1f2937';
      for (let i = 0; i < 6; i++) x.fillRect(cx + cw * 0.06, cy + ch * (0.26 + i * 0.09), cw * (0.52 - (i % 3) * 0.08), Math.max(5, ch * 0.022));
      const qx = cx + cw * 0.72, qy = cy + ch * 0.3, qs = cw * 0.2, cell = qs / 12;   // QR-ish square
      x.fillStyle = '#ffffff'; x.fillRect(qx - 6, qy - 6, qs + 12, qs + 12);
      x.fillStyle = '#111827';
      for (let r = 0; r < 12; r++) for (let cc = 0; cc < 12; cc++)
        if (rnd() > 0.52) x.fillRect(qx + cc * cell, qy + r * cell, cell - 1, cell - 1);
      x.fillRect(qx, qy, cell * 3, cell * 3); x.fillRect(qx + qs - cell * 3, qy, cell * 3, cell * 3);
      x.fillStyle = '#ffffff'; x.fillRect(qx + cell, qy + cell, cell, cell);
      x.fillRect(qx + qs - cell * 2, qy + cell, cell, cell);
      x.font = `bold ${Math.round(ch * 0.07)}px monospace`; x.fillStyle = '#111827';
      x.fillText('XXXX XXXX 0000', cx + cw * 0.06, cy + ch * 0.92);
    }
  }
  function woodCase(name, W, H, cx, cy, cw, side) {
    const ch = Math.round(cw / 1.586);
    const c = createCanvas(W, H), x = c.getContext('2d');
    drawWood(x, W, H);
    drawCardSide(x, cx, cy, cw, ch, side);
    speckle(x, W, H, 900, 0.05);
    const buf = saveInput(name, c.toBuffer('image/jpeg', 90));
    return { name, buf, mime: 'image/jpeg', truth: { x: cx / W, y: cy / H, w: cw / W, h: ch / H } };
  }
  const iou = (a, b) => {
    const x0 = Math.max(a.x, b.x), y0 = Math.max(a.y, b.y);
    const x1 = Math.min(a.x + a.w, b.x + b.w), y1 = Math.min(a.y + a.h, b.y + b.h);
    const inter = Math.max(0, x1 - x0) * Math.max(0, y1 - y0);
    return inter / (a.w * a.h + b.w * b.h - inter);
  };
  const woodCases = [
    woodCase('wood-front-center.jpg', 1400, 1000, 320, 260, 760, 'front'),
    woodCase('wood-back-topleft-small.jpg', 1400, 1000, 70, 60, 560, 'back'),
    woodCase('wood-back-portrait.jpg', 1000, 1400, 110, 430, 780, 'back'),
    woodCase('wood-front-bottomright.jpg', 1400, 1000, 430, 360, 900, 'front'),
    woodCase('wood-front-portrait-small.jpg', 1000, 1400, 210, 180, 600, 'front'),
  ];
  for (const wc of woodCases) {
    await test('wood table tight crop (no Gemini): ' + wc.name, async () => {
      const c = await pa.cropCard(wc.buf, wc.mime, { label: wc.name, geminiKey: '' });
      assert.ok(c.buf && !c.flagged, 'flagged=' + c.flagged + ' reason=' + c.reason);
      assert.strictEqual(c.source, 'local');
      const area = c.bbox.w * c.bbox.h;
      assert.ok(area < 0.6, 'bbox area ' + area.toFixed(3) + ' must be <0.6 (truth ' + (wc.truth.w * wc.truth.h).toFixed(3) + ')');
      assert.ok(iou(c.bbox, wc.truth) > 0.8, 'IoU ' + iou(c.bbox, wc.truth).toFixed(3) + ' bbox=' + JSON.stringify(c.bbox));
      const frame = await pa.analyzeCardFrame(c.buf);   // card fills the crop
      assert.ok(frame.cardFill > 0.45, 'crop card-like fill ' + frame.cardFill);
      assert.ok(c.metrics && c.metrics.woodInBox < 0.25, 'wood in crop ' + JSON.stringify(c.metrics));
      fs.writeFileSync(path.join(proofDir, 'crop-' + wc.name), c.buf);
      return 'method=' + c.method + ' area=' + area.toFixed(3) + ' IoU=' + iou(c.bbox, wc.truth).toFixed(3) +
        ' cropCardFill=' + frame.cardFill + ' wood=' + c.metrics.woodInBox;
    });
  }
  await test('wood table: Gemini near-full-frame rejected -> local tight (never best-crop)', async () => {
    const wc = woodCases[0];
    const c = await pa.cropCard(wc.buf, wc.mime, { label: wc.name, geminiKey: 'k', model: 'm',
      fetchImpl: async () => geminiReply({ x: 0, y: 0, w: 1, h: 1 }) });
    assert.strictEqual(c.source, 'local'); assert.ok(!c.flagged);
    assert.ok(c.bbox.w * c.bbox.h < 0.6);
    return 'area=' + (c.bbox.w * c.bbox.h).toFixed(3);
  });
  await test('white table: edge-density local crop finds card (card-like mask is all-white)', async () => {
    const W = 1400, H = 1000, c = createCanvas(W, H), x = c.getContext('2d');
    x.fillStyle = '#f2f2ee'; x.fillRect(0, 0, W, H); speckle(x, W, H, 1200, 0.04);
    drawCardSide(x, 330, 270, 740, Math.round(740 / 1.586), 'front');
    const buf = saveInput('white-table-front.jpg', c.toBuffer('image/jpeg', 90));
    const frame = await pa.analyzeCardFrame(buf);
    const edge = frame.candidates.find((cand) => cand.method === 'edge');
    assert.ok(edge && edge.ok, 'edge candidate ok: ' + JSON.stringify(frame.candidates));
    const cr = await pa.cropCard(buf, 'image/jpeg', { label: 'white-table-front.jpg', geminiKey: '' });
    assert.ok(cr.buf && !cr.flagged && cr.source === 'local', JSON.stringify({ s: cr.source, f: cr.flagged, r: cr.reason }));
    assert.ok(cr.bbox.w * cr.bbox.h < 0.6, 'tight area ' + (cr.bbox.w * cr.bbox.h).toFixed(3));
    assert.ok(iou(cr.bbox, { x: 330 / W, y: 270 / H, w: 740 / W, h: Math.round(740 / 1.586) / H }) > 0.75, 'IoU');
    fs.writeFileSync(path.join(proofDir, 'crop-white-table-front.jpg'), cr.buf);
    return 'method=' + cr.method + ' area=' + (cr.bbox.w * cr.bbox.h).toFixed(3) + ' edgeArea=' + edge.metrics.area;
  });
  await test('validateCropBox V2.76: area>0.85 rejected unless card-filled+detail', () => {
    assert.ok(!pa.validateCropBox({ x: 0, y: 0, w: 1, h: 0.9 }).ok);
    assert.ok(!pa.validateCropBox({ x: 0, y: 0, w: 1, h: 1 }, { cardFill: 0.4, frameDetailOk: true, frameAspect: 1.4 }).ok);
    assert.ok(!pa.validateCropBox({ x: 0, y: 0, w: 1, h: 1 }, { cardFill: 0.8, frameDetailOk: false, frameAspect: 1.4 }).ok, 'solid pale wall');
    assert.ok(pa.validateCropBox({ x: 0, y: 0, w: 1, h: 1 }, { cardFill: 0.8, frameDetailOk: true, frameAspect: 1.4 }).ok, 'already-tight');
    assert.ok(pa.validateCropBox({ x: 0.1, y: 0.2, w: 0.7, h: 0.5 }, { cardFill: 0.3, frameAspect: 1.4 }).ok);
  });
  await test('crop: Gemini fail + local fail -> Gemini retry (2nd model, stricter) succeeds', async () => {
    const calls = [];
    const fetchImpl = async (url, opt) => {
      calls.push({ url, body: JSON.parse(opt.body) });
      return geminiReply(calls.length === 1 ? { x: 0, y: 0, w: 1, h: 1 } : { x: 0.2, y: 0.2, w: 0.6, h: 0.38 });
    };
    const c = await pa.cropCard(noisy.buf, noisy.mime, { label: 'noisy (front)', geminiKey: 'k', model: 'model-a', fetchImpl });
    assert.strictEqual(calls.length, 2, 'gemini + retry calls');
    assert.ok(!calls[0].url.includes('model-a') === false);
    assert.ok(!calls[1].url.includes('model-a'), 'retry uses a second model: ' + calls[1].url);
    assert.ok(/RETRY/.test(calls[1].body.contents[0].parts[0].text), 'stricter retry prompt');
    assert.strictEqual(c.source, 'gemini-retry'); assert.ok(!c.flagged && c.buf);
    return 'source=gemini-retry area=' + (c.bbox.w * c.bbox.h).toFixed(3);
  });
  await test('crop: all routes fail -> flagged ORIGINAL, untight box never best-crop', async () => {
    let calls = 0;
    const fetchImpl = async () => { calls++; return geminiReply({ x: 0.01, y: 0.01, w: 0.98, h: 0.98 }); };
    const c = await pa.cropCard(noisy.buf, noisy.mime, { label: 'noisy (back)', geminiKey: 'k', model: 'model-a', fetchImpl });
    assert.strictEqual(calls, 2, 'gemini + retry both tried before fallback');
    assert.strictEqual(c.source, 'original'); assert.ok(c.flagged && c.buf);
    assert.ok(/tight হয়নি/.test(c.reason) && /original/.test(c.reason), c.reason);
    return 'flagged original, reason truthful';
  });
  await test('PDF from wood-table front (landscape) + back (portrait photo), no Gemini', async () => {
    const r = await pa.combineAadhaarPdf([woodCases[0], woodCases[2]], { geminiKey: '' });
    assert.ok(r && r.buf.length > 1000 && r.buf.length < 2 * 1024 * 1024, 'pdf bytes');
    assert.ok(!r.flagged, 'warnings=' + JSON.stringify(r.warnings));
    for (const cr of r.crops) {
      assert.strictEqual(cr.source, 'local');
      assert.ok(cr.bbox.w * cr.bbox.h < 0.6, 'crop area ' + (cr.bbox.w * cr.bbox.h).toFixed(3));
    }
    const pdfPath = path.join(proofDir, 'aadhaar-wood-table-dummy.pdf');
    fs.writeFileSync(pdfPath, r.buf);
    let note = 'pdftoppm unavailable';
    try {
      execFileSync('pdftoppm', ['-png', '-r', '90', '-f', '1', '-l', '1', pdfPath, path.join(proofDir, 'wood-pdf-page')], { timeout: 60000 });
      const pagePng = fs.readdirSync(proofDir).find((n) => /^wood-pdf-page.*\.png$/.test(n));
      const im = await loadImage(fs.readFileSync(path.join(proofDir, pagePng)));
      const st = await pa.imageStats(fs.readFileSync(path.join(proofDir, pagePng)));
      assert.ok(st.pctBlack < 30 && st.stddev > 5, JSON.stringify(st));
      note = 'rendered ' + pagePng + ' ' + im.width + 'x' + im.height;
    } catch (e) { if (!/ENOENT/.test(e.message)) throw e; }
    return kb(r.buf) + ' KB crops=' + r.crops.map((cr) => cr.source + '/' + (cr.bbox.w * cr.bbox.h).toFixed(2)).join('+') + '; ' + note;
  });
  // ----- photo white background -----
  function colouredPortrait(name, bgTop, bgBottom, busy) {
    const W = 800, H = 1000, c = createCanvas(W, H), x = c.getContext('2d');
    if (busy) {
      for (let yy = 0; yy < H; yy += 40) for (let xx = 0; xx < W; xx += 40) {
        x.fillStyle = `hsl(${(xx * 7 + yy * 13) % 360},70%,${30 + ((xx + yy) % 40)}%)`;
        x.fillRect(xx, yy, 40, 40);
      }
    } else {
      const g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, bgTop); g.addColorStop(1, bgBottom);
      x.fillStyle = g; x.fillRect(0, 0, W, H);
    }
    x.fillStyle = '#7c2d12'; x.beginPath();   // shirt (shoulders low, corners stay background)
    x.moveTo(W * 0.2, H); x.lineTo(W * 0.3, H * 0.7); x.lineTo(W * 0.7, H * 0.7); x.lineTo(W * 0.8, H); x.fill();
    x.fillStyle = '#d9a066'; x.beginPath(); x.ellipse(W / 2, H * 0.42, W * 0.17, H * 0.19, 0, 0, 7); x.fill();
    x.fillStyle = '#1f2937'; x.beginPath(); x.ellipse(W / 2, H * 0.28, W * 0.18, H * 0.09, 0, Math.PI, 0); x.fill();
    x.fillStyle = '#111827';
    x.beginPath(); x.arc(W * 0.44, H * 0.42, 9, 0, 7); x.fill();
    x.beginPath(); x.arc(W * 0.56, H * 0.42, 9, 0, 7); x.fill();
    x.strokeStyle = '#7c2d12'; x.lineWidth = 5;
    x.beginPath(); x.arc(W / 2, H * 0.5, W * 0.06, 0.15 * Math.PI, 0.85 * Math.PI); x.stroke();
    speckle(x, W, H, 2500, 0.07);
    return { name, mime: 'image/jpeg', buf: saveInput(name, c.toBuffer('image/jpeg', 90)) };
  }
  const coloured = colouredPortrait('portrait-coloured-bg.jpg', '#0e7c86', '#0a5a66', false);
  await test('photo: rembg unavailable -> flood-fill whitens plain coloured bg, corners >240, 15-95KB', async () => {
    const prep = await pa.prepareCertPhoto(coloured, {
      removeBgImpl: async (b, o) => { if (o && o.onReason) o.onReason('passport_sheet.py Agent folder-এ পাওয়া যায়নি (simulated)'); return null; } });
    assert.strictEqual(prep.method, 'white-bg', JSON.stringify({ m: prep.method, w: prep.warning }));
    assert.strictEqual(prep.bgMethod, 'flood-fill');
    assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024, kb(prep.buf) + ' KB');
    const v = await pa.verifyWhiteBg(prep.buf);
    assert.ok(v.ok, v.reason);
    assert.ok(v.stats.cornerWhite.every(Boolean), 'all 4 corners >240: ' + JSON.stringify(v.stats.corners));
    assert.ok(v.stats.centerNonWhiteFrac > 0.15, 'subject preserved centre ' + v.stats.centerNonWhiteFrac);
    { // dark hair must survive flood-fill (gradient barrier)
      const im2 = await loadImage(prep.buf);
      const hc = createCanvas(im2.width, im2.height), hx = hc.getContext('2d');
      hx.drawImage(im2, 0, 0);
      const hd = hx.getImageData(Math.round(im2.width * 0.42), Math.round(im2.height * 0.2),
        Math.round(im2.width * 0.16), Math.round(im2.height * 0.07)).data;
      let dark = 0, tot = 0;
      for (let ii = 0; ii < hd.length; ii += 4) { tot++; if (hd[ii] < 90 && hd[ii + 1] < 90 && hd[ii + 2] < 110) dark++; }
      assert.ok(dark / tot > 0.25, 'hair preserved dark frac ' + (dark / tot).toFixed(2));
    }
    fs.writeFileSync(path.join(proofDir, 'photo-flood-white.jpg'), prep.buf);
    const im = await loadImage(prep.buf);
    const pc = createCanvas(im.width, im.height), px = pc.getContext('2d');
    px.fillStyle = '#fff'; px.fillRect(0, 0, im.width, im.height); px.drawImage(im, 0, 0);
    fs.writeFileSync(path.join(proofDir, 'photo-flood-white.png'), pc.toBuffer('image/png'));
    return 'method=white-bg/flood-fill ' + prep.sizeKB + ' KB corners=' + v.stats.corners.map((m) => m.join(',')).join(' / ');
  });
  await test('photo: busy background + no rembg -> ORIGINAL + truthful reason (never false white)', async () => {
    const busy = colouredPortrait('portrait-busy-bg.jpg', '', '', true);
    const prep = await pa.prepareCertPhoto(busy, { removeBgImpl: async () => null });
    assert.strictEqual(prep.method, 'original');
    assert.ok(/background remove হয়নি, original photo/.test(prep.warning), prep.warning);
    assert.ok(/plain নয়|কারণ/.test(prep.warning), prep.warning);
    assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024);
    return prep.warning.slice(0, 140);
  });
  await test('verifyWhiteBg: coloured corners rejected, white corners + subject accepted', async () => {
    const bad = await pa.verifyWhiteBg(coloured.buf);
    assert.ok(!bad.ok, 'coloured bg must fail');
    const prep = await pa.prepareCertPhoto(coloured, { removeBgImpl: async () => null });
    const good = await pa.verifyWhiteBg(prep.buf);
    assert.ok(good.ok && good.stats.cornerWhite[0] && good.stats.cornerWhite[1], JSON.stringify(good.stats));
    return 'bad rejected (' + bad.reason + '), good corners ' + good.stats.corners.map((m) => m.join(',')).join(' / ');
  });
  await test('removeBgWhite: missing script -> null + exact reason (PC root cause)', async () => {
    let reason = '';
    const r = await pa.removeBgWhite(coloured.buf, { scriptPath: path.join(proofDir, 'no-such-passport_sheet.py'),
      onReason: (x) => { reason = x; } });
    assert.strictEqual(r, null);
    assert.ok(/passport_sheet\.py Agent folder-এ পাওয়া যায়নি/.test(reason), reason);
    return reason.slice(0, 120);
  });
  await test('contracts V2.76: zip ships passport_sheet.py, GUI extracts it, embedded portal in sync', () => {
    const wf = fs.readFileSync(path.join(__dirname, '.github', 'workflows', 'build-exe.yml'), 'utf8');
    assert.ok(/Copy-Item[^\n]*passport_sheet\.py[^\n]*package\\/.test(wf), 'zip pack list includes passport_sheet.py');
    assert.ok(wf.includes('passport_sheet.py NOT in package zip'), 'build fails if missing');
    const gui = fs.readFileSync(path.join(__dirname, 'printer_agent_gui.py'), 'utf8');
    assert.ok(gui.includes('def ensure_passport_sheet_file') && gui.includes('_MEIPASS'), 'GUI extraction');
    const paSrc = fs.readFileSync(path.join(__dirname, 'portal-auto.js'), 'utf8');
    const lpsSrc = fs.readFileSync(path.join(__dirname, 'local-print-server.js'), 'utf8');
    const body = paSrc.slice(paSrc.indexOf('/* Rajesh Shop Portal Auto'), paSrc.indexOf('module.exports = {'));
    const i = lpsSrc.indexOf('function makePortalAuto() {\n') + 'function makePortalAuto() {\n'.length;
    const j = lpsSrc.indexOf('return { PORTAL_URL,', i);
    assert.strictEqual(lpsSrc.slice(i, j), body, 'embedded portal-auto body identical');
    assert.ok(lpsSrc.includes('removebgKey') && lpsSrc.includes('photoBgMethod'), 'key passed + method recorded');
    return 'zip pack + GUI extract + identical embedded body ok';
  });

  // ----- proof contact sheet -----
  try {
    const names = ['inputs/wood-front-center.jpg', 'crop-wood-front-center.jpg',
      'inputs/wood-back-portrait.jpg', 'crop-wood-back-portrait.jpg',
      'inputs/portrait-coloured-bg.jpg', 'photo-flood-white.png',
      'crop-front-local.jpg', 'photo-white-bg.jpg', 'photo-original-fallback.jpg']
      .filter((n) => fs.existsSync(path.join(proofDir, n)));
    const pagePng = fs.readdirSync(proofDir).find((n) => /^pdf-page.*\.png$/.test(n));
    if (pagePng) names.push(pagePng);
    const cellW = 420, cellH = 340, cols = 3, rows = Math.ceil(names.length / cols);
    const sheet = createCanvas(cols * cellW, rows * cellH), x = sheet.getContext('2d');
    x.fillStyle = '#111827'; x.fillRect(0, 0, sheet.width, sheet.height);
    for (const [i, n] of names.entries()) {
      const im = await loadImage(fs.readFileSync(path.join(proofDir, n)));
      const cx = (i % cols) * cellW, cy = Math.floor(i / cols) * cellH;
      const k = Math.min((cellW - 16) / im.width, (cellH - 44) / im.height);
      x.fillStyle = '#fff'; x.fillRect(cx + 8, cy + 8, cellW - 16, cellH - 44);
      x.drawImage(im, cx + (cellW - im.width * k) / 2, cy + 8 + (cellH - 44 - im.height * k) / 2, im.width * k, im.height * k);
      x.fillStyle = '#f9fafb'; x.font = 'bold 17px sans-serif'; x.fillText(n, cx + 12, cy + cellH - 14);
    }
    fs.writeFileSync(path.join(proofDir, 'proof-contact-sheet.png'), sheet.toBuffer('image/png'));
  } catch (e) { console.log('contact sheet skipped:', e.message); }

  const failed = results.filter((r) => !r.ok);
  fs.writeFileSync(path.join(proofDir, 'test-results.json'), JSON.stringify(results, null, 2));
  console.log('\n' + (results.length - failed.length) + '/' + results.length + ' passed');
  process.exit(failed.length ? 1 : 0);
})();
