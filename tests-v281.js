'use strict';
/* V2.81: Rajesh 15:53 log shape - Gemini roles photo/back/photo, name
 * EMPTY; Windows OCR "Cannot index into a null array". Synthetic only. */
process.env.OCR_MODE = 'auto';
const assert = require('assert');
const pa = require('./portal-auto');
const results = [];
const test = async (name, fn) => { try { const n = await fn(); results.push(1); console.log('PASS', name, n || ''); }
  catch (e) { results.push(0); console.log('FAIL', name, '-', e.message); } };
const images = [0,1,2].map(i => ({ name:'im'+i+'.jpg', mime:'image/jpeg', buf: Buffer.from('dummy-image-'+i+'-'.repeat(50)) }));
const geminiReply = (obj) => ({ ok:true, status:200, json: async () => ({ candidates:[{ content:{ parts:[{ text: JSON.stringify(obj) }] } }] }) });

(async () => {
  await test('WIN_OCR_PS: no null-array indexing, guarded bridge/engine/result', async () => {
    assert.ok(!pa.WIN_OCR_PS.includes('})[0]'), 'pipeline [0] indexing remains');
    for (const m of ['WINRT_ASYNC_BRIDGE_NOT_FOUND','WINRT_NULL_OPERATION','WIN_OCR_NULL_BITMAP','WIN_OCR_NULL_RESULT','NO_OCR_LANGUAGE_PACK','@($result.Lines)','@($m.GetParameters())'])
      assert.ok(pa.WIN_OCR_PS.includes(m), 'missing '+m);
  });
  await test('resolve photo/back/photo: front recovered, not deduped away', async () => {
    const ocr = { roles:['photo','back','photo'], name:'TEST PERSON' };
    const r = await pa.resolveCertRoles(images, ocr, { mode:'auto', geminiKey:'k', logFn:()=>{},
      fetchImpl: async () => geminiReply({ roles:['front','photo'] }) });
    assert.deepStrictEqual(r.roles, ['front','back','photo']);
    assert.strictEqual(r.gate.ok, true, JSON.stringify(r.gate.missing));
  });
  await test('ocrAadhaar name EMPTY -> focused front retry reads name', async () => {
    let calls = 0;
    const d = await pa.ocrAadhaar('k', 'gemini-3.5-flash-lite', images, ()=>{}, { mode:'gemini',
      fetchImpl: async (url, opts) => { calls++;
        const body = JSON.parse(opts.body);
        const prompt = body.contents[0].parts[0].text;
        if (prompt.includes('One of these images is the FRONT'))
          return geminiReply({ name:'TEST PERSON', dob:'01/02/1990', gender:'Male', aadhaar_last4:'3333' });
        return geminiReply({ roles:['photo','back','photo'], name:'', aadhaar_last4:'3333' });
      } });
    assert.strictEqual(d.name, 'TEST PERSON');
    assert.ok(calls >= 2, 'focused retry not called');
  });
  await test('prompt: PVC front never photo, name above DOB', async () => {
    let prompt = '';
    await pa.ocrAadhaar('k', 'm', images, ()=>{}, { mode:'gemini',
      fetchImpl: async (url, opts) => { prompt = JSON.parse(opts.body).contents[0].parts[0].text;
        return geminiReply({ roles:['front','back','photo'], name:'TEST PERSON' }); } });
    assert.ok(prompt.includes('never photo, even though a face is visible'));
    assert.ok(prompt.includes('above the DOB line'));
    assert.ok(prompt.includes('Government of India'));
  });
  const pass = results.filter(Boolean).length;
  console.log(pass === results.length ? 'ALL ' + pass + ' PASS' : pass + '/' + results.length + ' PASS');
  process.exit(pass === results.length ? 0 : 1);
})();
