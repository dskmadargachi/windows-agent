'use strict';
/* V2.78 dummy tests: round income, Email ID blank, Supporting Document 3
 * blank (type/number/upload), Docs 1+2 unchanged. Fake DOM, dummy data. */
const assert = require('assert');
const pa = require('./portal-auto');
const results = [];
const test = (name, fn) => { try { const n = fn(); results.push({name, ok:true, note:n||''}); console.log('PASS', name, n||''); }
  catch(e){ results.push({name, ok:false, note:e.message}); console.log('FAIL', name, '-', e.message); } };

test('income random round 60k-120k step 10k (500 samples)', () => {
  const seen = new Set();
  for (let i=0;i<500;i++){ const v = +pa.sanitizeCustomer({name:'TEST'}).annual_income; seen.add(v);
    assert.ok(v>=60000 && v<=120000 && v%10000===0, 'bad income '+v); }
  return 'values=' + [...seen].sort((a,b)=>a-b).join(',');
});
test('stated odd income rounded to nearest 10k, clamped', () => {
  assert.strictEqual(pa.sanitizeCustomer({annual_income:'87342'}).annual_income, '90000');
  assert.strictEqual(pa.sanitizeCustomer({annual_income:'45000'}).annual_income, '60000');
  assert.strictEqual(pa.sanitizeCustomer({annual_income:'999999'}).annual_income, '120000');
  return '87342->90000';
});

// ---- fake DOM ----
function el(tag, props, label) {
  const e = Object.assign({ tagName: tag, type:'text', name:'', id:'', placeholder:'', value:'',
    dataset:{}, style:{}, attrs:{}, textContent:'', previousElementSibling:null, selectedIndex:0,
    options: props && props.options || [] }, props || {});
  e.getAttribute = (k) => e.attrs[k] || null;
  e.setAttribute = (k,v) => { e.attrs[k]=v; };
  e.dispatchEvent = () => {};
  e.click = () => { e.clicked = true; };
  e.closest = (sel) => sel === 'label' ? null :
    { textContent: label || '', querySelectorAll: (s) => s === 'option' ? [] : [e] };
  return e;
}
const docOpts = () => [{textContent:'Select', value:''},{textContent:'Aadhaar Card', value:'aadhaar'},{textContent:'Voter Card', value:'voter'}];
const els = {
  name: el('INPUT',{name:'applicantName'},'Applicant Name'),
  whatsapp: el('INPUT',{name:'whatsapp'},'WhatsApp Number'),
  email: el('INPUT',{name:'email', placeholder:'Email Address'},'Email Address'),
  emailText: el('INPUT',{name:'emailId'},'Email ID'),
  village: el('INPUT',{name:'village'},'Village'),
  address: el('INPUT',{name:'address'},'Address'),
  income: el('INPUT',{name:'annualIncome'},'Annual Family Income'),
  doc1: el('SELECT',{options:docOpts()},'Supporting Document 1'),
  num1: el('INPUT',{},'Document Number 1'),
  file1: el('INPUT',{type:'file', attrs:{accept:'.pdf'}},'Supporting Document 1 Upload'),
  doc2: el('SELECT',{options:docOpts()},'Supporting Document 2'),
  num2: el('INPUT',{},'Document Number 2'),
  file2: el('INPUT',{type:'file', attrs:{accept:'.pdf'}},'Supporting Document 2 Upload'),
  doc3: el('SELECT',{options:docOpts()},'Supporting Document 3'),
  num3: el('INPUT',{},'Document Number 3'),
  file3: el('INPUT',{type:'file', attrs:{accept:'.pdf'}},'Supporting Document 3 Upload'),
  photo: el('INPUT',{type:'file', attrs:{accept:'image/*'}},'Applicant Photo'),
};
const all = Object.values(els);
global.window = {};
global.location = { href: 'https://wbpms.in/citizen/#/add-certificate' };
global.Event = class { constructor(t){ this.type=t; } };
global.HTMLSelectElement = function(){}; global.HTMLTextAreaElement = function(){}; global.HTMLInputElement = function(){};
global.document = {
  body: { innerText: 'Supporting Document Applicant Name Gram Panchayat', appendChild(){} },
  querySelectorAll: (s) => s.includes('data-rajesh-filled') ? all.filter(e=>e.attrs['data-rajesh-filled']) :
    s.includes('role=option') ? [] : all,
  querySelector: () => null,
  getElementById: () => null,
  createElement: () => ({ style:{}, textContent:'' }),
};
const customer = pa.sanitizeCustomer({ name:'TEST PERSON', father:'TEST FATHER', mobile:'9000000000', village:'Madargachi' });
customer._aadhaar = '111122223333'; // dummy only
const out = JSON.parse(eval(pa.fillScript(customer)));
console.log('fill result', out, 'income', customer.annual_income);

test('Email ID blank (no Madargachi leak)', () => {
  assert.strictEqual(els.email.value, ''); assert.strictEqual(els.emailText.value, ''); return 'both blank'; });
test('WhatsApp number filled, address/village correct', () => {
  assert.strictEqual(els.whatsapp.value, '9000000000');
  assert.strictEqual(els.address.value, 'Madargachi'); assert.strictEqual(els.village.value, 'Madargachi');
  assert.strictEqual(els.name.value, 'TEST PERSON'); return 'ok'; });
test('income field round', () => { assert.ok(+els.income.value % 10000 === 0, els.income.value); return els.income.value; });
test('Docs 1+2 Aadhaar + same number + pdf tagged', () => {
  assert.strictEqual(els.doc1.value, 'aadhaar'); assert.strictEqual(els.doc2.value, 'aadhaar');
  assert.strictEqual(els.num1.value, '111122223333'); assert.strictEqual(els.num2.value, '111122223333');
  assert.strictEqual(els.file1.attrs['data-rajesh-kind'], 'pdf');
  assert.strictEqual(els.file2.attrs['data-rajesh-kind'], 'pdf'); return 'ok'; });
test('Document 3 completely blank (type/number/upload)', () => {
  assert.strictEqual(els.doc3.value, ''); assert.strictEqual(els.num3.value, '');
  assert.strictEqual(els.file3.attrs['data-rajesh-kind'], 'skip');
  assert.strictEqual(els.photo.attrs['data-rajesh-kind'], 'photo'); return 'blank+skip'; });

const failed = results.filter(r=>!r.ok);
console.log(failed.length ? 'FAILED '+failed.length : 'ALL '+results.length+' PASS');
process.exit(failed.length ? 1 : 0);
