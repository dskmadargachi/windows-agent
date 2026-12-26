'use strict';
/* V2.80 dummy tests: Local-only zero network, multi-layout Aadhaar parser,
 * local role completion, PVC-size PDF placement. Synthetic data only. */
process.env.GEMINI_API_KEY = 'dummy-env-key';   // env key present on purpose
process.env.OCR_MODE = 'local';
const assert = require('assert');
const pa = require('./portal-auto');
const results = [];
const test = async (name, fn) => { try { const n = await fn(); results.push(1); console.log('PASS', name, n || ''); }
  catch (e) { results.push(0); console.log('FAIL', name, '-', e.message); } };

// ---- layout variants (Rajesh: 2-4 Aadhaar types, name anywhere) ----
const PVC_FRONT = 'Government of India\nTEST PERSON\nDate of Birth: 01/02/1990\nMale\n1111 2222 3333';
const PVC_BACK = 'Address:\nS/O TEST FATHER, Village Madargachi,\nP.O. Madargachi, Dist Uttar Dinajpur - 733215\nUIDAI www.uidai.gov.in';
const LETTER_FRONT = 'Unique Identification Authority of India\nTo\nTest Person\nVillage Madargachi\nYour Aadhaar No. : 1111 2222 3333\nDate of Birth: 01/02/1990\nFemale';
const LETTER_BACK = 'Address: W/O Test Husband, Village Madargachi, Post Office Madargachi,\nDist Uttar Dinajpur, West Bengal - 733215\nDownload Date: 01/01/2026';
const MASKED_FRONT = 'Government of India\nName: TEST PERSON\nYear of Birth: 1990\nMale\nXXXX XXXX 3333';
const OLD_FRONT = 'भारत सरकार\nGovernment of India\n1111 2222 3333\nTEST PERSON\nDOB: 01-02-1990\nMale';
const PHOTO = '';

(async () => {
  await test('PVC layout roles+name+dob', async () => {
    const d = pa.parseLocalOcrTexts([PVC_FRONT, PVC_BACK, PHOTO]);
    assert.deepStrictEqual(d.roles, ['front', 'back', 'photo']);
    assert.strictEqual(d.name, 'TEST PERSON'); assert.strictEqual(d.dob, '01/02/1990');
    assert.strictEqual(d.father, 'TEST FATHER'); assert.strictEqual(d.pin, '733215');
  });
  await test('paper letter / e-Aadhaar layout', async () => {
    const d = pa.parseLocalOcrTexts([LETTER_BACK, PHOTO, LETTER_FRONT]);
    assert.deepStrictEqual(d.roles, ['back', 'photo', 'front']);
    assert.strictEqual(d.name, 'Test Person'); assert.strictEqual(d.gender, 'Female');
    assert.strictEqual(d.aadhaar_last4, '3333');
  });
  await test('masked Aadhaar, Name: label, year-only DOB', async () => {
    const d = pa.parseLocalOcrTexts([MASKED_FRONT, PVC_BACK, PHOTO]);
    assert.strictEqual(d.roles[0], 'front'); assert.strictEqual(d.name, 'TEST PERSON');
    assert.strictEqual(d.dob, '01/01/1990'); assert.strictEqual(d.aadhaar_last4, '');
  });
  await test('old card, name below number', async () => {
    const d = pa.parseLocalOcrTexts([OLD_FRONT, PVC_BACK, PHOTO]);
    assert.strictEqual(d.roles[0], 'front'); assert.strictEqual(d.name, 'TEST PERSON');
    assert.strictEqual(d.dob, '01/02/1990');
  });

  // ---- SECURITY: Local only = zero network, even with env key set ----
  const images = [PVC_FRONT, PVC_BACK, PHOTO].map((t, i) =>
    ({ name: 'im' + i + '.jpg', mime: 'image/jpeg', buf: Buffer.from('dummy' + i) }));
  await test('Local only ocrAadhaar: fetch never called', async () => {
    let calls = 0;
    const d = await pa.ocrAadhaar('key', 'm', images, () => {},
      { mode: 'local', runner: async (im, i) => [PVC_FRONT, PVC_BACK, PHOTO][i],
        fetchImpl: async () => { calls++; throw new Error('network!'); } });
    assert.strictEqual(calls, 0); assert.strictEqual(d.name, 'TEST PERSON');
  });
  await test('Local only resolveCertRoles: re-classify never calls Gemini (v2.79 bug)', async () => {
    let calls = 0;
    // exact v2.79 failure shape: roles back/other/other, caller passes key:''
    const ocr = { roles: ['back', 'other', 'other'], name: '', _texts: [PVC_BACK, '', ''] };
    const r = await pa.resolveCertRoles(images, ocr,
      { mode: 'local', geminiKey: '', fetchImpl: async () => { calls++; throw new Error('network!'); }, logFn: () => {} });
    assert.strictEqual(calls, 0);
    return 'roles=' + r.roles.join(',');
  });
  await test('explicit empty key respected even in auto (no env fallback)', async () => {
    assert.strictEqual(pa.geminiKeyFor({ mode: 'auto', geminiKey: '' }), '');
    assert.strictEqual(pa.geminiKeyFor({ mode: 'local', geminiKey: 'x' }), '');
    assert.strictEqual(pa.geminiKeyFor({ mode: 'auto' }), 'dummy-env-key');
  });
  await test('Local only cropCard: Gemini bbox never called', async () => {
    let calls = 0;
    // tiny valid jpeg via canvas if present, else skip gracefully
    let buf = null;
    try {
      const { createCanvas } = require('@napi-rs/canvas');
      const c = createCanvas(856, 540), x = c.getContext('2d');
      x.fillStyle = '#fdf6ec'; x.fillRect(0, 0, 856, 540);
      x.fillStyle = '#e8762c'; x.fillRect(0, 0, 856, 90);
      x.fillStyle = '#7a9cc4'; x.fillRect(60, 140, 180, 230);
      x.fillStyle = '#222'; x.font = '40px sans-serif';
      x.fillText('TEST PERSON', 300, 200); x.fillText('01/02/1990 Male', 300, 260);
      x.fillText('1111 2222 3333', 300, 340);
      buf = c.toBuffer('image/jpeg', 90);
    } catch { return 'canvas absent - skipped'; }
    const r = await pa.cropCard(buf, 'image/jpeg',
      { mode: 'local', fetchImpl: async () => { calls++; throw new Error('network!'); }, label: 'test' });
    assert.strictEqual(calls, 0); assert.ok(r && r.buf, 'crop/original returned');
    return 'source=' + r.source;
  });

  // ---- PDF: A4 page, each side at actual PVC 85.6x54mm ----
  await test('Aadhaar PDF A4 + PVC card size placement', async () => {
    let mk;
    try {
      const { createCanvas } = require('@napi-rs/canvas');
      require('pdf-lib');
      mk = (label) => { const c = createCanvas(856, 540), x = c.getContext('2d');
        x.fillStyle = '#fdf6ec'; x.fillRect(0, 0, 856, 540);
        x.fillStyle = '#e8762c'; x.fillRect(0, 0, 856, 90);
        x.fillStyle = '#7a9cc4'; x.fillRect(60, 140, 180, 230);
        x.strokeStyle = '#333'; x.strokeRect(8, 8, 840, 524);
        x.fillStyle = '#222'; x.font = '44px sans-serif'; x.fillText(label, 300, 220);
        x.font = '36px sans-serif'; x.fillText('TEST PERSON', 300, 300);
        x.fillText('1111 2222 3333', 300, 370);
        return { name: label + '.jpg', mime: 'image/jpeg', buf: c.toBuffer('image/jpeg', 90) }; };
    } catch { return 'canvas/pdf-lib absent - skipped'; }
    const out = await pa.combineAadhaarPdf([mk('FRONT'), mk('BACK')], { mode: 'local' });
    assert.ok(out && out.buf && out.buf.slice(0, 4).toString() === '%PDF', 'pdf made');
    assert.deepStrictEqual(out.pageSizePt, [595.28, 841.89]);
    assert.strictEqual(out.placements.length, 2);
    for (const pl of out.placements) {
      assert.ok(Math.abs(pl.widthMm - 85.6) <= 0.6, pl.label + ' widthMm=' + pl.widthMm);
      assert.ok(pl.heightMm <= 54.1 && pl.slotWidthMm === 85.6 && pl.slotHeightMm === 54, pl.label + ' heightMm=' + pl.heightMm);
    }
    // verify from the PDF itself: MediaBox A4
    const { PDFDocument } = require('pdf-lib');
    const doc = await PDFDocument.load(out.buf);
    const size = doc.getPage(0).getSize();
    assert.ok(Math.abs(size.width - 595.28) < 1 && Math.abs(size.height - 841.89) < 1,
      'page size ' + size.width + 'x' + size.height);
    return JSON.stringify(out.placements.map((p) => [p.widthMm, p.heightMm])) + ' pdfKB=' + Math.round(out.buf.length / 1024);
  });

  // ---- Windows OCR script carries the fixes ----
  await test('WIN_OCR_PS tries en-US first, distinct no-pack exit', async () => {
    assert.ok(pa.WIN_OCR_PS.includes('"en-US","en-IN","bn-IN","hi-IN"'));
    assert.ok(pa.WIN_OCR_PS.includes('TryCreateFromLanguage'));
    assert.ok(pa.WIN_OCR_PS.includes('NO_OCR_LANGUAGE_PACK'));
  });

  const failed = results.filter((r) => !r).length;
  console.log(failed ? 'FAILED ' + failed : 'ALL ' + results.length + ' PASS');
  process.exit(failed ? 1 : 0);
})();
