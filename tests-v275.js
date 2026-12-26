'use strict';
/* V2.75 dummy tests (synthetic images only, stubbed Gemini/CDP/rembg - no real
 * customer data, no network). Inputs are GENERATED here with @napi-rs/canvas.
 * Run:  node tests-v275.js [proofDir]
 * Focus: black/blank can never pass the certificate image pipeline. */
const fs = require('fs'), path = require('path'), assert = require('assert');
const { execFileSync } = require('child_process');
const pa = require('./portal-auto');
const agent = require('./local-print-server');
const proofDir = process.argv[2] || path.join(__dirname, '..', 'agent-v275-proof');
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
    assert.strictEqual(c.source, 'local'); assert.ok(!c.flagged && c.buf);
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
      'buf = io.BytesIO(); im.save(buf, "JPEG", quality=92)',
      'sys.stdout.buffer.write(buf.getvalue())']);
    const r = await pa.removeBgWhite(portraitI.buf, { scriptPath: stub, pythonTries: [['python3', []]] });
    assert.ok(r && r.buf.length > 8 * 1024 && r.stats && pa.validateImageStats(r.stats).ok);
    return 'stub filter -> ' + kb(r.buf) + ' KB (real rembg unproven here)';
  });
  await test('prepareCertPhoto: blank bg result -> ORIGINAL fallback + truthful warning, 15-95KB', async () => {
    const blank = img('dummy-white.jpg').buf;
    const prep = await pa.prepareCertPhoto(portraitI, { removeBgImpl: async () => ({ buf: blank, mime: 'image/jpeg' }) });
    assert.strictEqual(prep.method, 'original');
    assert.ok(prep.warning.includes('background remove হয়নি, original photo দেওয়া হয়েছে নিজে দেখুন'), prep.warning);
    assert.ok(prep.buf.length >= 15 * 1024 && prep.buf.length < 100 * 1024, kb(prep.buf) + ' KB');
    assert.ok(pa.validateImageStats(prep.stats).ok);
    fs.writeFileSync(path.join(proofDir, 'photo-original-fallback.jpg'), prep.buf);
    return 'method=original ' + prep.sizeKB + ' KB warning ok';
  });
  await test('prepareCertPhoto: bg removal null/black -> original fallback', async () => {
    for (const impl of [async () => null, async () => ({ buf: img('dummy-black.jpg').buf, mime: 'image/jpeg' })]) {
      const prep = await pa.prepareCertPhoto(portraitI, { removeBgImpl: impl });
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
  await test('contracts: v2.75 versions, Worker count contract, truthful Telegram photo line', () => {
    const src = fs.readFileSync(path.join(__dirname, 'local-print-server.js'), 'utf8');
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(__dirname, 'package.json'), 'utf8')).version, '2.75.0');
    assert.ok(src.includes("version: '2.75'"), 'presence version 2.75');
    assert.ok(fs.readFileSync(path.join(__dirname, 'printer_agent_gui.py'), 'utf8').includes('APP_VERSION = "2.75"'));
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

  // ----- proof contact sheet -----
  try {
    const names = ['inputs/dummy-front.jpg', 'crop-front-local.jpg', 'crop-alpha-card.jpg',
      'crop-black-table-local.jpg', 'photo-white-bg.jpg', 'photo-original-fallback.jpg'];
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
