'use strict';
/* V2.74 dummy tests (synthetic images only, stubbed Gemini/CDP - no real
 * customer data, no network). Run:
 *   NODE_PATH=<deps>/node_modules node tests-v274.js <proofDir> <inputsDir> */
const fs = require('fs'), path = require('path'), assert = require('assert');
const pa = require('./portal-auto');
const agent = require('./local-print-server');
const proofDir = process.argv[2] || path.join(__dirname, '..', 'agent-v274-proof');
const inputsDir = process.argv[3] || path.join(proofDir, 'inputs');
fs.mkdirSync(proofDir, { recursive: true });
const results = [];
const test = async (name, fn) => {
  try { const note = await fn(); results.push({ name, ok: true, note: note || '' }); console.log('PASS', name, note || ''); }
  catch (e) { results.push({ name, ok: false, note: e.message }); console.log('FAIL', name, '-', e.message); }
};
const img = (n) => ({ name: n, mime: 'image/jpeg', buf: fs.readFileSync(path.join(inputsDir, n)), path: path.join(inputsDir, n) });
const front = img('dummy-front.jpg'), back = img('dummy-back.jpg'), portrait = img('dummy-portrait.jpg'), noisy = img('dummy-noisy.jpg');
const geminiReply = (obj) => ({ ok: true, json: async () => ({ candidates: [{ content: { parts: [{ text: JSON.stringify(obj) }] } }] }) });

(async () => {
  await test('dedupe 6-image duplicate bundle -> 3 distinct', () => {
    const six = [front, back, portrait,
      { ...front, name: 'front-copy.jpg' }, { ...back, name: 'back-copy.jpg' }, { ...portrait, name: 'photo-copy.jpg' }];
    const r = pa.dedupeBundleFiles(six, () => {});
    assert.strictEqual(r.files.length, 3); assert.strictEqual(r.dropped, 3);
    return '6 -> 3, dropped 3 identical';
  });
  await test('dedupe keeps similar-but-different page (no perceptual drop)', () => {
    const tweaked = { ...front, name: 'front2.jpg', buf: Buffer.concat([front.buf, Buffer.from([0])]) };
    const r = pa.dedupeBundleFiles([front, tweaked], () => {});
    assert.strictEqual(r.files.length, 2);
  });
  await test('gate ok: exactly front+back+photo+name, any order', () => {
    const g = pa.classifyGate([portrait, back, front], { roles: ['photo', 'back', 'front'], name: 'TEST PERSON' });
    assert.ok(g.ok); assert.strictEqual(g.ordered.front, front); assert.strictEqual(g.ordered.photo, portrait);
  });
  await test('gate stops: missing back', () => {
    const g = pa.classifyGate([front, portrait], { roles: ['front', 'photo'], name: 'TEST' });
    assert.ok(!g.ok && g.missing.includes('back') && !g.ordered);
    return 'missing=' + g.missing.join(',');
  });
  await test('gate stops: extra front x2 (no first-two slice)', () => {
    const g = pa.classifyGate([front, front, back, portrait], { roles: ['front', 'front', 'back', 'photo'], name: 'TEST' });
    assert.ok(!g.ok && g.extra.join().includes('front x2'));
    return 'extra=' + g.extra.join(',');
  });
  await test('gate stops: name empty / roles mismatch / other', () => {
    assert.ok(!pa.classifyGate([front, back, portrait], { roles: ['front', 'back', 'photo'], name: '' }).ok);
    assert.ok(!pa.classifyGate([front, back, portrait], { roles: ['front', 'back'], name: 'TEST' }).ok);
    const g = pa.classifyGate([front, back, portrait], { roles: ['front', 'back', 'other'], name: 'TEST' });
    assert.ok(!g.ok && g.missing.includes('photo'));
  });
  await test('OCR: ALL 6 images, JSON mode, retry next model when name empty', async () => {
    const bodies = [];
    const replies = [
      { roles: ['front', 'back', 'photo', 'front', 'back', 'photo'], name: '', aadhaar_last4: '0000' },
      { roles: ['front', 'back', 'photo', 'front', 'back', 'photo'], name: 'TEST PERSON', aadhaar_last4: '0000' }];
    const fetchImpl = async (url, opt) => { bodies.push(JSON.parse(opt.body)); return geminiReply(replies[bodies.length - 1]); };
    const six = [front, back, portrait, front, back, portrait];
    const ocr = await pa.ocrAadhaar('dummy-key', 'model-a', six, () => {}, { fetchImpl });
    assert.strictEqual(ocr.name, 'TEST PERSON');
    assert.strictEqual(bodies.length, 2, 'retried next model');
    assert.strictEqual(bodies[0].contents[0].parts.length, 7, 'text + ALL 6 images');
    assert.strictEqual(bodies[0].generationConfig.responseMimeType, 'application/json');
    return 'model=' + ocr._model + ' parts=7 json-mode=yes';
  });
  await test('crop validation: near-full-frame rejected, tight accepted', () => {
    assert.ok(!pa.validateCropBox({ x: 0, y: 0, w: 1, h: 1 }).ok);
    assert.ok(!pa.validateCropBox({ x: 0.01, y: 0.01, w: 0.98, h: 0.95 }).ok);
    assert.ok(pa.validateCropBox({ x: 0.125, y: 0.24, w: 0.75, h: 0.51 }).ok);
  });
  await test('crop: Gemini near-full-frame -> local tight crop', async () => {
    const fetchImpl = async () => geminiReply({ x: 0, y: 0, w: 1, h: 1 });
    const c = await pa.cropCard(front.buf, front.mime, { label: 'dummy-front.jpg (front)', geminiKey: 'k', model: 'm', fetchImpl });
    assert.strictEqual(c.source, 'local'); assert.ok(!c.flagged);
    fs.writeFileSync(path.join(proofDir, 'crop-front-local.jpg'), c.buf);
    return 'bbox=' + JSON.stringify(c.bbox);
  });
  await test('crop: Gemini tight box used (downscaled call, JSON mode)', async () => {
    let sent = null;
    const fetchImpl = async (url, opt) => { sent = JSON.parse(opt.body); return geminiReply({ x: 0.125, y: 0.244, w: 0.75, h: 0.511 }); };
    const c = await pa.cropCard(back.buf, back.mime, { label: 'dummy-back.jpg (back)', geminiKey: 'k', model: 'm', fetchImpl });
    assert.strictEqual(c.source, 'gemini'); assert.ok(!c.flagged);
    assert.strictEqual(sent.generationConfig.responseMimeType, 'application/json');
    fs.writeFileSync(path.join(proofDir, 'crop-back-gemini.jpg'), c.buf);
    return 'bbox=' + JSON.stringify(c.bbox);
  });
  await test('crop: no tight crop anywhere -> best used but FLAGGED', async () => {
    const fetchImpl = async () => geminiReply({ x: 0, y: 0, w: 1, h: 1 });
    const solid = img('dummy-solid.jpg');
    const c = await pa.cropCard(solid.buf, solid.mime, { label: 'portrait-as-card', geminiKey: 'k', model: 'm', fetchImpl });
    assert.ok(c.flagged, 'flagged=' + c.flagged + ' source=' + c.source);
    return 'source=' + c.source + ' reason=' + c.reason;
  });
  await test('PDF: front+back only, <2MB, crops recorded', async () => {
    const fetchImpl = async (url, opt) => {
      return geminiReply({ x: 0.125, y: 0.244, w: 0.75, h: 0.511 });
    };
    const r = await pa.combineAadhaarPdf([front, back], { geminiKey: 'k', model: 'm', fetchImpl });
    assert.ok(r && r.buf.length > 1000 && r.buf.length < 2 * 1024 * 1024);
    assert.strictEqual(r.crops.length, 2); assert.ok(!r.flagged);
    fs.writeFileSync(path.join(proofDir, 'aadhaar-front-back-dummy.pdf'), r.buf);
    return Math.round(r.buf.length / 1024) + ' KB, crops=' + r.crops.map(c => c.source).join('+');
  });
  await test('PDF: refuses 1 or 3 images (never slice first-two)', async () => {
    assert.strictEqual(await pa.combineAadhaarPdf([front], { geminiKey: '' }), null);
    assert.strictEqual(await pa.combineAadhaarPdf([front, back, portrait], { geminiKey: '' }), null);
  });
  await test('photo compress: noisy 4.8MB -> <100KB hard-verified', async () => {
    const cp = await pa.compressPhotoUnder100KB(noisy.buf, noisy.mime);
    assert.ok(cp.buf.length < 100 * 1024, cp.buf.length + ' bytes');
    return Math.round(noisy.buf.length / 1024) + ' KB -> ' + Math.round(cp.buf.length / 1024) + ' KB';
  });
  await test('photo processed proof (compress; bg-removal unproven in this env)', async () => {
    const cp = await pa.compressPhotoUnder100KB(portrait.buf, portrait.mime);
    assert.ok(cp.buf.length < 100 * 1024);
    fs.writeFileSync(path.join(proofDir, 'processed-photo-dummy.jpg'), cp.buf);
    return Math.round(cp.buf.length / 1024) + ' KB';
  });
  await test('bg removal: missing passport_sheet.py -> null (alert path, no silent original)', async () => {
    // Do NOT call the real passport_sheet.py here: ensure_rembg would try a
    // one-time pip install in this env. Force failure via a stub script that
    // exits 3 (the --cert-photo-filter contract when no remover is available):
    const stub = path.join(proofDir, 'stub-passport_sheet.py');
    fs.writeFileSync(stub, 'import sys; sys.exit(3)\n');
    const r2 = await pa.removeBgWhite(portrait.buf, { scriptPath: stub, pythonTries: [['python3', []]] });
    assert.strictEqual(r2, null);
    return 'stub-exit3 -> null';
  });
  await test('bg removal: filter contract success -> white jpeg accepted', async () => {
    const stub = path.join(proofDir, 'stub-passport_sheet-ok.py');
    fs.writeFileSync(stub, [
      'import sys, io',
      'from PIL import Image',
      'data = sys.stdin.buffer.read()',
      'im = Image.open(io.BytesIO(data)).convert("RGB")',
      'white = Image.new("RGB", im.size, (255,255,255)); white.paste(im, (0,0))',
      'buf = io.BytesIO(); white.save(buf, "JPEG", quality=92)',
      'sys.stdout.buffer.write(buf.getvalue())', ''].join('\n'));
    const r = await pa.removeBgWhite(portrait.buf, { scriptPath: stub, pythonTries: [['python3', []]] });
    assert.ok(r && r.buf.length > 500 && r.mime === 'image/jpeg');
    return 'stub filter -> ' + Math.round(r.buf.length / 1024) + ' KB jpeg (real rembg unproven here)';
  });
  await test('portal: no browser -> false + failed event', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '', profileDir: proofDir, customer: {}, log: () => {}, onEvent: e => evs.push(e.type) });
    assert.strictEqual(ok, false); assert.deepStrictEqual(evs, ['failed']);
  });
  await test('portal: CDP never answers -> false (no silent success claim)', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '/bin/true', profileDir: path.join(proofDir, 'profile'),
      customer: {}, log: () => {}, onEvent: e => evs.push(e.type),
      spawnImpl: () => ({ on() {}, unref() {} }), targetsImpl: async () => [],
      pollMs: 40, cdpFailMs: 200, deadlineMs: 5000 });
    assert.strictEqual(ok, false); assert.ok(evs.includes('opened') && evs.includes('failed') && !evs.includes('form-filled'));
    return 'events=' + evs.join(',');
  });
  await test('portal: claim only after form detected + fields filled (count)', async () => {
    const evs = [];
    const ok = await pa.openPortalAndFill({ browser: '/bin/true', profileDir: path.join(proofDir, 'profile'),
      customer: { name: 'TEST PERSON' }, log: () => {}, onEvent: e => evs.push(e),
      spawnImpl: () => ({ on() {}, unref() {} }),
      targetsImpl: async () => [{ type: 'page', url: 'https://wbpms.in/citizen/', webSocketDebuggerUrl: 'ws://dummy' }],
      evalImpl: async (ws, expr) => expr.startsWith('document.body') ? '' : JSON.stringify({ filled: 12, total: 12, form: true, otp: false }),
      pollMs: 40, cdpFailMs: 2000, deadlineMs: 600 });
    assert.strictEqual(ok, true);
    const types = evs.map(e => e.type);
    assert.ok(types.indexOf('cdp-ok') < types.indexOf('form-filled'));
    assert.strictEqual(evs.find(e => e.type === 'form-filled').total, 12);
    return 'events=' + types.join(',');
  });
  await test('persistent delivered ids: record -> reload -> present', () => {
    const f = path.join(proofDir, 'delivered-test.json');
    try { fs.unlinkSync(f); } catch {}
    agent.recordDeliveredId('DOC-TEST-1', 'form-filled', f);
    const loaded = agent.loadDeliveredIds(f);
    assert.ok(loaded['DOC-TEST-1'] && loaded['DOC-TEST-1'].stage === 'form-filled');
  });
  await test('batch contract: no Agent count ack in forward paths, fallback exists', () => {
    const src = fs.readFileSync(path.join(__dirname, 'local-print-server.js'), 'utf8');
    assert.ok(!/sendMessage\(chat, batchCountText/.test(src) && !/tgSendText\(chat, batchCountText/.test(src));
    assert.ok(/batchFallbackText\(items\.length, batch\.failed\)/.test(src));
    assert.ok(agent.batchFallbackText(11, 0).includes('11'));
    assert.ok(/meta\.agent = 'windows'/.test(src), 'incoming meta.agent=windows');
    assert.ok(src.includes("'x-agent-id': 'windows'"), 'x-agent-id header');
    for (const q of ['agent/wa/outbox?agent=windows','agent/owner-docs/ack?agent=windows','agent/owner-docs/file?agent=windows','watch=outbox&agent=windows'])
      assert.ok(src.includes(q), q);
    return 'fallback text carries count, success path sends none; meta.agent + ?agent=windows polls';
  });
  const failed = results.filter(r => !r.ok);
  fs.writeFileSync(path.join(proofDir, 'test-results.json'), JSON.stringify(results, null, 2));
  console.log('\n' + (results.length - failed.length) + '/' + results.length + ' passed');
  process.exit(failed.length ? 1 : 0);
})();
