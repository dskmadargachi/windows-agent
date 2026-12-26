'use strict';
/* V2.79 dummy tests: OCR modes Auto/Gemini/Local, local OCR parser.
 * Synthetic OCR text + stubbed engines, no network, dummy data only. */
const assert = require('assert');
const pa = require('./portal-auto');
const results = [];
const test = async (name, fn) => { try { const n = await fn(); results.push({name,ok:true}); console.log('PASS',name,n||''); }
  catch(e){ results.push({name,ok:false}); console.log('FAIL',name,'-',e.message); } };
const FRONT = 'Government of India\nTEST PERSON\nDate of Birth: 01/02/1990\nMale\n1111 2222 3333';
const BACK = 'Address:\nS/O TEST FATHER, Village Madargachi,\nP.O. Madargachi, Dist Uttar Dinajpur - 733215\nUIDAI';
const PHOTO = '';
const texts = [FRONT, BACK, PHOTO];
const images = texts.map((t,i)=>({ name:'im'+i+'.jpg', mime:'image/jpeg', buf:Buffer.from('dummy'+i) }));
let runnerCalls = 0;
const runner = async (im, i) => { runnerCalls++; return texts[i]; };
const geminiOk = async () => ({ ok:true, json: async () => ({ candidates:[{content:{parts:[{text:JSON.stringify(
  {roles:['front','back','photo'],name:'GEMINI NAME',aadhaar_last4:'3333'})}]}}] }) });
const geminiFail = async () => { throw new Error('offline'); };

(async () => {
  await test('local parser: roles+name+dob+father+pin+last4', async () => {
    const d = pa.parseLocalOcrTexts(texts);
    assert.deepStrictEqual(d.roles, ['front','back','photo']);
    assert.strictEqual(d.name, 'TEST PERSON'); assert.strictEqual(d.dob, '01/02/1990');
    assert.strictEqual(d.father, 'TEST FATHER'); assert.strictEqual(d.pin, '733215');
    assert.strictEqual(d.aadhaar_last4, '3333'); assert.strictEqual(d.gender, 'Male');
    return JSON.stringify(d.roles);
  });
  await test('Local only: Gemini never called', async () => {
    runnerCalls = 0; let fetchCalls = 0;
    const d = await pa.ocrAadhaar('key','m',images,()=>{},{mode:'local',runner,fetchImpl:async()=>{fetchCalls++;return geminiOk();}});
    assert.strictEqual(fetchCalls, 0); assert.strictEqual(d.name, 'TEST PERSON');
    return 'engine=' + d._engine;
  });
  await test('Auto + no key: local takes over', async () => {
    const d = await pa.ocrAadhaar('','m',images,()=>{},{mode:'auto',runner});
    assert.strictEqual(d.name, 'TEST PERSON'); return d._engine;
  });
  await test('Auto + Gemini error/offline: local takes over', async () => {
    const d = await pa.ocrAadhaar('key','m',images,()=>{},{mode:'auto',runner,fetchImpl:geminiFail});
    assert.strictEqual(d.name, 'TEST PERSON'); assert.deepStrictEqual(d.roles,['front','back','photo']);
    return d._engine;
  });
  await test('Auto + Gemini success: local not run', async () => {
    runnerCalls = 0;
    const d = await pa.ocrAadhaar('key','m',images,()=>{},{mode:'auto',runner,fetchImpl:geminiOk});
    assert.strictEqual(d.name, 'GEMINI NAME'); assert.strictEqual(runnerCalls, 0); return 'gemini primary';
  });
  await test('Gemini only + no key: empty, local not run', async () => {
    runnerCalls = 0;
    const d = await pa.ocrAadhaar('','m',images,()=>{},{mode:'gemini',runner});
    assert.deepStrictEqual(d, {}); assert.strictEqual(runnerCalls, 0); return 'ok';
  });
  const failed = results.filter(r=>!r.ok);
  console.log(failed.length ? 'FAILED '+failed.length : 'ALL '+results.length+' PASS');
  process.exit(failed.length ? 1 : 0);
})();
