'use strict';
/* V2.77 dummy tests: cert back-as-photo re-classification, duplicate portrait
 * dedupe, missing-doc Bengali, fast timings. Synthetic images only (reuse
 * v276 dummy inputs), stubbed Gemini, no network, no customer data.
 * Run: node tests-v277.js [proofDir] */
const fs = require('fs'), path = require('path'), assert = require('assert');
const pa = require('./portal-auto');
const agent = require('./local-print-server');
const proofDir = process.argv[2] || path.join(__dirname, '..', 'agent-v277-proof');
const inDir = path.join(__dirname, '..', 'agent-v276-proof', 'inputs');
fs.mkdirSync(proofDir, { recursive: true });
const img = (n) => ({ name: n, mime: 'image/jpeg', buf: fs.readFileSync(path.join(inDir, n)) });
const front = img('dummy-front.jpg'), back = img('wood-back-portrait.jpg'),
  portrait = img('dummy-portrait.jpg'), portraitSmall = img('dummy-portrait-small.jpg');
const results = [];
const test = async (name, fn) => {
  const t0 = Date.now();
  try { const note = await fn(); results.push({ name, ok: true, note: note || '', ms: Date.now() - t0 }); console.log('PASS', name, note || '', (Date.now() - t0) + 'ms'); }
  catch (e) { results.push({ name, ok: false, note: e.message, ms: Date.now() - t0 }); console.log('FAIL', name, '-', e.message); }
};
const geminiReply = (obj) => ({ ok: true, json: async () => ({ candidates: [{ content: { parts: [{ text: JSON.stringify(obj) }] } }] }) });

(async () => {
  await test('Rajesh case: roles front,photo,photo,photo (back+dup portraits) -> gate OK', async () => {
    const images = [front, back, portrait, { ...portrait, name: 'portrait-again.jpg' }];
    const r = await pa.resolveCertRoles(images, { roles: ['front', 'photo', 'photo', 'photo'], name: 'TEST PERSON' }, { logFn: () => {} });
    assert.ok(r.gate.ok, 'gate not ok: ' + JSON.stringify(r.gate.missing) + JSON.stringify(r.gate.extra) + ' roles=' + r.roles);
    assert.strictEqual(r.gate.ordered.back, back);
    assert.ok(r.droppedDuplicates >= 1, 'duplicate portrait not dropped');
    return 'roles=' + r.roles.join(',') + ' dropped=' + r.droppedDuplicates + ' fixed=' + JSON.stringify(r.reclassified);
  });
  await test('duplicate portraits perceptual dedupe keeps largest', async () => {
    const r = await pa.dedupePerceptual([portraitSmall, portrait, { ...portrait, name: 'p2.jpg' }], 8, () => {});
    assert.strictEqual(r.files.length, 1); assert.strictEqual(r.files[0], portrait);
    return '3 -> 1';
  });
  await test('genuinely missing back stays stopped + Bengali missing text', async () => {
    const r = await pa.resolveCertRoles([front, portrait], { roles: ['front', 'photo'], name: 'TEST' }, { logFn: () => {} });
    assert.ok(!r.gate.ok); assert.ok(r.gate.missing.includes('back'));
    assert.ok(pa.missingBn(['back']).includes('পিছনের পিঠ'));
    return pa.missingBn(r.gate.missing);
  });
  await test('Gemini focused re-classify when local score ambiguous', async () => {
    // back image replaced by portrait-like spare: local cannot prove card,
    // stubbed Gemini says candidate 1 is back.
    const images = [front, img('portrait-coloured-bg.jpg'), portrait];
    let calls = 0;
    const fetchImpl = async () => { calls++; return geminiReply({ roles: ['back', 'photo'] }); };
    const r = await pa.resolveCertRoles(images, { roles: ['front', 'photo', 'photo'], name: 'TEST' },
      { logFn: () => {}, geminiKey: 'test-key', fetchImpl });
    assert.ok(r.gate.ok, JSON.stringify(r.roles));
    return 'gemini calls=' + calls + ' roles=' + r.roles.join(',');
  });
  await test('extra distinct photo never blocks (keep largest + warn)', async () => {
    const other = img('portrait-coloured-bg.jpg');
    const r = await pa.resolveCertRoles([front, back, portrait, other],
      { roles: ['front', 'back', 'photo', 'photo'], name: 'TEST' }, { logFn: () => {} });
    assert.ok(r.gate.ok, JSON.stringify(r.roles));
    return 'roles=' + r.roles.join(',');
  });
  await test('quiet window cut 8s -> 3s', () => {
    assert.strictEqual(agent.INTAKE_QUIET_MS, 3000);
    return 'INTAKE_QUIET_MS=3000';
  });
  await test('batch flush timing: count path after quiet <2s (stub forward)', async () => {
    const t0 = Date.now(); let flushedAt = 0;
    const bc = new agent.BatchCollector({ quietMs: 3000, quietFor: () => 3000,
      onFlush: async () => { flushedAt = Date.now(); return true; } });
    bc.arrive('chat', 1); bc.add('chat', 1, { parts: [{ buf: Buffer.from('x') }] });
    await new Promise((r) => setTimeout(r, 3400));
    assert.ok(flushedAt, 'not flushed');
    const afterQuiet = flushedAt - t0 - 3000;
    assert.ok(afterQuiet < 2000, 'flush ' + afterQuiet + 'ms after quiet');
    return 'flush ' + afterQuiet + 'ms after 3s quiet (was 8s quiet)';
  });
  await test('OCR shrink parallel + 768px (stub Gemini timing)', async () => {
    let partsSeen = 0;
    const fetchImpl = async (url, opt) => { partsSeen = JSON.parse(opt.body).contents[0].parts.length;
      return geminiReply({ roles: ['front', 'back', 'photo'], name: 'TEST PERSON', aadhaar_last4: '0000' }); };
    const t0 = Date.now();
    const ocr = await pa.ocrAadhaar('test-key', 'gemini-3.5-flash-lite', [front, back, portrait], () => {}, { fetchImpl });
    assert.strictEqual(ocr.name, 'TEST PERSON'); assert.strictEqual(partsSeen, 4);
    return 'ocr stub round-trip ' + (Date.now() - t0) + 'ms';
  });
  const failed = results.filter((r) => !r.ok);
  fs.writeFileSync(path.join(proofDir, 'test-results.json'), JSON.stringify(results, null, 2));
  console.log(results.length - failed.length + '/' + results.length + ' passed');
  process.exit(failed.length ? 1 : 0);
})();
