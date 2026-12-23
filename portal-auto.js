'use strict';
/* Rajesh Shop Portal Auto (V2.49) — TRUE automatic form fill on the shop PC.
 * On WhatsApp option 5 'done': the Agent downloads the Aadhaar/photo files,
 * OCRs them (Gemini vision, if a key is set), opens wbpms.in/citizen in the
 * PC's own Chrome/Edge (dedicated profile folder inside the Agent folder),
 * and keeps filling the form fields as the owner moves through the portal
 * (login -> service -> form). It NEVER clicks Submit/Login, never touches
 * captcha/OTP/password fields. After the owner submits, it watches the page
 * for an application/tracking number, saves it, and the website then
 * WhatsApps the customer "হয়ে গেছে" + tracking number automatically.
 * Full Aadhaar number is never stored or logged (last 4 only). */
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const PORTAL_URL = 'https://wbpms.in/citizen/';
const CDP_PORT = 9333;

// ---------- pure helpers (unit-tested with dummy data) ----------
function sanitizeCustomer(c) {
  const out = {};
  const keep = ['name','father','mother','dob','gender','mobile','address','village',
    'post_office','pin','district','block','gram_panchayat','sansad','certificate',
    'annual_income','income_source','aadhaar_last4'];
  for (const k of keep) out[k] = String((c && c[k]) || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  // never keep a full Aadhaar number anywhere
  const m = /(\d{4})\s*$/.exec(String((c && (c.aadhaar_last4 || c.aadhaar)) || '').replace(/\D/g, ''));
  out.aadhaar_last4 = m ? m[1] : '';
  for (const k of Object.keys(out)) out[k] = out[k].replace(/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/g, 'XXXX-XXXX-' + (out.aadhaar_last4 || 'XXXX'));
  if (!out.district) out.district = 'Uttar Dinajpur';
  if (!out.block) out.block = 'Karandighi';
  return out;
}
function parseNotes(text) {
  const t = String(text || '');
  const out = {};
  if (/income|আয়/i.test(t) && /resident|বাসিন্দা|permanent/i.test(t)) out.certificate = 'Income';
  else if (/income|আয়/i.test(t)) out.certificate = 'Income';
  else if (/resident|বাসিন্দা|permanent/i.test(t)) out.certificate = 'Permanent Resident';
  const inc = /(?:income|আয়)[^\d]{0,25}([\d,]{4,})/i.exec(t) || /([\d,]{5,})\s*(?:টাকা|rs|rupee)/i.exec(t);
  if (inc) out.annual_income = inc[1].replace(/,/g, '');
  if (/চাষ|agriculture|farming/i.test(t)) out.income_source = 'Agriculture';
  else if (/ব্যবসা|business/i.test(t)) out.income_source = 'Business';
  else if (/চাকরি|service|job/i.test(t)) out.income_source = 'Service';
  return out;
}
function parseOcrJson(text) {
  const m = /\{[\s\S]*\}/.exec(String(text || ''));
  if (!m) return {};
  try { return JSON.parse(m[0]); } catch { return {}; }
}
// Tracking/application number on the portal success page (owner has submitted).
function findTracking(pageText) {
  const t = String(pageText || '');
  if (!/(success|submitted|সফল|জমা)/i.test(t)) return '';
  const m = /(?:application|tracking|reference|acknowledgement|receipt)\s*(?:no\.?|number|id)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\/-]{5,30})/i.exec(t);
  return m ? m[1].replace(/[\/-]+$/, '') : '';
}
// The script injected into the portal page. Fills EMPTY fields only, highlights
// them green, shows a banner, stops at captcha/OTP/password/submit.
function fillScript(customer) {
  return `(function(){try{
var C=${JSON.stringify(customer)};
var F=[[/applicant.*name|full name|^name|নাম/i,"name"],[/father|guardian|পিতা|অভিভাবক/i,"father"],
[/mother|মাতা/i,"mother"],[/date of birth|dob|জন্ম/i,"dob"],[/gender|sex|লিঙ্গ/i,"gender"],
[/mobile|phone|মোবাইল/i,"mobile"],[/address|ঠিকানা/i,"address"],[/village|গ্রাম/i,"village"],
[/post office|ডাকঘর/i,"post_office"],[/pin|postal/i,"pin"],[/district|জেলা/i,"district"],
[/block|municipality|ব্লক/i,"block"],[/gram panchayat|panchayat|পঞ্চায়েত/i,"gram_panchayat"],
[/sansad|সংসদ/i,"sansad"],[/certificate|সার্টিফিকেট/i,"certificate"],
[/annual income|income|আয়/i,"annual_income"],[/source.*income|occupation|পেশা/i,"income_source"]];
var filled=0;
function lab(el){var t=[el.name,el.id,el.placeholder,el.getAttribute&&el.getAttribute('aria-label')].filter(Boolean).join(' ');
 if(el.id){var l=document.querySelector('label[for="'+el.id+'"]');if(l)t+=' '+l.textContent;}
 var w=el.closest&&el.closest('div,td,tr,li');if(w)t+=' '+w.textContent.slice(0,140);return t;}
document.querySelectorAll('input,select,textarea').forEach(function(el){
 var type=(el.type||'').toLowerCase();
 if(['submit','button','file','password','hidden','checkbox','radio'].indexOf(type)>=0)return;
 if(el.value&&String(el.value).trim())return;               // never overwrite owner/customer typing
 var L=lab(el);
 if(/captcha|otp|password|security code/i.test(L))return;  // manual only
 for(var i=0;i<F.length;i++){if(F[i][0].test(L)&&C[F[i][1]]){
  if(el.tagName==='SELECT'){var v=String(C[F[i][1]]).toLowerCase(),done=false;
   for(var j=0;j<el.options.length;j++){if(el.options[j].textContent.trim().toLowerCase().indexOf(v)>=0){el.value=el.options[j].value;done=true;break;}}
   if(!done)break;}
  else el.value=C[F[i][1]];
  el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
  el.style.outline='3px solid #16a34a';el.style.background='#f0fdf4';filled++;break;}}});
if(filled&&!document.getElementById('rajesh-autofill-banner')){
 var b=document.createElement('div');b.id='rajesh-autofill-banner';
 b.textContent='Rajesh Shop AutoFill: '+filled+' field ভরা হয়েছে (সবুজ দাগ)। মিলিয়ে দেখুন — captcha/OTP আর Submit নিজে করুন।';
 b.style.cssText='position:fixed;top:0;left:0;right:0;z-index:999999;background:#14532d;color:#fff;padding:10px 14px;font:600 15px sans-serif;text-align:center';
 document.body.appendChild(b);}
return filled;}catch(e){return 0;}})()`;
}

// ---------- Aadhaar front+back -> ONE upload PDF (front top, back bottom, A4) ----------
async function shrinkImage(buf, mime) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    const k = Math.min(1, 1600 / Math.max(img.width, img.height));
    const c = createCanvas(Math.max(1, Math.round(img.width * k)), Math.max(1, Math.round(img.height * k)));
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return { buf: c.toBuffer('image/jpeg', 82), mime: 'image/jpeg' };
  } catch { return { buf, mime }; }
}
async function combineAadhaarPdf(images) {
  const imgs = (images || []).filter((i) => i && i.buf && i.buf.length).slice(0, 2);   // front, back
  if (!imgs.length) return null;
  const { PDFDocument } = require('pdf-lib');
  const pdf = await PDFDocument.create();
  const [pw, ph] = [595.28, 841.89];                       // A4
  const page = pdf.addPage([pw, ph]);
  const slots = imgs.length === 1 ? [[36, 36, pw - 72, ph - 72]]
    : [[36, ph / 2 + 12, pw - 72, ph / 2 - 48], [36, 36, pw - 72, ph / 2 - 48]];   // front top, back bottom
  for (let i = 0; i < imgs.length; i++) {
    const s = await shrinkImage(imgs[i].buf, imgs[i].mime);
    const img = /png/i.test(s.mime) ? await pdf.embedPng(s.buf) : await pdf.embedJpg(s.buf);
    const [x, y, w, h] = slots[i];
    const k = Math.min(w / img.width, h / img.height);
    page.drawImage(img, { x: x + (w - img.width * k) / 2, y: y + (h - img.height * k) / 2, width: img.width * k, height: img.height * k });
  }
  return Buffer.from(await pdf.save());
}

// ---------- OCR via Gemini vision (optional; no key -> notes/mobile only) ----------
async function ocrAadhaar(geminiKey, model, images, log) {
  if (!geminiKey || !images.length) return {};
  const parts = [{ text: 'These are Aadhaar card photos (front/back) and maybe a passport photo sent by a customer for a West Bengal Gram Panchayat certificate. Read ONLY the Aadhaar card. Reply with ONLY a JSON object, no other text: {"name":"","father":"","mother":"","dob":"DD/MM/YYYY","gender":"Male/Female","address":"","village":"","post_office":"","pin":"","district":"","block":"","gram_panchayat":"","aadhaar_last4":""}. aadhaar_last4 = ONLY the last 4 digits, never the full number. Use English spellings as printed. Empty string when not readable. Never guess.' }];
  for (const im of images.slice(0, 4)) parts.push({ inlineData: { mimeType: im.mime, data: im.buf.toString('base64') } });
  const models = [...new Set([model, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest'].filter(Boolean))];
  for (const mdl of models) {
    try {
      const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(mdl)}:generateContent`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
        body: JSON.stringify({ contents: [{ role: 'user', parts }], generationConfig: { maxOutputTokens: 600 } }),
        signal: AbortSignal.timeout(60000),
      });
      if (!r.ok) throw new Error('Gemini HTTP ' + r.status);
      const j = await r.json();
      const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
      const data = parseOcrJson(ans);
      if (data.name) { log('📜 Aadhaar OCR done: ' + data.name + ' (****' + (data.aadhaar_last4 || '????') + ')'); return data; }
    } catch (e) { log('⚠️ Aadhaar OCR failed [' + mdl + ']: ' + e.message); }
  }
  return {};
}

// ---------- CDP: drive the PC's own Chrome/Edge, fill as pages change ----------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function cdpTargets() {
  const r = await fetch(`http://127.0.0.1:${CDP_PORT}/json`, { signal: AbortSignal.timeout(3000) });
  return r.json();
}
function cdpEval(wsUrl, expression) {
  return new Promise((resolve) => {
    let done = false; const finish = (v) => { if (!done) { done = true; resolve(v); } };
    let ws;
    try { ws = new WebSocket(wsUrl); } catch { return finish(null); }
    const timer = setTimeout(() => { try { ws.close(); } catch {} finish(null); }, 8000);
    ws.onopen = () => ws.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression, returnByValue: true } }));
    ws.onmessage = (ev) => {
      try {
        const j = JSON.parse(ev.data);
        if (j.id === 1) { clearTimeout(timer); try { ws.close(); } catch {} finish(j.result && j.result.result ? j.result.result.value : null); }
      } catch {}
    };
    ws.onerror = () => { clearTimeout(timer); finish(null); };
  });
}
// Opens the portal and keeps autofilling for up to 30 minutes (login/service/form
// pages included). Calls onTracking(tracking) once if a success number appears.
async function openPortalAndFill({ browser, profileDir, customer, log, onTracking }) {
  if (!browser) { log('⚠️ Portal auto-fill: Chrome/Edge not found on this PC'); return false; }
  fs.mkdirSync(profileDir, { recursive: true });
  const args = [`--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${profileDir}`,
    '--no-first-run', '--no-default-browser-check', PORTAL_URL];
  try { spawn(browser, args, { detached: true, stdio: 'ignore' }).unref(); }
  catch (e) { log('⚠️ Portal auto-fill: browser did not start: ' + e.message); return false; }
  log('📜 Portal opened on this PC (wbpms.in/citizen) — form will fill itself; captcha/OTP/Submit are yours');
  const script = fillScript(customer);
  const deadline = Date.now() + 30 * 60000;
  let announced = false, trackingSent = false;
  while (Date.now() < deadline) {
    await sleep(2500);
    let targets = [];
    try { targets = await cdpTargets(); } catch { continue; }
    for (const t of targets) {
      if (t.type !== 'page' || !/wbpms\.in/i.test(t.url || '') || !t.webSocketDebuggerUrl) continue;
      const filled = await cdpEval(t.webSocketDebuggerUrl, script);
      if (filled && !announced) { announced = true; log('📜 Portal form auto-filled: ' + filled + ' field(s), green marks — please check, then captcha/OTP/Submit yourself'); }
      if (!trackingSent && onTracking) {
        const txt = await cdpEval(t.webSocketDebuggerUrl, 'document.body?document.body.innerText.slice(0,6000):""');
        const track = findTracking(txt);
        if (track) { trackingSent = true; log('📜 Portal success — tracking number noted: ' + track); try { await onTracking(track); } catch (e) { log('⚠️ tracking save failed: ' + e.message); } }
      }
    }
    if (trackingSent) break;
  }
  return true;
}

module.exports = { PORTAL_URL, sanitizeCustomer, parseNotes, parseOcrJson, findTracking, fillScript, combineAadhaarPdf, ocrAadhaar, openPortalAndFill };
