'use strict';
/* GENERATED SYNC (V2.81): same body as makePortalAuto() inlined in
 * local-print-server.js (the runtime copy), plus CFG/log shims so this file
 * also works standalone / in dummy tests. Edit the inline body, re-sync. */
const CFG = { geminiKey: (process.env.GEMINI_API_KEY || '').trim(), geminiModel: (process.env.GEMINI_MODEL || 'gemini-3.5-flash-lite').trim(), removebgKey: (process.env.REMOVEBG_API_KEY || '').trim(), ocrMode: (process.env.OCR_MODE || 'auto').trim().toLowerCase() };
const log = (...a) => console.log(new Date().toLocaleTimeString('en-IN', { hour12: false }), ...a);
/* Rajesh Shop Portal Auto (V2.81 local OCR actually reads (Windows OCR en-US + card-crop upscale + diagnostics), Local-only zero network (re-classify/crop/removebg guards), multi-layout Aadhaar parser (PVC/paper/e-Aadhaar); V2.79 OCR mode Auto/Gemini/Local with local OCR fallback; V2.78 cert field fixes (round income, email blank, Document 3 blank); V2.77 cert role resolution (back-on-table re-classify, duplicate portrait dedupe, fast parallel flow); V2.76 tight card crop on table backgrounds + verified white-bg photo (passport_sheet.py shipped in zip, flood-fill fallback); V2.75 cert image sanity: black/blank rejected at every stage; V2.74 cert gate/crop/photo/portal truthfulness; V2.60 form-detect; V2.49) — TRUE automatic form fill on the shop PC.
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
    'annual_income','income_source','aadhaar_last4','salutation','relation','guardian','police_station'];
  for (const k of keep) out[k] = String((c && c[k]) || '').replace(/\s+/g, ' ').trim().slice(0, 160);
  // never keep a full Aadhaar number anywhere
  const m = /(\d{4})\s*$/.exec(String((c && (c.aadhaar_last4 || c.aadhaar)) || '').replace(/\D/g, ''));
  out.aadhaar_last4 = m ? m[1] : '';
  for (const k of Object.keys(out)) out[k] = out[k].replace(/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/g, 'XXXX-XXXX-' + (out.aadhaar_last4 || 'XXXX'));
  out.district='Uttar Dinajpur'; out.block='Karandighi';
  if(!out.gram_panchayat) out.gram_panchayat='Domohana';
  if(!out.village) out.village='Madargachi';
  out.address=out.village; // owner: address = only village/town
  if(!out.post_office) out.post_office='Madargachi';
  out.police_station='Karandighi'; if(!out.pin) out.pin='733215';
  out.sansad=out.sansad||'1';
  // salutation + relation
  let age=null; const dm=/(\d{1,2})[\/\-](\d{1,2})[\/\-](\d{4})/.exec(out.dob||''); if(dm) age=(Date.now()-new Date(+dm[3],+dm[2]-1,+dm[1]))/31557600000;
  out.salutation = age!==null&&age<18 ? 'Miss' : (/female/i.test(out.gender)?'Mrs':'Mr');
  out.relation = out.father ? 'Father' : (out.mother ? 'Mother' : 'Father');
  // Rajesh 2026-12-26: income random ROUND number only (60k/70k/.../120k),
  // never an odd amount like 87342 - also round a stated income to nearest 10k.
  const _inc=parseInt(String(out.annual_income||'').replace(/\D/g,''),10);
  out.annual_income=String(_inc>0?Math.min(120000,Math.max(60000,Math.round(_inc/10000)*10000)):60000+Math.floor(Math.random()*7)*10000);
  if(!out.income_source) out.income_source='Agriculture';
  out.guardian = out.father || out.mother || '';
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
  const mob=/(?:\+?91[\s-]?)?([6-9]\d{9})\b/.exec(t.replace(/[\u09E6-\u09EF]/g,d=>String(d.charCodeAt(0)-0x09E6))); if(mob) out.mobile=mob[1];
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
var C=${JSON.stringify(customer)}; C._doc='Aadhaar Card';
var F=[[/relation.*guardian|guardian.*relation|^relation|সম্পর্ক/i,"relation"],
[/source.*income|occupation|পেশা/i,"income_source"],[/annual.*income|family income|আয়/i,"annual_income"],
[/whatsapp/i,"mobile"],[/registered mobile|mobile|phone|মোবাইল/i,"mobile"],
[/applicant.*name|full name|^name|নাম/i,"name"],[/guardian.*name|father|পিতা/i,"guardian"],
[/mother|মাতা/i,"mother"],[/date of birth|dob|জন্ম/i,"dob"],[/gender|sex|লিঙ্গ/i,"gender"],
[/gram panchayat|panchayat|পঞ্চায়েত/i,"gram_panchayat"],[/sansad|সংসদ/i,"sansad"],
[/village|গ্রাম/i,"village"],[/address|ঠিকানা/i,"address"],
[/post office|ডাকঘর/i,"post_office"],[/police station|p\.s\.|thana/i,"police_station"],[/pin|postal/i,"pin"],[/district|জেলা/i,"district"],
[/block|municipality|ব্লক/i,"block"],[/certificate|সার্টিফিকেট/i,"certificate"],
[/salutation|title/i,"salutation"]];
var filled=0;
var __form=/add-certificate/i.test(location.href)||!!document.querySelector('select,input')&&/supporting document|applicant name|gram panchayat/i.test(document.body?document.body.innerText:'');
var __otp=!!document.querySelector('input[placeholder*="OTP" i],input[name*="otp" i]');
function lab(el){var t=[el.name,el.id,el.placeholder,el.getAttribute&&el.getAttribute('aria-label')].filter(Boolean).join(' ');
 if(el.id){var l=document.querySelector('label[for="'+el.id+'"]');if(l)t+=' '+l.textContent;}
 var w=el.closest&&el.closest('div,td,tr,li');
 if(w&&w.querySelectorAll('input,select,textarea').length<=3){var wt=w.textContent||'';
  // V2.57 root-cause fix: option texts (e.g. "Aadhaar Card") inside the wrapper
  // made the old /aadhaar/ pattern match the Supporting Document SELECT first,
  // it then searched options for the 12-digit number, found none and broke -
  // so neither supporting doc nor document number was ever set. Strip options.
  w.querySelectorAll('option').forEach(function(o){wt=wt.split(o.textContent).join(' ');});
  t+=' '+wt.slice(0,200);}
 var pv=el.previousElementSibling; if(pv&&/INPUT|SELECT|TEXTAREA/.test(pv.tagName))pv=pv.previousElementSibling; if(pv)t+=' '+pv.textContent.slice(0,80); var lb=el.closest&&el.closest('label'); if(lb)t+=' '+lb.textContent.slice(0,120); return t;}
function setVal(el,val){try{var proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:(el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype);
 var setter=Object.getOwnPropertyDescriptor(proto,'value').set; setter.call(el,val);}catch(e){el.value=val;}
 el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
 el.style.outline='3px solid #16a34a';el.style.background='#f0fdf4';try{el.setAttribute('data-rajesh-filled','1');}catch(e){}}
function isPlaceholder(el){var v=String(el.value||'').trim().toLowerCase();
 if(['','0','-1','null','select','choose','--'].indexOf(v)>=0)return true;
 if(el.tagName==='SELECT'&&el.selectedIndex>=0){var tx=el.options[el.selectedIndex].textContent.trim().toLowerCase();
  if(/^(select|choose|--|please)/.test(tx))return true;} return false;}
// custom (non-native) dropdown already opened by us: pick Aadhaar Card option
if(window.__rajeshDocPending){var opts=document.querySelectorAll('[role=option],li[role=option]');
 for(var oi=0;oi<opts.length;oi++){if(/aadhaar/i.test(opts[oi].textContent)){opts[oi].click();window.__rajeshDocPending=false;filled++;break;}}}
var __docSelN=0,__docNumN=0,__pdfFileN=0; // V2.78: Supporting Document 1+2 only, 3rd stays blank
document.querySelectorAll('input,select,textarea,[role=combobox]').forEach(function(el){
 var type=(el.type||'').toLowerCase(); var L=lab(el);
 var own=[el.name,el.id,el.placeholder,el.getAttribute&&el.getAttribute('aria-label')].filter(Boolean).join(' '); if(/captcha|otp|password|security code/i.test(own))return;
 // V2.78: Email ID stays BLANK (Rajesh). Root cause: label "Email Address"
 // matched the /address/ pattern and got the village (Madargachi).
 if(type==='email'||/e-?mail/i.test(own))return;
 // tag file inputs for CDP upload: photo (<100KB) vs supporting PDF (<2MB).
 // Only the FIRST TWO supporting-PDF inputs are tagged; a 3rd supporting
 // document upload stays blank (Rajesh 2026-12-26).
 if(type==='file'){if(!__form)return;var acc=(el.getAttribute('accept')||'').toLowerCase();
  var __isPdf=(/pdf/.test(acc)||/supporting|document|aadhaar|doc/i.test(L));
  if(__isPdf){__pdfFileN++;el.setAttribute('data-rajesh-kind',__pdfFileN<=2?'pdf':'skip');}
  else el.setAttribute('data-rajesh-kind','photo');return;}
 if(['submit','button','password','hidden'].indexOf(type)>=0)return;
 // (1) Supporting Document 1 AND 2 -> Aadhaar Card (owner rule 2026-12-23)
 var isDocSelect=(el.tagName==='SELECT'&&(/supporting|document type|id proof|document/i.test(L)));
 if(isDocSelect){__docSelN++;if(__docSelN>2)return; // Document 3: blank, no type
  if(el.dataset.rajeshDoc)return;
  for(var j=0;j<el.options.length;j++){if(/aadhaar/i.test(el.options[j].textContent)){
   if(el.value!==el.options[j].value){setVal(el,el.options[j].value);filled++;}
   el.dataset.rajeshDoc='1';break;}} return;}
 if(el.getAttribute&&el.getAttribute('role')==='combobox'&&/supporting|document/i.test(L)){
  __docSelN++;if(__docSelN>2)return; // Document 3: blank, no type
  if(!el.dataset.rajeshDoc&&!/aadhaar/i.test(el.textContent)){el.dataset.rajeshDoc='1';window.__rajeshDocPending=true;el.click();} return;}
 // (2) Document Number 1 AND 2 -> same Aadhaar number (portal field only)
 if(el.tagName==='INPUT'&&/document.*(no|number)|doc.*(no|number)|aadhaar.*(no|number)|id.*(no|number)/i.test(L)){
  __docNumN++;if(__docNumN>2)return; // Document 3: blank, no number
  if(C._aadhaar&&C._aadhaar.length===12&&isPlaceholder(el)){setVal(el,C._aadhaar);filled++;} return;}
 if(type==='radio'||type==='checkbox'){var rv=(el.value||'')+' '+L;
  if(type==='checkbox'&&/income certificate/i.test(rv)&&!el.checked&&!el.disabled){el.click();filled++;return;}
  if(type==='checkbox'&&/documents? (are )?ready|i confirm|ready to apply|সব কাগজ/i.test(rv)&&!el.checked){el.click();return;}
  if(C.gender&&new RegExp(C.gender,'i').test(rv)&&!el.checked){el.click();filled++;} return;}
 if(!isPlaceholder(el))return;               // never overwrite owner/customer typing
 var Lm=L.replace(/e-?mail(\s*address)?/gi,' '); // never match via an Email label
 for(var i=0;i<F.length;i++){if(F[i][0].test(Lm)&&C[F[i][1]]){
  if(el.tagName==='SELECT'){var v=String(C[F[i][1]]).toLowerCase().replace(/[^a-z0-9]/g,''),done=false,best=-1,bestScore=0;
   for(var j2=0;j2<el.options.length;j2++){var ot=el.options[j2].textContent.trim().toLowerCase().replace(/[^a-z0-9]/g,'');if(!ot||/^(select|choose)/.test(ot))continue;
    var score=ot===v?100:(ot.indexOf(v)>=0||v.indexOf(ot)>=0?80:0);
    if(!score){var cp=0;while(cp<Math.min(ot.length,v.length)&&ot[cp]===v[cp])cp++;if(cp>=5)score=cp;}
    if(score>bestScore){bestScore=score;best=j2;}}
   if(best>=0&&bestScore>=5){setVal(el,el.options[best].value);done=true;}
   if(!done&&F[i][1]==='village'){for(var j3=0;j3<el.options.length;j3++){if(/madargach/i.test(el.options[j3].textContent)){setVal(el,el.options[j3].value);done=true;break;}}} // village not in list -> Post Office village
   if(!done&&F[i][1]==='sansad'){for(var j4=0;j4<el.options.length;j4++){var st=el.options[j4].textContent.trim();if(st&&!/^(select|choose)/i.test(st)){setVal(el,el.options[j4].value);done=true;break;}}}
   if(!done)break;}
  else {var val=C[F[i][1]]; if(type==='date'){var m=/(\\d{1,2})[\\/-](\\d{1,2})[\\/-](\\d{4})/.exec(val); if(m)val=m[3]+'-'+('0'+m[2]).slice(-2)+'-'+('0'+m[1]).slice(-2);} setVal(el,val);}
  filled++;break;}}});
// Mobile verification exactly as live demo: documents-ready -> Proceed -> mobile -> Send OTP, then STOP (OTP manual)
try{if(C.mobile&&!window.__rajeshOtpSent){var btns=[].slice.call(document.querySelectorAll('button,input[type=button],a'));
 var otpBox=document.querySelector('input[placeholder*="OTP" i],input[name*="otp" i]');
 if(!otpBox){var sendBtn=btns.filter(function(b){return /send otp|get otp/i.test(b.textContent||b.value||'');})[0];
  var procBtn=btns.filter(function(b){return /proceed to mobile verification|proceed/i.test(b.textContent||b.value||'');})[0];
  var mobOk=[].slice.call(document.querySelectorAll('input')).some(function(i){return /mobile|phone/i.test((i.placeholder||'')+(i.name||'')+(i.id||''))&&String(i.value||'').replace(/\D/g,'').length>=10;});
  if(sendBtn&&mobOk&&!window.__rajeshSendClicked){window.__rajeshSendClicked=true;window.__rajeshOtpSent=true;sendBtn.click();}
  else if(procBtn&&!sendBtn&&!window.__rajeshProcClicked){window.__rajeshProcClicked=true;procBtn.click();}}}}catch(e){}
var __total=document.querySelectorAll('[data-rajesh-filled]').length;
if(true){
 var b=document.getElementById('rajesh-autofill-banner')||document.createElement('div');b.id='rajesh-autofill-banner';b.textContent=__form?('Rajesh Shop AutoFill: '+__total+' field ভরা হয়েছে (সবুজ দাগ)। Supporting Document 1+2 = Aadhaar Card, দুটোতেই একই নম্বর। মিলিয়ে দেখুন — captcha/OTP আর Submit নিজে করুন।'):('Rajesh Shop AutoFill তৈরি'+(C.name?(' — '+C.name):'')+'। Login করে certificate form খুললেই নিজে ভরে যাবে।');
 b.style.cssText='position:fixed;top:0;left:0;right:0;z-index:999999;background:#14532d;color:#fff;padding:10px 14px;font:600 15px sans-serif;text-align:center';
 if(!b.parentNode)document.body.appendChild(b);}
return JSON.stringify({filled:filled,total:__total,form:__form,otp:__otp});}catch(e){return JSON.stringify({filled:0,total:0,form:false,otp:false,err:String(e&&e.message||e)});}})()`;
}

// ---------- V2.74 bundle gate helpers (pure, unit-tested with dummy data) ----------
// Dedupe a bundle ONLY by identical bytes or the same message/file id (the
// thumbnail/full twin of one send). Perceptual similarity must NEVER drop a
// page: front and back look similar, and a 6-image bundle with duplicate
// copies must collapse to the distinct files, not lose a side.
function dedupeBundleFiles(files, logFn) {
  const crypto = require('crypto');
  const keep = [], seenHash = new Map(), seenId = new Map(); let dropped = 0;
  for (const f of files || []) {
    if (!f || !f.buf || !f.buf.length) continue;
    const hash = crypto.createHash('sha256').update(f.buf).digest('hex');
    const id = String(f.msg_id || f.msgId || f.id || '');
    const dupAt = seenHash.has(hash) ? seenHash.get(hash) : (id && seenId.has(id) ? seenId.get(id) : -1);
    if (dupAt >= 0) {
      dropped++;
      if (f.buf.length > keep[dupAt].buf.length) { keep[dupAt] = f; seenHash.set(hash, dupAt); }
      if (logFn) logFn('♻️ bundle duplicate dropped (identical bytes/message id, kept larger): ' + (f.name || 'file'));
      continue;
    }
    seenHash.set(hash, keep.length); if (id) seenId.set(id, keep.length);
    keep.push(f);
  }
  return { files: keep, dropped };
}
// Classification gate: exactly one front + one back + one photo, a role for
// EVERY image, and a read name. Anything else is incomplete/ambiguous and the
// bundle must STOP (owner alert naming missing/extra) - never slice first-two.
function classifyGate(images, ocr) {
  const roles = ocr && Array.isArray(ocr.roles) ? ocr.roles.map((r) => String(r || '').toLowerCase().trim()) : [];
  const counts = { front: 0, back: 0, photo: 0, other: 0, unknown: 0 };
  for (const r of roles) { if (counts[r] != null) counts[r]++; else counts.unknown++; }
  const missing = [], extra = [];
  for (const r of ['front', 'back', 'photo']) {
    if (!counts[r]) missing.push(r);
    if (counts[r] > 1) extra.push(r + ' x' + counts[r]);
  }
  if (counts.other) extra.push('other x' + counts.other);
  if (counts.unknown) extra.push('unclassified x' + counts.unknown);
  if (roles.length !== (images || []).length) extra.push('roles for ' + roles.length + ' of ' + (images || []).length + ' image(s)');
  const name = String((ocr && ocr.name) || '').trim();
  if (!name) missing.push('name (OCR)');
  const ok = !missing.length && !extra.length;
  const pick = (r) => (images || [])[roles.indexOf(r)] || null;
  return { ok, missing, extra, roles, counts, name,
    ordered: ok ? { front: pick('front'), back: pick('back'), photo: pick('photo') } : null };
}
// Crop tightness (V2.76): a box covering >85% of the frame area is NOT a
// tight crop - the card was not really found on the table/background and the
// near-full photo would go into the PDF (Rajesh's wood-table test). The only
// exception is an already-tight photo: card-like (bright, low-saturation)
// pixels fill >70% of the whole frame AND the frame has real card detail
// (text/photo edges), so a solid pale wall can never pass as a card.
// info = { cardFill, frameDetailOk, frameAspect } from analyzeCardFrame().
// Aspect 1.2-1.9 is preferred (flagged outside it, rejected wildly outside).

// ---------- V2.77 cert role resolution ----------
// Rajesh v2.76 test: Aadhaar BACK (small card on wood) was classified "photo"
// and the same portrait sent repeatedly stayed as extra photo x3, so the gate
// stopped a bundle that actually contained front+back+photo. Resolution:
// (1) perceptual dedupe of duplicate portraits in the bundle, (2) when a side
// is missing and extra photo/other images exist, re-examine those candidates
// locally (card-rectangle score: a card on a table vs a face filling frame)
// and, if still ambiguous, one focused Gemini re-classification, (3) extra
// copies of a role never block: keep the largest, warn the owner.
async function phashBits(buf) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    const sc = Math.min(1, 256 / Math.max(img.width, img.height));
    const W = Math.max(8, Math.round(img.width * sc)), H = Math.max(8, Math.round(img.height * sc));
    const c = createCanvas(W, H), x = c.getContext('2d');
    x.fillStyle = '#ffffff'; x.fillRect(0, 0, W, H); x.drawImage(img, 0, 0, W, H);
    const d = x.getImageData(0, 0, W, H).data, g = new Float64Array(64), n = new Float64Array(64);
    for (let yy = 0; yy < H; yy++) { const r = Math.min(7, (yy * 8 / H) | 0);
      for (let xx = 0; xx < W; xx++) { const col = Math.min(7, (xx * 8 / W) | 0), i = (yy * W + xx) * 4, k = r * 8 + col;
        g[k] += d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11; n[k]++; } }
    let mean = 0; for (let k = 0; k < 64; k++) { g[k] /= n[k]; mean += g[k]; } mean /= 64;
    let bits = ''; for (let k = 0; k < 64; k++) bits += g[k] > mean ? '1' : '0';
    return bits;
  } catch { return ''; }
}
const hamDist = (a, b) => { let h = 0; for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) h++; return h; };
// Perceptual dedupe within a list of images (identical portrait resends,
// recompressed by WhatsApp): keep the largest copy of each near-identical set.
async function dedupePerceptual(images, threshold, logFn) {
  const hashes = await Promise.all((images || []).map((im) => phashBits(im.buf)));
  const keep = [], keepHash = []; let dropped = 0;
  (images || []).forEach((im, i) => {
    const at = hashes[i] ? keepHash.findIndex((h) => h && hamDist(h, hashes[i]) <= (threshold == null ? 8 : threshold)) : -1;
    if (at >= 0) {
      dropped++;
      if (im.buf.length > keep[at].buf.length) { keep[at] = im; keepHash[at] = hashes[i]; }
      if (logFn) logFn('♻️ duplicate portrait dropped in cert bundle (same photo sent again, kept largest)');
    } else { keep.push(im); keepHash.push(hashes[i]); }
  });
  return { files: keep, dropped };
}
const MISSING_BN = { front: 'আধার কার্ডের সামনের পিঠ (নাম/ছবির দিক)', back: 'আধার কার্ডের পিছনের পিঠ (ঠিকানার দিক)',
  photo: 'পাসপোর্ট সাইজ রঙিন ছবি', 'name (OCR)': 'আধার কার্ডের পরিষ্কার ছবি (নাম পড়া যায়নি)' };
function missingBn(missing) { return (missing || []).map((m) => MISSING_BN[m] || m).join(', '); }
// V2.81 SECURITY: Local only means NOTHING leaves the PC - no Gemini OCR,
// no Gemini re-classify, no Gemini crop bbox, no remove.bg. Root cause of
// Rajesh's v2.79 log (Local only yet "cert re-classify [gemini-...]"):
// callers passed geminiKey:'' and `opts.geminiKey || CFG.geminiKey` fell
// back to the env key. An explicit empty key is now respected, and the
// mode itself is a hard guard in every network route.
function ocrModeOf(opts) {
  return String((opts && opts.mode) || (typeof CFG !== 'undefined' && CFG.ocrMode) || 'auto').toLowerCase();
}
function localOnlyMode(opts) { return ocrModeOf(opts) === 'local'; }
function geminiKeyFor(opts) {
  if (localOnlyMode(opts)) return '';
  if (opts && opts.geminiKey != null) return opts.geminiKey;
  return (typeof CFG !== 'undefined' && CFG.geminiKey) || '';
}
// Focused Gemini re-classification of candidate images only (gate retry).
async function reclassifyCandidates(geminiKey, model, candidates, want, logFn, opts) {
  opts = opts || {}; const lg = logFn || log;
  if (localOnlyMode(opts)) return null;   // V2.81 hard guard: Local only
  if (!geminiKey || !candidates.length) return null;
  const fetchImpl = opts.fetchImpl || fetch;
  const parts = [{ text: 'These images were sent for a certificate. Exactly one of them may be the Aadhaar card ' + want +
    ' side. Aadhaar BACK: a printed card (often photographed small on a table/floor) with address text, a large QR code, UIDAI logo/text, NO large face. ' +
    'Aadhaar FRONT: printed card with a SMALL photo, name, date of birth, 12-digit number. ' +
    'A person/passport PHOTO: a large human face filling much of the frame, no card, no QR code, no printed address block. ' +
    'Do not call a card a photo just because it is small in the frame. Reply ONLY JSON: {"roles":["back","photo"]} with one role per image in order (' +
    candidates.length + ' images), each "front", "back", "photo" or "other".' }];
  for (const im of candidates) {
    const small = await shrinkImage(im.buf, im.mime, 768, 80);
    parts.push({ inlineData: { mimeType: small.mime, data: small.buf.toString('base64') } });
  }
  const models = [...new Set([model, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest'].filter(Boolean))];
  for (const mdl of models) {
    try {
      const r = await fetchImpl(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(mdl)}:generateContent`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
        body: JSON.stringify({ contents: [{ role: 'user', parts }], generationConfig: { maxOutputTokens: 200, responseMimeType: 'application/json' } }),
        signal: AbortSignal.timeout(30000) });
      if (!r.ok) throw new Error('Gemini HTTP ' + r.status);
      const j = await r.json();
      const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
      const data = parseOcrJson(ans);
      if (Array.isArray(data.roles) && data.roles.length === candidates.length) {
        lg('📜 cert re-classify [' + mdl + '] roles=' + JSON.stringify(data.roles));
        return data.roles.map((x) => String(x || '').toLowerCase().trim());
      }
    } catch (e) { lg('⚠️ cert re-classify failed [' + mdl + ']: ' + e.message); }
  }
  return null;
}
// Resolve roles into exactly front+back+photo when the evidence allows.
// Returns { gate, warnings, droppedDuplicates, reclassified }.
async function resolveCertRoles(images, ocr, opts) {
  opts = opts || {}; const lg = opts.logFn || log;
  const warnings = []; let droppedDuplicates = 0; const reclassified = [];
  let roles = (ocr && Array.isArray(ocr.roles) ? ocr.roles : []).map((r) => String(r || '').toLowerCase().trim());
  if (roles.length !== (images || []).length) roles = (images || []).map(() => 'other');
  const idxOf = (r) => roles.map((x, i) => x === r ? i : -1).filter((i) => i >= 0);
  // (1) duplicate portraits: dedupe ONLY when front+back already found.
  // V2.81: Rajesh log roles photo/back/photo - the misread FRONT was
  // perceptual-deduped away as a duplicate portrait, then excluded from
  // recovery, so front could never come back. Missing side first.
  if (idxOf('photo').length > 1 && idxOf('front').length && idxOf('back').length) {
    const photoIdx = idxOf('photo');
    const dd = await dedupePerceptual(photoIdx.map((i) => images[i]), 8, lg);
    droppedDuplicates += dd.dropped;
    if (dd.dropped) warnings.push('একই ছবি বারবার পাঠানো হয়েছিল — duplicate ছবি বাদ দিয়ে একটা রাখা হয়েছে');
    const keptSet = new Set(dd.files);
    roles = roles.map((r, i) => (r === 'photo' && !keptSet.has(images[i])) ? 'duplicate' : r);
  }
  // (2) missing side + spare candidates: local card score, then Gemini retry.
  for (const want of ['back', 'front']) {
    if (idxOf(want).length) continue;
    const spare = roles.map((r, i) => (r === 'photo' || r === 'other' || r === 'duplicate') ? i : -1)
      .filter((i) => i >= 0 && !(want === 'back' && idxOf('photo').length === 1 && roles[i] === 'photo' && idxOf('other').length === 0 && images.length <= 3));
    // candidates: every spare except we must keep one photo if possible
    const candIdx = spare.filter((i) => roles[i] !== 'photo' || idxOf('photo').length > 1);
    if (!candIdx.length) continue;
    const scored = [];
    for (const i of candIdx) {
      let score = -999;
      try {
        const frame = await analyzeCardFrame(images[i].buf);
        const best = frame && frame.candidates && frame.candidates[0];
        if (best && best.ok) score = best.score;
        else if (frame) score = Math.round((frame.cardFill || 0) * 40 + (frame.edgeFrac || 0) * 200);
      } catch {}
      scored.push({ i, score });
    }
    scored.sort((a, b) => b.score - a.score);
    let pick = null, how = '';
    if (scored.length && scored[0].score >= 100 && (scored.length === 1 || scored[0].score - scored[1].score >= 12)) {
      pick = scored[0].i; how = 'local card-rectangle score ' + scored[0].score;
    } else if (geminiKeyFor(opts)) {
      const rr = await reclassifyCandidates(geminiKeyFor(opts), opts.model || CFG.geminiModel,
        candIdx.map((i) => images[i]), want, lg, opts);
      if (rr) {
        const hits = rr.map((r, k) => r === want ? candIdx[k] : -1).filter((i) => i >= 0);
        if (hits.length === 1) { pick = hits[0]; how = 'Gemini re-classification'; }
      }
    }
    if (pick != null) {
      lg('📜 cert role fixed: image ' + (pick + 1) + ' "' + roles[pick] + '" -> "' + want + '" (' + how + ')');
      reclassified.push({ index: pick, from: roles[pick], to: want, how });
      roles[pick] = want;
    }
  }
  if (!idxOf('photo').length && idxOf('other').length === 1) { roles[idxOf('other')[0]] = 'photo'; reclassified.push({ index: idxOf('other')[0], from: 'other', to: 'photo', how: 'only spare image' }); }
  // V2.81 local-only completion: OCR text weak/absent but the images
  // themselves show two card rectangles + one non-card (portrait). Assign
  // front/back to the two card-like images (OCR cues decide which side,
  // address/relation cues = back) and photo to the least card-like spare.
  // This is what Rajesh's v2.79 Local-only bundle needed: roles were
  // back/other/other with card scores 130/121 and no Gemini allowed.
  if ((!idxOf('front').length || !idxOf('back').length || !idxOf('photo').length) && images.length >= 3) {
    const spareIdx = roles.map((r, i) => (r === 'other' || r === 'photo' || r === 'duplicate') ? i : -1).filter((i) => i >= 0);
    const scoredAll = [];
    for (const i of spareIdx) {
      let score = -999;
      try {
        const frame = await analyzeCardFrame(images[i].buf);
        const best = frame && frame.candidates && frame.candidates[0];
        if (best && best.ok) score = best.score;
        else if (frame) score = Math.round((frame.cardFill || 0) * 40 + (frame.edgeFrac || 0) * 200);
      } catch {}
      scoredAll.push({ i, score });
    }
    scoredAll.sort((a, b) => b.score - a.score);
    const cardLike = scoredAll.filter((x) => x.score >= 80);
    const texts = (ocr && Array.isArray(ocr._texts)) ? ocr._texts : [];
    const cueOf = (i) => { try { return ocrCues(texts[i] || ''); } catch { return { front: 0, back: 0 }; } };
    for (const want of ['front', 'back']) {
      if (idxOf(want).length) continue;
      const pool = cardLike.filter((x) => roles[x.i] === 'other' || roles[x.i] === 'photo' || roles[x.i] === 'duplicate');
      if (!pool.length) continue;
      // keep one spare for photo when photo is still missing
      const usable = (!idxOf('photo').length && pool.length === spareIdx.filter((i) => roles[i] === 'other' || roles[i] === 'photo' || roles[i] === 'duplicate').length && pool.length < 3)
        ? pool.slice(0, Math.max(0, pool.length - 1)) : pool;
      if (!usable.length) continue;
      usable.sort((a, b) => {
        const ca = cueOf(a.i), cb = cueOf(b.i);
        const da = want === 'front' ? ca.front - ca.back : ca.back - ca.front;
        const db = want === 'front' ? cb.front - cb.back : cb.back - cb.front;
        return (db - da) || (b.score - a.score);
      });
      const pick = usable[0];
      lg('📜 cert role fixed: image ' + (pick.i + 1) + ' "' + roles[pick.i] + '" -> "' + want +
         '" (local card-rectangle score ' + pick.score + ', OCR cues)');
      reclassified.push({ index: pick.i, from: roles[pick.i], to: want, how: 'local card score ' + pick.score });
      roles[pick.i] = want;
    }
    if (!idxOf('photo').length) {
      const rest = scoredAll.filter((x) => roles[x.i] === 'other');
      if (rest.length) {
        const pick = rest[rest.length - 1];   // least card-like = portrait
        lg('📜 cert role fixed: image ' + (pick.i + 1) + ' "other" -> "photo" (least card-like, score ' + pick.score + ')');
        reclassified.push({ index: pick.i, from: 'other', to: 'photo', how: 'least card-like' });
        roles[pick.i] = 'photo';
      }
    }
  }
  // (3) extra copies of a role never block: keep largest, drop the rest.
  for (const r of ['front', 'back', 'photo']) {
    const idx = idxOf(r);
    if (idx.length > 1) {
      idx.sort((a, b) => images[b].buf.length - images[a].buf.length);
      for (const i of idx.slice(1)) { roles[i] = 'duplicate'; droppedDuplicates++; }
      warnings.push('বাড়তি ' + r + ' ছবি বাদ দিয়ে সবচেয়ে পরিষ্কারটা রাখা হয়েছে — মিলিয়ে দেখুন');
    }
  }
  const selIdx = ['front', 'back', 'photo'].map((r) => idxOf(r)[0]).filter((i) => i != null);
  const selImages = selIdx.map((i) => images[i]);
  const selRoles = selIdx.map((i) => roles[i]);
  const gate = classifyGate(selImages, { ...(ocr || {}), roles: selRoles });
  gate.roles = roles; gate.selectedRoles = selRoles;
  return { gate, warnings, droppedDuplicates, reclassified, roles };
}

function validateCropBox(b, info) {
  info = info || {};
  if (!b || !(b.w > 0.22) || !(b.h > 0.12) || b.x < 0 || b.y < 0 || b.x + b.w > 1.02 || b.y + b.h > 1.02)
    return { ok: false, reason: 'invalid bbox' };
  const area = b.w * b.h;
  const alreadyTight = info.cardFill > 0.70 && info.frameDetailOk !== false;
  if (area > 0.85 && !alreadyTight)
    return { ok: false, reason: 'untight bbox area ' + area.toFixed(2) + ' (>0.85, card-like fill ' +
      (info.cardFill == null ? 'unknown' : Math.round(info.cardFill * 100) + '%') + ' - card not tightly found)' };
  if (b.w >= 0.97 && b.h >= 0.92 && !alreadyTight)
    return { ok: false, reason: 'near-full-frame bbox (card not tightly found)' };
  let aspect = null, aspectPreferred = true;
  if (info.frameAspect) {
    aspect = (b.w / b.h) * info.frameAspect;
    aspectPreferred = aspect >= 1.2 && aspect <= 1.9;
    if (aspect < 0.9 || aspect > 2.4)
      return { ok: false, reason: 'crop aspect ' + aspect.toFixed(2) + ' is not card-like', aspect, aspectPreferred };
  }
  return { ok: true, reason: '', area, aspect, aspectPreferred, alreadyTight };
}
function cleanChildEnv(env) {
  // Same clean-env rule as passport_sheet.py _clean_env(): a frozen/PyInstaller
  // parent must not poison a system Python child (python3xx.dll conflict).
  const out = { ...(env || process.env) };
  for (const k of Object.keys(out))
    if (['PYTHONHOME','PYTHONPATH','PYTHONSTARTUP','PYTHONEXECUTABLE','PYTHONPLATLIBDIR','TCL_LIBRARY','TK_LIBRARY','_MEIPASS2'].includes(k) || k.startsWith('_PYI')) delete out[k];
  return out;
}

// ---------- V2.75 image sanity: black/blank can NEVER pass ----------
// Root cause of Rajesh's 2026-12-26 test (PDF front slot solid BLACK, photo
// 1.1 KB blank white claimed as white-bg success): every canvas was left
// transparent and encoded straight to JPEG - transparent pixels become BLACK
// in JPEG (alpha image, or a crop box landing outside the frame, draws
// nothing -> solid black), and a rembg result with alpha all-zero pasted on
// white became a blank white photo. Nothing pixel-checked any stage.
// Now: (a) every canvas is WHITE-filled before drawing (alpha -> white,
// never black), (b) every stage - original, crop, PDF embed, bg-removed
// photo, compressed photo - is pixel-checked with imageStats(), and a
// black/blank result is rejected so the next route is tried (other crop,
// then the original full frame). A black/blank file is never claimed good.
async function imageStats(buf) {
  try {
    if (!buf || !buf.length) return null;
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    if (!img.width || !img.height) return null;
    const k = Math.min(1, 256 / Math.max(img.width, img.height));
    const W = Math.max(1, Math.round(img.width * k)), H = Math.max(1, Math.round(img.height * k));
    const ca = createCanvas(W, H); ca.getContext('2d').drawImage(img, 0, 0, W, H);   // alpha pass
    const da = ca.getContext('2d').getImageData(0, 0, W, H).data;
    const cw = createCanvas(W, H), xw = cw.getContext('2d');                          // on-white pass
    xw.fillStyle = '#ffffff'; xw.fillRect(0, 0, W, H); xw.drawImage(img, 0, 0, W, H);
    const d = xw.getImageData(0, 0, W, H).data;
    let n = 0, sum = 0, sum2 = 0, black = 0, white = 0, transp = 0;
    for (let i = 0; i < d.length; i += 16) {   // every 4th pixel
      const lum = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
      n++; sum += lum; sum2 += lum * lum;
      if (lum < 16) black++;
      if (lum > 245) white++;
      if (da[i + 3] < 16) transp++;
    }
    const mean = sum / n;
    const r1 = (v) => Math.round(v * 10) / 10;
    return { width: img.width, height: img.height, aspect: Math.round(100 * img.width / img.height) / 100,
      mean: r1(mean), stddev: r1(Math.sqrt(Math.max(0, sum2 / n - mean * mean))),
      pctBlack: r1(100 * black / n), pctWhite: r1(100 * white / n),
      pctTransparent: r1(100 * transp / n), bytes: buf.length };
  } catch { return null; }
}
function validateImageStats(st) {
  if (!st) return { ok: false, reason: 'ছবি পড়া যায়নি (decode হয়নি)' };
  if (st.width < 40 || st.height < 40) return { ok: false, reason: 'ছবি খুব ছোট (' + st.width + 'x' + st.height + ')' };
  if (st.pctTransparent > 97) return { ok: false, reason: 'ছবি প্রায় পুরো transparent/ফাঁকা (' + st.pctTransparent + '%)' };
  if (st.pctBlack > 85) return { ok: false, reason: 'ছবি প্রায় পুরো কালো (' + st.pctBlack + '% কালো)' };
  if (st.pctWhite > 97) return { ok: false, reason: 'ছবি প্রায় পুরো সাদা/ফাঁকা (' + st.pctWhite + '% সাদা)' };
  if (st.stddev < 5) return { ok: false, reason: 'ছবিতে কোনো detail নেই (blank, stddev ' + st.stddev + ')' };
  return { ok: true, reason: '' };
}
async function checkImage(buf, label) {
  const stats = await imageStats(buf);
  const v = validateImageStats(stats);
  if (!v.ok) log('⚠️ image sanity FAIL [' + (label || 'image') + ']: ' + v.reason + (stats ? ' stats=' + JSON.stringify(stats) : ''));
  return { ok: v.ok, reason: v.reason, stats };
}
// White-flattened JPEG encode. upscale=true may enlarge (photo size target).
async function encodeJpeg(buf, maxDim, quality, upscale) {
  const { createCanvas, loadImage } = require('@napi-rs/canvas');
  const img = await loadImage(buf);
  let k = (maxDim || 1600) / Math.max(img.width, img.height);
  if (!upscale) k = Math.min(1, k);
  k = Math.min(k, 3);
  const c = createCanvas(Math.max(1, Math.round(img.width * k)), Math.max(1, Math.round(img.height * k)));
  const x = c.getContext('2d');
  x.fillStyle = '#ffffff'; x.fillRect(0, 0, c.width, c.height);   // alpha -> white, NEVER black
  x.drawImage(img, 0, 0, c.width, c.height);
  return { buf: c.toBuffer('image/jpeg', quality || 82), mime: 'image/jpeg', width: c.width, height: c.height };
}

// ---------- Aadhaar front+back -> ONE upload PDF (front top, back bottom, A4) ----------
async function shrinkImage(buf, mime, maxDim, quality) {
  try { const r = await encodeJpeg(buf, maxDim, quality, false); return { buf: r.buf, mime: r.mime }; }
  catch { return { buf, mime }; }
}
// ---------- V2.76 white-background verification + flood-fill fallback ----------
// Rajesh's PC test: the portrait background did NOT become white. Root cause:
// the release zip pack list never included passport_sheet.py (it was only
// inside the .exe), so Node's removeBgWhite() could not find the script next
// to local-print-server.js and silently fell back to the original photo.
// Fixes: passport_sheet.py ships in the zip (+ the GUI extracts its bundled
// copy next to the .exe), the exact failure reason is logged/reported, a
// "white-bg" result is only claimed after a corner/border pixel check, and
// when rembg truly cannot run a flood-fill from the edges whitens plain
// backgrounds for real. Busy background + no rembg = original + owner alert.
async function verifyWhiteBg(buf) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    if (!img.width || !img.height) return { ok: false, reason: 'ছবি পড়া যায়নি' };
    const k = Math.min(1, 512 / Math.max(img.width, img.height));
    const W = Math.max(8, Math.round(img.width * k)), H = Math.max(8, Math.round(img.height * k));
    const c = createCanvas(W, H), x = c.getContext('2d');
    x.fillStyle = '#ffffff'; x.fillRect(0, 0, W, H); x.drawImage(img, 0, 0, W, H);
    const d = x.getImageData(0, 0, W, H).data;
    const nearWhite = (i) => d[i] > 240 && d[i + 1] > 240 && d[i + 2] > 240;
    const patch = Math.max(3, Math.round(Math.min(W, H) * 0.06));
    const cornerMean = (cx, cy) => {
      let r = 0, g = 0, b = 0, n = 0;
      for (let yy = cy; yy < cy + patch; yy++) for (let xx = cx; xx < cx + patch; xx++) {
        const i = (yy * W + xx) * 4; r += d[i]; g += d[i + 1]; b += d[i + 2]; n++;
      }
      return [Math.round(r / n), Math.round(g / n), Math.round(b / n)];
    };
    const corners = [cornerMean(0, 0), cornerMean(W - patch, 0), cornerMean(0, H - patch), cornerMean(W - patch, H - patch)];
    const cornerWhite = corners.map((m) => Math.min(m[0], m[1], m[2]) > 240);
    const ring = Math.max(2, Math.round(Math.min(W, H) * 0.03));
    let borderN = 0, borderWhite = 0, nonWhite = 0, centerN = 0, centerNonWhite = 0;
    for (let yy = 0; yy < H; yy++) for (let xx = 0; xx < W; xx++) {
      const i = (yy * W + xx) * 4, wht = nearWhite(i);
      if (!wht) nonWhite++;
      if (xx < ring || yy < ring || xx >= W - ring || yy >= H - ring) { borderN++; if (wht) borderWhite++; }
      if (xx >= W * 0.25 && xx < W * 0.75 && yy >= H * 0.2 && yy < H * 0.8) { centerN++; if (!wht) centerNonWhite++; }
    }
    const borderWhiteFrac = borderN ? borderWhite / borderN : 0;
    const nonWhiteFrac = nonWhite / (W * H);
    const centerNonWhiteFrac = centerN ? centerNonWhite / centerN : 0;
    const stats = { corners, cornerWhite, borderWhiteFrac: Math.round(borderWhiteFrac * 100) / 100,
      nonWhiteFrac: Math.round(nonWhiteFrac * 100) / 100, centerNonWhiteFrac: Math.round(centerNonWhiteFrac * 100) / 100 };
    // Top corners must be white (shoulders may legitimately touch the bottom
    // corners), most of the border white, and a real subject must remain.
    if (!cornerWhite[0] || !cornerWhite[1])
      return { ok: false, reason: 'উপরের কোণ সাদা নয় (corner ' + corners.slice(0, 2).map((m) => m.join(',')).join(' / ') + ')', stats };
    if (borderWhiteFrac < 0.55)
      return { ok: false, reason: 'background বেশিরভাগ সাদা নয় (border white ' + Math.round(borderWhiteFrac * 100) + '%)', stats };
    if (nonWhiteFrac < 0.03 || centerNonWhiteFrac < 0.08)
      return { ok: false, reason: 'subject পাওয়া যাচ্ছে না (blank সন্দেহ)', stats };
    if (nonWhiteFrac > 0.9)
      return { ok: false, reason: 'background সাদা হয়নি (non-white ' + Math.round(nonWhiteFrac * 100) + '%)', stats };
    return { ok: true, reason: '', stats };
  } catch (e) { return { ok: false, reason: 'white-bg check failed: ' + e.message }; }
}
// Flood-fill whitening for PLAIN backgrounds (studio wall / solid colour):
// region-grow from every border pixel through similar colours, paint that
// region white. Refuses busy backgrounds (border colour variance high) and
// any result that would eat the subject (centre flooded / subject gone) -
// the caller then keeps the original with a truthful warning.
async function floodFillWhiteBg(buf, opts) {
  opts = opts || {};
  const fail = (reason) => { if (opts.onReason) { try { opts.onReason(reason); } catch {} } return null; };
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    if (!img.width || !img.height) return fail('ছবি পড়া যায়নি');
    const k = Math.min(1, 1000 / Math.max(img.width, img.height));
    const W = Math.max(8, Math.round(img.width * k)), H = Math.max(8, Math.round(img.height * k));
    const c = createCanvas(W, H), x = c.getContext('2d');
    x.fillStyle = '#ffffff'; x.fillRect(0, 0, W, H); x.drawImage(img, 0, 0, W, H);
    const id = x.getImageData(0, 0, W, H), d = id.data;
    // Border colour model: median + spread. Busy border = not a plain wall.
    const borderIdx = [];
    for (let xx = 0; xx < W; xx++) { borderIdx.push(xx, (H - 1) * W + xx); }
    for (let yy = 0; yy < H; yy++) { borderIdx.push(yy * W, yy * W + W - 1); }
    const med = [0, 1, 2].map((ch) => {
      const vals = borderIdx.map((p) => d[p * 4 + ch]).sort((a, b) => a - b);
      return vals[Math.floor(vals.length / 2)];
    });
    let varSum = 0;
    for (const p of borderIdx) for (let ch = 0; ch < 3; ch++) varSum += (d[p * 4 + ch] - med[ch]) ** 2;
    const borderStd = Math.sqrt(varSum / (borderIdx.length * 3));
    if (borderStd > 48) return fail('background plain নয় (border colour ছড়ানো, flood-fill নিরাপদ নয়)');
    const bg = new Uint8Array(W * H);
    const queue = new Int32Array(W * H); let qh = 0, qt = 0;
    for (const p of borderIdx) if (!bg[p]) { bg[p] = 1; queue[qt++] = p; }
    const dist2 = (p, q) => { const a = p * 4, b = q * 4;
      return (d[a] - d[b]) ** 2 + (d[a + 1] - d[b + 1]) ** 2 + (d[a + 2] - d[b + 2]) ** 2; };
    const medDist2 = (p) => { const a = p * 4;
      return (d[a] - med[0]) ** 2 + (d[a + 1] - med[1]) ** 2 + (d[a + 2] - med[2]) ** 2; };
    // Gradient barrier: a subject edge (hair/shirt outline) is a sharp colour
    // step - flood must not creep through the anti-aliased edge into dark
    // hair whose colour is merely near the background median.
    const grad = new Float32Array(W * H);
    for (let yy = 0; yy < H; yy++) for (let xx = 0; xx < W; xx++) {
      const p = yy * W + xx;
      grad[p] = Math.max(xx < W - 1 ? Math.sqrt(dist2(p, p + 1)) : 0,
                         yy < H - 1 ? Math.sqrt(dist2(p, p + W)) : 0);
    }
    while (qh < qt) {
      const p = queue[qh++], px = p % W, py = (p / W) | 0;
      const tryN = (q) => {
        if (bg[q]) return;
        // Grow through smooth background (small step from the flooded pixel,
        // still plausibly background-coloured); a subject edge is a big step.
        if (dist2(p, q) < 24 * 24 && medDist2(q) < 78 * 78 && (grad[q] < 50 || medDist2(q) < 35 * 35)) { bg[q] = 1; queue[qt++] = q; }
      };
      if (px > 0) tryN(p - 1);
      if (px < W - 1) tryN(p + 1);
      if (py > 0) tryN(p - W);
      if (py < H - 1) tryN(p + W);
    }
    let bgN = 0, centerN = 0, centerBg = 0;
    for (let yy = 0; yy < H; yy++) for (let xx = 0; xx < W; xx++) {
      const p = yy * W + xx;
      if (bg[p]) bgN++;
      if (xx >= W * 0.38 && xx < W * 0.62 && yy >= H * 0.28 && yy < H * 0.62) { centerN++; if (bg[p]) centerBg++; }   // face core: flooded = subject eaten
    }
    const bgFrac = bgN / (W * H), centerBgFrac = centerN ? centerBg / centerN : 1;
    if (bgFrac < 0.12 || bgFrac > 0.88) return fail('flood-fill background অংশ ঠিক নয় (' + Math.round(bgFrac * 100) + '%)');
    if (centerBgFrac > 0.35) return fail('flood-fill subject-এ ঢুকে যাচ্ছে - বন্ধ করা হলো');
    for (let p = 0; p < W * H; p++) {
      const i = p * 4;
      if (bg[p]) { d[i] = 255; d[i + 1] = 255; d[i + 2] = 255; d[i + 3] = 255; continue; }
      // Halo removal: a subject-edge pixel still background-coloured -> white.
      const px = p % W, py = (p / W) | 0;
      const touchesBg = (px > 0 && bg[p - 1]) || (px < W - 1 && bg[p + 1]) || (py > 0 && bg[p - W]) || (py < H - 1 && bg[p + W]);
      if (touchesBg && medDist2(p) < 80 * 80) { d[i] = 255; d[i + 1] = 255; d[i + 2] = 255; d[i + 3] = 255; }
    }
    x.putImageData(id, 0, 0);
    const out = { buf: c.toBuffer('image/jpeg', 92), mime: 'image/jpeg', method: 'flood-fill',
      bgFrac: Math.round(bgFrac * 100) / 100, borderStd: Math.round(borderStd) };
    const v = await verifyWhiteBg(out.buf);
    if (!v.ok) return fail('flood-fill result white check fail: ' + v.reason);
    out.whiteStats = v.stats;
    log('📜 Certificate photo background whitened by flood-fill (plain background, ' + Math.round(bgFrac * 100) + '% background, corners white verified)');
    return out;
  } catch (e) { return fail('flood-fill failed: ' + e.message); }
}
// Owner rule 2026-12-23 + V2.74/V2.76: certificate photo background removed
// (white bg) FIRST, through the SAME passport_sheet.py ensure_rembg route as
// the passport flow (clean env, system-Python discovery, one-time install,
// remove.bg fallback) via its --cert-photo-filter mode. V2.76: the script is
// looked for next to the Agent (the release zip now ships passport_sheet.py
// and the GUI extracts its bundled copy there), every failure reason is
// reported via opts.onReason (never a silent fallback), and the output must
// pass verifyWhiteBg() (corners/border white, subject present) before it may
// be called white-bg. Returns null on any failure.
function removeBgWhite(buf, opts) {
  opts = opts || {};
  const fail = (reason) => {
    log('⚠️ photo background-remove (rembg route) failed: ' + reason);
    if (opts.onReason) { try { opts.onReason(reason); } catch {} }
    return null;
  };
  return new Promise((resolve) => {
    const { spawn } = require('child_process');
    // An explicit scriptPath is authoritative (tests / owner override);
    // otherwise search the Agent folder and neighbours.
    const scriptCands = (opts.scriptPath ? [opts.scriptPath]
      : [process.env.PASSPORT_SHEET_PATH,
        path.join(__dirname, 'passport_sheet.py'),
        path.join(process.cwd(), 'passport_sheet.py'),
        path.join(__dirname, '..', 'passport_sheet.py')]).filter(Boolean);
    const script = scriptCands.find((p) => { try { return fs.existsSync(p); } catch { return false; } });
    if (!script) return resolve(fail('passport_sheet.py Agent folder-এ পাওয়া যায়নি (খোঁজা হয়েছে: ' +
      scriptCands.join(', ') + ') - rembg route চলেনি'));
    const tries = opts.pythonTries || (process.platform === 'win32'
      ? [['py', ['-3.12']], ['py', ['-3.11']], ['py', ['-3.10']], ['py', ['-3.13']], ['py', ['-3']], ['python', []], ['python3', []]]
      : [['python3', []], ['python', []]]);
    const childEnv = cleanChildEnv();
    const removebgKey = localOnlyMode(opts) ? '' : (opts.removebgKey != null ? opts.removebgKey : ((typeof CFG !== 'undefined' && CFG.removebgKey) || ''));   // V2.81 Local only: no remove.bg upload
    if (removebgKey) childEnv.REMOVEBG_API_KEY = removebgKey;
    let i = 0, lastWhy = 'no Python tried';
    const attempt = () => {
      if (i >= tries.length) return resolve(fail('কোনো Python/rembg route কাজ করেনি (' + lastWhy + ')'));
      const [cmd, pre] = tries[i++];
      let out = [], err = '', done = false, timedOut = false, child;
      try { child = spawn(cmd, [...pre, script, '--cert-photo-filter'], { windowsHide: true, env: childEnv }); }
      catch (e) { lastWhy = cmd + ' spawn: ' + e.message; return attempt(); }
      const timer = setTimeout(() => { timedOut = true; try { child.kill(); } catch {} }, opts.timeoutMs || 300000);
      child.stdout.on('data', (d) => out.push(d));
      child.stderr.on('data', (d) => { err += d; });
      child.on('error', (e) => { clearTimeout(timer); if (!done) { done = true; lastWhy = cmd + ': ' + e.message; attempt(); } });
      child.on('close', async (rc) => {
        clearTimeout(timer); if (done) return; done = true;
        const jpg = Buffer.concat(out);
        if (timedOut)   // a first-time rembg install may still be running; do not restart it per Python
          return resolve(fail(cmd + ' ' + pre.join(' ') + ' timeout (' + Math.round((opts.timeoutMs || 300000) / 1000) +
            's, rembg install/model download চলতে পারে) - পরেরবার আবার চেষ্টা হবে'));
        if (rc !== 0 || jpg.length < 500 || !(jpg[0] === 0xff && jpg[1] === 0xd8)) {
          lastWhy = cmd + ' ' + pre.join(' ') + ' rc=' + rc + (err ? ': ' + err.trim().slice(-200) : '');
          log('⚠️ photo background-remove via passport_sheet.py failed (' + lastWhy + ')');
          return attempt();
        }
        // V2.75+V2.76: blank/black OR not-actually-white output is a FAILURE,
        // never a white-bg success claim.
        const chk = await checkImage(jpg, 'cert photo bg-removed');
        if (!chk.ok || (jpg.length < 8 * 1024 && chk.stats && chk.stats.pctWhite > 80)) {
          lastWhy = 'output rejected: ' + (chk.reason || 'খুব ছোট সাদা file');
          log('⚠️ photo background-remove output REJECTED (' + lastWhy + ') - blank/black photo ব্যবহার হবে না');
          return attempt();
        }
        const wv = await verifyWhiteBg(jpg);
        if (!wv.ok) {
          lastWhy = 'output white নয়: ' + wv.reason;
          log('⚠️ photo background-remove output REJECTED (' + lastWhy + ') - সাদা background দাবি করা হবে না');
          return attempt();
        }
        log('📜 Certificate photo background removed (white bg verified: corners ' +
          wv.stats.corners.map((m) => m.join(',')).join(' / ') + ', passport_sheet ensure_rembg via ' +
          cmd + ' ' + pre.join(' ') + ', ' + Math.round(jpg.length / 1024) + ' KB)');
        resolve({ buf: jpg, mime: 'image/jpeg', method: 'passport_sheet', stats: chk.stats, whiteStats: wv.stats });
      });
      child.stdin.on('error', () => {});
      child.stdin.end(buf);
    };
    attempt();
  });
}
// Owner rule 2026-12-23: portal photo must be UNDER 100 KB. V2.74: hard-verify
// (throws instead of returning oversize). V2.75: also a healthy SIZE target -
// a 1-5 KB result is a blank-photo symptom, so re-encode bigger (larger dims
// / higher quality, upscaling if needed) aiming 25-95 KB; pixel-check in and
// out; hard-reject a <5 KB / blank / black result. No early return: the photo
// is always white-flattened and checked, even when already under the limit.
async function compressPhotoUnder100KB(buf, mime) {
  const srcChk = await checkImage(buf, 'cert photo compress input');
  if (!srcChk.ok) throw new Error('photo blank/black: ' + srcChk.reason);
  const LIMIT = 100 * 1024;
  let chosen = null;
  for (const [dim, q] of [[1200,92],[1000,90],[900,88],[800,86],[700,84],[620,82],[540,80],[470,76],[410,72],[360,68],[320,62],[280,56],[240,50],[200,44],[170,38],[150,34]]) {
    let r = null;
    try { r = await encodeJpeg(buf, dim, q, false); } catch { r = null; }
    if (r && r.buf.length < LIMIT) { chosen = r; break; }   // largest dims that fit
  }
  if (!chosen) throw new Error('photo could not be compressed under 100 KB');
  if (chosen.buf.length < 15 * 1024) {   // too small = suspicious; grow it
    for (const [dim, q] of [[1600,96],[1400,95],[1200,94]]) {
      let r = null;
      try { r = await encodeJpeg(buf, dim, q, true); } catch { r = null; }
      if (r && r.buf.length < LIMIT && r.buf.length > chosen.buf.length) chosen = r;
      if (chosen.buf.length >= 25 * 1024) break;
    }
  }
  const chk = await checkImage(chosen.buf, 'cert photo compressed');
  if (!chk.ok) throw new Error('compressed photo blank/black: ' + chk.reason);
  if (chosen.buf.length < 5 * 1024)
    throw new Error('compressed photo too small (' + Math.round(chosen.buf.length / 1024) + ' KB) - blank সন্দেহ, ব্যবহার হবে না');
  return { buf: chosen.buf, mime: 'image/jpeg', stats: chk.stats,
    warning: chosen.buf.length < 15 * 1024 ? 'photo file ছোট (' + Math.round(chosen.buf.length / 1024) + ' KB) — নিজে দেখে নিন' : '' };
}
// V2.75+V2.76 certificate photo, truthful end to end: white bg ONLY when the
// result pixel-checks as white corners/border with the subject preserved
// (rembg route first, flood-fill for plain backgrounds when rembg cannot
// run); otherwise the ORIGINAL portrait (resized/compressed, pixel-checked)
// with an explicit warning naming the reason - never a blank/black file,
// never a false white-bg claim. Output is compressed to 15-95 KB.
// Returns {buf, method:'white-bg'|'original', bgMethod, sizeKB, warning,
// whiteStats} or {buf:null,...}.
async function prepareCertPhoto(photo, opts) {
  opts = opts || {};
  const buf = photo && photo.buf, mime = photo && photo.mime;
  const origChk = await checkImage(buf, 'cert photo original');
  if (!origChk.ok)
    return { buf: null, method: 'invalid', reason: origChk.reason,
      warning: 'Photo ছবিটাই blank/black এসেছে (' + origChk.reason + ') — customer-এর কাছে আবার photo চান' };
  const reasons = [];
  const acceptWhite = async (bg, bgMethod) => {
    if (!bg || !bg.buf) return null;
    const chk = await checkImage(bg.buf, 'cert photo bg-removed');
    if (!chk.ok || (bg.buf.length < 8 * 1024 && chk.stats && chk.stats.pctWhite > 80)) {
      reasons.push('bg-removed output বাদ (' + (chk.reason || 'খুব ছোট সাদা file') + ')');
      log('⚠️ bg-removed photo REJECTED (' + reasons[reasons.length - 1] + ')');
      return null;
    }
    const wv = await verifyWhiteBg(bg.buf);
    if (!wv.ok) {
      reasons.push('background সাদা হয়নি (' + wv.reason + ')');
      log('⚠️ bg-removed photo REJECTED - white check: ' + wv.reason);
      return null;
    }
    try {
      const cp = await compressPhotoUnder100KB(bg.buf, bg.mime);
      const fv = await verifyWhiteBg(cp.buf);   // final file, after compression
      if (!fv.ok) { reasons.push('compress-এর পর সাদা থাকেনি (' + fv.reason + ')'); return null; }
      return { buf: cp.buf, mime: 'image/jpeg', method: 'white-bg', bgMethod: bgMethod || bg.method || 'rembg',
        sizeKB: Math.round(cp.buf.length / 1024), stats: cp.stats, whiteStats: fv.stats, warning: cp.warning || '' };
    } catch (e) { reasons.push('white-bg photo compress fail: ' + e.message); return null; }
  };
  const removeImpl = opts.removeBgImpl || removeBgWhite;
  let bg = null;
  try {
    bg = await removeImpl(buf, { ...(opts.removeBgOpts || {}), mode: opts.mode,   // V2.81 Local only guard reaches remove.bg route
      onReason: (r) => reasons.push(r) });
  } catch (e) { reasons.push(e.message); bg = null; }
  const white = await acceptWhite(bg, bg && bg.method === 'passport_sheet' ? 'rembg' : (bg && bg.method));
  if (white) return white;
  if (!opts.noFlood) {
    const floodImpl = opts.floodImpl || floodFillWhiteBg;
    let fl = null;
    try { fl = await floodImpl(buf, { onReason: (r) => reasons.push(r) }); }
    catch (e) { reasons.push('flood-fill: ' + e.message); }
    const floodWhite = await acceptWhite(fl, 'flood-fill');
    if (floodWhite) return floodWhite;
  }
  try {
    const cp = await compressPhotoUnder100KB(buf, mime);
    const why = [...new Set(reasons)].join('; ').slice(0, 300);
    return { buf: cp.buf, mime: 'image/jpeg', method: 'original', bgMethod: 'none',
      sizeKB: Math.round(cp.buf.length / 1024), stats: cp.stats,
      warning: 'background remove হয়নি, original photo দেওয়া হয়েছে নিজে দেখুন' +
        (why ? ' (কারণ: ' + why + ')' : '') + (cp.warning ? ' (' + cp.warning + ')' : '') };
  } catch (e) {
    return { buf: null, method: 'invalid', reason: e.message, warning: 'Photo তৈরি হয়নি: ' + e.message + ' — নিজে তুলুন' };
  }
}
async function cropWithBox(buf, b) {
  const { createCanvas, loadImage } = require('@napi-rs/canvas');
  const img = await loadImage(buf);
  const x0 = Math.max(0, Math.min(img.width - 1, Math.round(b.x * img.width)));
  const y0 = Math.max(0, Math.min(img.height - 1, Math.round(b.y * img.height)));
  const ow = Math.max(0, Math.min(img.width - x0, Math.round(b.w * img.width)));
  const oh = Math.max(0, Math.min(img.height - y0, Math.round(b.h * img.height)));
  // A box landing outside the frame used to draw nothing on a transparent
  // canvas -> solid BLACK JPEG. Refuse it; the caller tries another route.
  if (ow < 40 || oh < 40) throw new Error('crop box too small/outside frame (' + ow + 'x' + oh + ')');
  const o = createCanvas(ow, oh), x = o.getContext('2d');
  x.fillStyle = '#ffffff'; x.fillRect(0, 0, ow, oh);   // alpha -> white, NEVER black
  x.drawImage(img, x0, y0, ow, oh, 0, 0, ow, oh);
  return { buf: o.toBuffer('image/jpeg', 88), mime: 'image/jpeg' };
}
// ---------- V2.76 strong local card detector ----------
// Rajesh's wood-table test: the old localCropCard compared every pixel with
// the four corner colours - on textured wood the whole frame "differs", the
// box became the full frame, validation rejected it, and then that same
// untight box was still used as the "best crop", so the PDF showed the full
// table with a small card. Now two independent local methods run on a
// downscaled copy:
//   (1) card-like projection: per-pixel score for a bright, low-saturation
//       white card (wood is darker and saturated), row/column density
//       projection -> dense rectangle, refined inside the current range;
//   (2) edge-density projection: Sobel edges (text/photo/QR/card outline)
//       projected the same way.
// Each core box is then expanded side-by-side only while the band just
// outside still looks like card interior (white, or the saturated header /
// dark text - not wood), which recovers the orange header the white mask
// misses, and stops at the table. Candidates carry metrics (area, aspect,
// card-like fill inside, coverage of all card-like pixels, wood fraction,
// perimeter edge) and must pass tightness validation; an untight/full-frame
// candidate is never used as a "best crop" unless the photo is already
// card-filled. Works for a landscape card in a portrait photo and for the
// card at any position/scale.
function cardMasks(d, W, H) {
  const cardlike = new Uint8Array(W * H), combined = new Uint8Array(W * H),
    wood = new Uint8Array(W * H), gray = new Float32Array(W * H);
  let cardN = 0;
  for (let p = 0, i = 0; p < W * H; p++, i += 4) {
    const r = d[i], g = d[i + 1], b = d[i + 2];
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
    const lum = 0.299 * r + 0.587 * g + 0.114 * b;
    const sat = mx ? (mx - mn) / mx : 0;
    gray[p] = lum;
    // White/light card body: bright + low saturation. Wood (brown, saturated,
    // darker) and skin/shirt colours score 0.
    const isCard = (lum > 138 && sat < 0.32 && mx - mn < 78) || (lum > 185 && sat < 0.45);
    // Wood-like: brown hue, mid saturation (the orange header is far more
    // saturated, the green strip is green-dominant - neither is wood).
    const isWood = r > b + 24 && r >= g - 6 && g >= b - 12 && sat > 0.2 && sat < 0.68 && lum < 215;
    // Card interior also includes dark text, the photo box and the saturated
    // header/strip - anything that is not wood and not a mid plain tone.
    const interior = isCard || (!isWood && ((lum > 18 && lum < 115) || sat > 0.62 || (lum > 120 && sat < 0.2)));   // near-black table is not card interior
    cardlike[p] = isCard ? 1 : 0;
    wood[p] = isWood ? 1 : 0;
    combined[p] = interior ? 1 : 0;
    if (isCard) cardN++;
  }
  const edge = new Uint8Array(W * H);
  let edgeN = 0;
  for (let y = 1; y < H - 1; y++) for (let x = 1; x < W - 1; x++) {
    const p = y * W + x;
    const gx = -gray[p - W - 1] - 2 * gray[p - 1] - gray[p + W - 1]
               + gray[p - W + 1] + 2 * gray[p + 1] + gray[p + W + 1];
    const gy = -gray[p - W - 1] - 2 * gray[p - W] - gray[p - W + 1]
               + gray[p + W - 1] + 2 * gray[p + W] + gray[p + W + 1];
    if (Math.abs(gx) + Math.abs(gy) > 150) { edge[p] = 1; edgeN++; }
  }
  return { cardlike, combined, wood, edge, cardFill: cardN / (W * H), edgeFrac: edgeN / (W * H) };
}
function maskDensity(mask, W, x0, x1, y0, y1) {
  let n = 0, hit = 0;
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) { n++; if (mask[y * W + x]) hit++; }
  return n ? hit / n : 0;
}
// Longest run above thresh that contains the peak (small gaps allowed).
function projectionRun(dens, thresh) {
  let peak = 0, peakV = -1;
  for (let i = 0; i < dens.length; i++) if (dens[i] > peakV) { peakV = dens[i]; peak = i; }
  if (peakV <= 0) return null;
  const gapMax = Math.max(2, Math.round(dens.length * 0.02));
  let lo = peak, gap = 0;
  while (lo > 0) { if (dens[lo - 1] >= thresh) { lo--; gap = 0; } else if (++gap <= gapMax) lo--; else break; }
  lo += gap;
  let hi = peak; gap = 0;
  while (hi < dens.length - 1) { if (dens[hi + 1] >= thresh) { hi++; gap = 0; } else if (++gap <= gapMax) hi++; else break; }
  hi -= gap;
  return { lo, hi, peak, peakV };
}
function projectionBox(mask, W, H, minThresh, refineFactor, initialFactor) {
  // Smooth a density profile (moving average) so blank bands inside the card
  // do not break the run - edge density dips between text lines.
  const smooth = (dens) => {
    const win = Math.max(3, Math.round(dens.length * 0.04)), out = new Float32Array(dens.length);
    let sum = 0;
    for (let i = 0; i < dens.length + win; i++) {
      if (i < dens.length) sum += dens[i];
      if (i - win >= 0) sum -= dens[i - win];
      const idx = i - Math.floor(win / 2);
      if (idx >= 0 && idx < dens.length) out[idx] = sum / win;
    }
    return out;
  };
  const rowD0 = new Float32Array(H), colD0 = new Float32Array(W);
  for (let y = 0; y < H; y++) { let s = 0; for (let x = 0; x < W; x++) s += mask[y * W + x]; rowD0[y] = s / W; }
  for (let x = 0; x < W; x++) { let s = 0; for (let y = 0; y < H; y++) s += mask[y * W + x]; colD0[x] = s / H; }
  const rowD = smooth(rowD0), colD = smooth(colD0);
  const rPeak = Math.max(...rowD), cPeak = Math.max(...colD);
  if (rPeak < minThresh || cPeak < minThresh) return null;
  let yr = projectionRun(rowD, Math.max(minThresh, rPeak * (initialFactor || 0.35)));
  let xr = projectionRun(colD, Math.max(minThresh, cPeak * (initialFactor || 0.35)));
  if (!yr || !xr) return null;
  let box = { x0: xr.lo, x1: xr.hi, y0: yr.lo, y1: yr.hi };
  // Refine: density inside the current perpendicular range only, so a card
  // occupying part of the frame still gives a sharp row/column profile.
  for (let iter = 0; iter < 4; iter++) {
    const bw = box.x1 - box.x0 + 1, bh = box.y1 - box.y0 + 1;
    if (bw < 20 || bh < 14) return null;
    const rd0 = new Float32Array(H), cd0 = new Float32Array(W);
    for (let y = 0; y < H; y++) { let s = 0; for (let x = box.x0; x <= box.x1; x++) s += mask[y * W + x]; rd0[y] = s / bw; }
    for (let x = 0; x < W; x++) { let s = 0; for (let y = box.y0; y <= box.y1; y++) s += mask[y * W + x]; cd0[x] = s / bh; }
    const rd = smooth(rd0), cd = smooth(cd0);
    const rp = Math.max(...rd), cp = Math.max(...cd);
    const nyr = projectionRun(rd, Math.max(minThresh, rp * (refineFactor || 0.42)));
    const nxr = projectionRun(cd, Math.max(minThresh, cp * (refineFactor || 0.42)));
    if (!nyr || !nxr) return null;
    const next = { x0: nxr.lo, x1: nxr.hi, y0: nyr.lo, y1: nyr.hi };
    // Refinement must not collapse onto the densest sub-region (edge outline
    // / one text block): keep the wider box instead.
    if (next.x1 - next.x0 + 1 < bw * 0.55 || next.y1 - next.y0 + 1 < bh * 0.55) break;
    const same = next.x0 === box.x0 && next.x1 === box.x1 && next.y0 === box.y0 && next.y1 === box.y1;
    box = next;
    if (same) break;
  }
  return box;
}
// Expand a core box over card interior (header/text/white) until the band
// outside looks like table; trim sides that are clearly not card. Aspect and
// area guards stop a white table from swallowing the whole frame.
function expandBoxToCard(box, masks, W, H) {
  let { x0, x1, y0, y1 } = box;
  const aspect = () => (x1 - x0 + 1) / (y1 - y0 + 1);
  const stepX = Math.max(2, Math.round(W * 0.012)), stepY = Math.max(2, Math.round(H * 0.012));
  const maxGrowX = (x1 - x0 + 1) * 0.5, maxGrowY = (y1 - y0 + 1) * 0.6;
  let grewX = 0, grewY = 0;
  for (let iter = 0; iter < 80; iter++) {
    const sides = [];
    const band = (side, bx0, bx1, by0, by1) => {
      const dens = maskDensity(masks.combined, W, bx0, bx1, by0, by1);
      // Plain white band (white table) with a card-like aspect already:
      // expanding there only swallows table - the card edge is here.
      const plainWhite = maskDensity(masks.cardlike, W, bx0, bx1, by0, by1) > 0.9 &&
        maskDensity(masks.edge, W, bx0, bx1, by0, by1) < 0.01;
      const aspNow = (x1 - x0 + 1) / (y1 - y0 + 1);
      if (plainWhite && aspNow >= 1.3 && aspNow <= 1.85) return;
      sides.push([side, dens]);
    };
    if (y0 > 0 && grewY < maxGrowY) band('top', x0, x1, Math.max(0, y0 - stepY), y0 - 1);
    if (y1 < H - 1 && grewY < maxGrowY) band('bottom', x0, x1, y1 + 1, Math.min(H - 1, y1 + stepY));
    if (x0 > 0 && grewX < maxGrowX) band('left', Math.max(0, x0 - stepX), x0 - 1, y0, y1);
    if (x1 < W - 1 && grewX < maxGrowX) band('right', x1 + 1, Math.min(W - 1, x1 + stepX), y0, y1);
    sides.sort((a, b) => b[1] - a[1]);
    let moved = false;
    for (const [side, dens] of sides) {
      if (dens < 0.38) continue;
      const nx0 = side === 'left' ? Math.max(0, x0 - stepX) : x0;
      const nx1 = side === 'right' ? Math.min(W - 1, x1 + stepX) : x1;
      const ny0 = side === 'top' ? Math.max(0, y0 - stepY) : y0;
      const ny1 = side === 'bottom' ? Math.min(H - 1, y1 + stepY) : y1;
      const nAsp = (nx1 - nx0 + 1) / (ny1 - ny0 + 1);
      const nArea = ((nx1 - nx0 + 1) * (ny1 - ny0 + 1)) / (W * H);
      const curAsp = (x1 - x0 + 1) / (y1 - y0 + 1);
      const improves = Math.abs(nAsp - 1.586) < Math.abs(curAsp - 1.586);
      if (((nAsp > 2.05 || nAsp < 1.02) && !improves) || nArea > 0.9) continue;
      if (side === 'left' || side === 'right') grewX += stepX; else grewY += stepY;
      x0 = nx0; x1 = nx1; y0 = ny0; y1 = ny1; moved = true;
      break;   // one side per round, densest first
    }
    if (!moved) break;
  }
  // Trim an edge band that is clearly table (combined density near zero).
  for (let iter = 0; iter < 40; iter++) {
    let moved = false;
    if (y1 - y0 > H * 0.12 && maskDensity(masks.combined, W, x0, x1, y0, Math.min(y1, y0 + stepY - 1)) < 0.1) { y0 += stepY; moved = true; }
    else if (y1 - y0 > H * 0.12 && maskDensity(masks.combined, W, x0, x1, Math.max(y0, y1 - stepY + 1), y1) < 0.1) { y1 -= stepY; moved = true; }
    else if (x1 - x0 > W * 0.18 && maskDensity(masks.combined, W, x0, Math.min(x1, x0 + stepX - 1), y0, y1) < 0.1) { x0 += stepX; moved = true; }
    else if (x1 - x0 > W * 0.18 && maskDensity(masks.combined, W, Math.max(x0, x1 - stepX + 1), x1, y0, y1) < 0.1) { x1 -= stepX; moved = true; }
    if (!moved) break;
  }
  void aspect;
  return { x0, x1, y0, y1 };
}
function boxMetrics(box, masks, W, H) {
  const bw = box.x1 - box.x0 + 1, bh = box.y1 - box.y0 + 1;
  let cardIn = 0, woodIn = 0, edgeIn = 0;
  for (let y = box.y0; y <= box.y1; y++) for (let x = box.x0; x <= box.x1; x++) {
    const p = y * W + x;
    if (masks.cardlike[p]) cardIn++;
    if (masks.wood[p]) woodIn++;
    if (masks.edge[p]) edgeIn++;
  }
  const totalCard = masks.cardFill * W * H;
  // Perimeter edge: a real card outline on a plain/white table lights up the
  // box border; an inner text block does not.
  let perN = 0, perEdge = 0;
  const band = 2;
  for (let y = Math.max(0, box.y0 - band); y <= Math.min(H - 1, box.y1 + band); y++)
    for (let x = Math.max(0, box.x0 - band); x <= Math.min(W - 1, box.x1 + band); x++) {
      const onPer = x < box.x0 + band || x > box.x1 - band || y < box.y0 + band || y > box.y1 - band;
      if (!onPer) continue;
      perN++; if (masks.edge[y * W + x]) perEdge++;
    }
  const r2 = (v) => Math.round(v * 100) / 100;
  return { area: r2((bw * bh) / (W * H)), aspect: r2(bw / bh),
    fillInBox: r2(cardIn / (bw * bh)), coverage: totalCard ? r2(cardIn / totalCard) : 0,
    woodInBox: r2(woodIn / (bw * bh)), edgeInBox: r2(edgeIn / (bw * bh)),
    perimeterEdge: perN ? r2(perEdge / perN) : 0 };
}
// Decode + downscale once; returns frame info and scored local candidates
// (bbox fractions + metrics, best first). Candidate acceptance is decided
// here; cropCard still re-validates tightness + pixels before using one.
async function analyzeCardFrame(buf) {
  const { createCanvas, loadImage } = require('@napi-rs/canvas');
  const img = await loadImage(buf);
  if (!img.width || !img.height) return null;
  const k = Math.min(1, 640 / Math.max(img.width, img.height));
  const W = Math.max(8, Math.round(img.width * k)), H = Math.max(8, Math.round(img.height * k));
  const c = createCanvas(W, H), x = c.getContext('2d');
  x.fillStyle = '#ffffff'; x.fillRect(0, 0, W, H); x.drawImage(img, 0, 0, W, H);   // alpha -> white
  const masks = cardMasks(x.getImageData(0, 0, W, H).data, W, H);
  const frameAspect = img.width / img.height;
  // Real card detail: text/photo edges + a non-white interior share. A solid
  // pale wall has neither, so it can never pass as an already-tight card.
  const frameDetailOk = masks.edgeFrac > 0.004 && masks.cardFill < 0.97;
  const candidates = [];
  const consider = (method, core) => {
    if (!core) return;
    const grown = expandBoxToCard(core, masks, W, H);
    // Small pad so the card border itself is inside the crop.
    const padX = Math.round(W * 0.006), padY = Math.round(H * 0.006);
    const box = { x0: Math.max(0, grown.x0 - padX), x1: Math.min(W - 1, grown.x1 + padX),
      y0: Math.max(0, grown.y0 - padY), y1: Math.min(H - 1, grown.y1 + padY) };
    const m = boxMetrics(box, masks, W, H);
    const bbox = { x: box.x0 / W, y: box.y0 / H, w: (box.x1 - box.x0 + 1) / W, h: (box.y1 - box.y0 + 1) / H };
    const v = validateCropBox(bbox, { cardFill: masks.cardFill, frameDetailOk, frameAspect });
    let ok = v.ok && m.aspect >= 1.15 && m.aspect <= 2.0 && m.woodInBox <= 0.4;
    if (method === 'cardlike') ok = ok && m.fillInBox >= 0.34 && m.coverage >= 0.68;
    else ok = ok && m.fillInBox >= 0.28 &&
      (m.coverage >= 0.6 || m.perimeterEdge >= 0.3 || masks.cardFill <= 0.5 ||
       // White card on a white/plain table: card-like coverage is meaningless
       // (the table is card-like too), but a dense-edge tight rectangle on an
       // otherwise plain frame is the card.
       (m.edgeInBox >= 0.1 && m.area <= 0.6 && masks.edgeFrac < 0.07));
    // Score: tight + card-aspect + filled + covering, wood penalised.
    const score = (ok ? 100 : 0) + m.coverage * 30 + m.fillInBox * 25 + m.perimeterEdge * 10
      - Math.abs(m.aspect - 1.586) * 18 - m.woodInBox * 35 - m.area * 45;   // tighter beats full-frame
    candidates.push({ method, bbox, metrics: m, ok, score: Math.round(score * 10) / 10,
      rejectReason: ok ? '' : (v.ok ? 'local metrics fail ' + JSON.stringify(m) : v.reason) });
  };
  consider('cardlike', projectionBox(masks.cardlike, W, H, 0.05));
  // Edge-density: smooth the binary edge mask (9x9 mean via integral image)
  // so text/photo/QR regions project as a dense block instead of single
  // outline rows collapsing the refinement.
  const edgeDensity = (() => {
    const integ = new Float64Array((W + 1) * (H + 1));
    for (let y = 0; y < H; y++) { let rowSum = 0;
      for (let x = 0; x < W; x++) { rowSum += masks.edge[y * W + x]; integ[(y + 1) * (W + 1) + x + 1] = integ[y * (W + 1) + x + 1] + rowSum; } }
    const out = new Float32Array(W * H), R = 4;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const x0 = Math.max(0, x - R), x1 = Math.min(W - 1, x + R), y0 = Math.max(0, y - R), y1 = Math.min(H - 1, y + R);
      const s = integ[(y1 + 1) * (W + 1) + x1 + 1] - integ[y0 * (W + 1) + x1 + 1]
              - integ[(y1 + 1) * (W + 1) + x0] + integ[y0 * (W + 1) + x0];
      out[y * W + x] = s / ((x1 - x0 + 1) * (y1 - y0 + 1));
    }
    return out;
  })();
  consider('edge', projectionBox(edgeDensity, W, H, 0.008, 0.15, 0.12));
  // Already-tight photo: card-like pixels fill the frame with real detail.
  if (masks.cardFill > 0.7 && frameDetailOk) {
    const bbox = { x: 0, y: 0, w: 1, h: 1 };
    const m = boxMetrics({ x0: 0, x1: W - 1, y0: 0, y1: H - 1 }, masks, W, H);
    const v = validateCropBox(bbox, { cardFill: masks.cardFill, frameDetailOk, frameAspect });
    if (v.ok && m.aspect >= 1.1 && m.aspect <= 2.1)
      candidates.push({ method: 'already-tight', bbox, metrics: m, ok: true, score: 40, rejectReason: '' });
  }
  candidates.sort((a, b) => b.score - a.score);
  return { width: img.width, height: img.height, frameAspect,
    cardFill: Math.round(masks.cardFill * 1000) / 1000,
    edgeFrac: Math.round(masks.edgeFrac * 1000) / 1000, frameDetailOk, candidates };
}
// Local (no-AI) card crop candidates, best first: [{buf,mime,bbox,method,
// metrics}]. Only tight, validated candidates are returned.
async function localCropCandidates(buf, mime) {
  try {
    const frame = await analyzeCardFrame(buf);
    if (!frame) return [];
    const out = [];
    for (const cand of frame.candidates) {
      if (!cand.ok) continue;
      try {
        const cropped = await cropWithBox(buf, cand.bbox);
        out.push({ ...cropped, bbox: cand.bbox, method: cand.method, metrics: cand.metrics, cardFill: frame.cardFill });
      } catch {}
    }
    return out;
  } catch { return []; }
}
// Local (no-AI) card crop. Returns {buf,mime,bbox,method,metrics} or null
// when no tight card rectangle is found.
async function localCropCard(buf, mime) {
  const cands = await localCropCandidates(buf, mime);
  return cands.length ? cands[0] : null;
}
// V2.76 crop order: Gemini tight -> local card-like -> local edge -> Gemini
// retry (second model, stricter prompt) -> flagged original full frame.
// Every candidate is tightness-validated (area <=0.85 unless the photo is
// already card-filled) and pixel-checked (black/blank rejected). An untight
// near-full-frame box is NEVER used as a "best crop" - that is how the full
// wood table reached the PDF. Aspect 1.2-1.9 preferred (flagged outside).
async function cropCard(buf, mime, opts) {
  opts = opts || {};
  const label = opts.label || opts.path || 'card';
  const geminiKey = geminiKeyFor(opts);   // V2.81: '' in Local only, explicit '' respected
  const fetchImpl = opts.fetchImpl || fetch;
  const origChk = await checkImage(buf, label + ' original');
  if (!origChk.ok)
    return { buf: null, mime: null, bbox: null, source: 'invalid-original', flagged: true, invalid: true,
      reason: 'original ছবিটাই ঠিক নয়: ' + origChk.reason, stats: origChk.stats };
  let frame = null;
  try { frame = await analyzeCardFrame(buf); } catch { frame = null; }
  const frameInfo = frame ? { cardFill: frame.cardFill, frameDetailOk: frame.frameDetailOk, frameAspect: frame.frameAspect } : {};
  if (frame) log('📜 crop ' + label + ' frame card-like fill=' + Math.round(frame.cardFill * 100) +
    '% local candidates=' + frame.candidates.map((c) => c.method + (c.ok ? ':ok' : ':no') +
      ' area=' + c.metrics.area + ' aspect=' + c.metrics.aspect + ' fill=' + c.metrics.fillInBox +
      ' cov=' + c.metrics.coverage + ' wood=' + c.metrics.woodInBox).join(' | '));
  const tryCandidate = async (cand, hardAspect) => {
    if (!cand || !cand.buf) return null;
    const v = validateCropBox(cand.bbox, frameInfo);
    if (!v.ok) {
      log('⚠️ crop ' + label + ' [' + cand.source + '] REJECTED tightness: ' + v.reason + ' - অন্য route চেষ্টা হবে');
      return null;
    }
    const chk = await checkImage(cand.buf, label + ' crop[' + cand.source + ']');
    cand.stats = chk.stats;
    if (!chk.ok) {
      log('⚠️ crop ' + label + ' [' + cand.source + '] REJECTED pixel-check: ' + chk.reason + ' - অন্য route চেষ্টা হবে');
      return null;
    }
    const asp = chk.stats.aspect;
    cand.aspectFlag = asp < 1.2 || asp > 1.9;
    if (hardAspect && (asp < 0.9 || asp > 2.4)) {
      log('⚠️ crop ' + label + ' [' + cand.source + '] REJECTED aspect ' + asp + ' (card-এর মতো নয়) - অন্য route চেষ্টা হবে');
      return null;
    }
    return cand;
  };
  const finish = (cand, flagged, reason) => ({ ...cand, flagged: !!flagged || !!cand.aspectFlag,
    reason: [reason || '', cand.aspectFlag ? 'crop-এর আকার card-এর মতো নয় (aspect ' + (cand.stats && cand.stats.aspect) + ') — PDF দেখে নিন' : '']
      .filter(Boolean).join('; ') });
  const reasons = [];
  const geminiBox = async (mdl, prompt, source) => {
    const small = await shrinkImage(buf, mime, 1024, 80);   // downscale before bbox call
    const r = await fetchImpl('https://generativelanguage.googleapis.com/v1beta/models/' + encodeURIComponent(mdl) + ':generateContent', {
      method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
      body: JSON.stringify({ contents: [{ role: 'user', parts: [
        { text: prompt },
        { inlineData: { mimeType: small.mime, data: small.buf.toString('base64') } }] }],
        generationConfig: { maxOutputTokens: 100, responseMimeType: 'application/json' } }),
      signal: AbortSignal.timeout(45000) });
    if (!r.ok) throw new Error('Gemini HTTP ' + r.status);
    const j = await r.json();
    const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
    const b = parseOcrJson(ans);
    const v = validateCropBox(b, frameInfo);
    log('📜 crop ' + label + ' ' + source + '[' + mdl + '] bbox=' + JSON.stringify(b) + (v.ok ? '' : ' REJECTED: ' + v.reason));
    if (!v.ok) { reasons.push(source + ': ' + v.reason); return null; }
    try {
      const cand = await tryCandidate({ ...(await cropWithBox(buf, b)), bbox: b, source }, true);
      if (!cand) reasons.push(source + ': crop pixel-check/aspect fail');
      return cand;
    } catch (e) {
      reasons.push(source + ': ' + e.message);
      log('⚠️ crop ' + label + ' [' + source + '] ' + e.message + ' - অন্য route চেষ্টা হবে');
      return null;
    }
  };
  const models = geminiKey
    ? [...new Set([opts.model || CFG.geminiModel, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest'].filter(Boolean))]
    : [];
  let answeredModel = '';
  if (geminiKey) {
    for (const mdl of models) {
      try {
        const cand = await geminiBox(mdl,
          'Find the ID card rectangle in this photo. The card may be small on a table or other background - ' +
          'the box must be tight around the card edges ONLY, excluding table/background. Reply ONLY JSON ' +
          '{"x":0,"y":0,"w":0,"h":0} as fractions 0-1 of image width/height. If no card, {"x":0,"y":0,"w":0,"h":0}.',
          'gemini');
        answeredModel = mdl;
        if (cand) return finish(cand, false, '');
        break;   // an answered box: try local routes, then the stricter retry
      } catch (e) { reasons.push('gemini[' + mdl + ']: ' + e.message); log('⚠️ Gemini crop failed [' + mdl + '] ' + label + ': ' + e.message); }
    }
  }
  // Both local methods (card-like projection, then edge-density projection).
  if (frame) {
    for (const lc of frame.candidates) {
      if (!lc.ok) { reasons.push('local-' + lc.method + ': ' + lc.rejectReason); continue; }
      let cand = null;
      try {
        cand = await tryCandidate({ ...(await cropWithBox(buf, lc.bbox)), bbox: lc.bbox,
          source: 'local', method: lc.method, metrics: lc.metrics }, true);
      } catch (e) { reasons.push('local-' + lc.method + ': ' + e.message); }
      if (cand) {
        log('📜 crop ' + label + ' local-' + lc.method + ' bbox=' + JSON.stringify(lc.bbox) + ' metrics=' + JSON.stringify(lc.metrics));
        return finish(cand, false, '');
      }
      reasons.push('local-' + lc.method + ': pixel-check/aspect fail');
    }
  } else reasons.push('local: frame analysis failed');
  // Gemini retry: a second model with a stricter prompt, only after the
  // first Gemini box and both local methods have failed.
  if (geminiKey) {
    const retryModel = models.find((m) => m !== answeredModel) || models[0];
    try {
      const cand = await geminiBox(retryModel,
        'RETRY - the previous attempt failed to find a tight card box. Look again carefully: there is an ID card ' +
        'somewhere in this photo, possibly small, on a table/background that must be EXCLUDED. Return the tight ' +
        'rectangle around the card edges only - do NOT return the whole photo or the table. The card is landscape ' +
        '(wider than tall, aspect about 1.59) even if the photo is portrait. Reply ONLY JSON ' +
        '{"x":0,"y":0,"w":0,"h":0} as fractions 0-1 of image width/height.',
        'gemini-retry');
      if (cand) return finish(cand, false, '');
    } catch (e) { reasons.push('gemini-retry[' + retryModel + ']: ' + e.message); log('⚠️ Gemini crop retry failed [' + retryModel + '] ' + label + ': ' + e.message); }
  }
  // Flagged fallback ONLY now: the original full frame, white-flattened and
  // pixel-checked, with a truthful warning. Never an untight "best crop",
  // never black/blank. If even the original is bad, buf=null/invalid.
  const why = [...new Set(reasons)].join('; ').slice(0, 300) || 'no tight crop found';
  try {
    const full = await encodeJpeg(buf, 1600, 88, false);
    const cand = await tryCandidate({ buf: full.buf, mime: 'image/jpeg', bbox: { x: 0, y: 0, w: 1, h: 1 }, source: 'original' }, false);
    // tryCandidate rejects the full frame on tightness unless already-tight;
    // for the flagged fallback that rejection is expected - use the checked
    // original directly, clearly flagged.
    const fallback = cand || (await (async () => {
      const chk = await checkImage(full.buf, label + ' crop[original-flagged]');
      return chk.ok ? { buf: full.buf, mime: 'image/jpeg', bbox: { x: 0, y: 0, w: 1, h: 1 }, source: 'original', stats: chk.stats } : null;
    })());
    if (fallback) {
      log('⚠️ crop ' + label + ' FLAGGED - tight crop পাওয়া যায়নি (' + why + '), পুরো original ছবি ব্যবহার হয়েছে, owner must check PDF');
      return finish(fallback, true, 'Aadhaar crop tight হয়নি — পুরো original ছবি PDF-এ দেওয়া হয়েছে, দেখে নিন (কারণ: ' + why + ')');
    }
  } catch (e) { log('⚠️ crop ' + label + ' original fallback failed: ' + e.message); }
  return { buf: null, mime: null, bbox: null, source: 'invalid', flagged: true, invalid: true,
    reason: 'কোনো route-এই ঠিক ছবি পাওয়া যায়নি (black/blank বাদ দেওয়া হয়েছে; ' + why + ')', stats: origChk.stats };
}
// Exactly front+back (gate-checked by the caller) -> ONE A4 PDF, front top,
// back bottom, hard-verified under 2 MB. Returns {buf, crops, flagged,
// warnings} or null (opts.onInvalid(reason) fires for the owner alert).
// Never slices a longer list down to the first two. V2.75: a side whose
// every route is black/blank makes the whole combine null - no PDF with a
// black slot is ever produced or claimed; each embedded image is
// pixel-checked again after shrinking.
async function combineAadhaarPdf(images, opts) {
  opts = opts || {};
  const imgs = (images || []).filter((i) => i && i.buf && i.buf.length);
  if (imgs.length !== 2) { log('⚠️ Aadhaar PDF combine refused: need exactly front+back, got ' + imgs.length + ' image(s)'); return null; }
  const labels = opts.labels || ['front', 'back'];
  const invalid = (reason) => {
    log('⚠️ Aadhaar PDF combine refused: ' + reason);
    if (opts.onInvalid) { try { opts.onInvalid(reason); } catch {} }
    return null;
  };
  const cropped = [];
  for (let i = 0; i < 2; i++) {
    const c = await cropCard(imgs[i].buf, imgs[i].mime, { ...opts, label: (imgs[i].path || imgs[i].name || labels[i]) + ' (' + labels[i] + ')' });
    if (!c || !c.buf || c.invalid)
      return invalid(labels[i] + ' ছবি ঠিক পাওয়া যায়নি: ' + ((c && c.reason) || 'unknown') + ' — PDF তৈরি হয়নি, নিজে upload করুন');
    cropped.push(c);
  }
  const { PDFDocument } = require('pdf-lib');
  for (const [dim, q] of [[1600,82],[1400,78],[1200,72],[1000,66],[850,60],[700,54],[600,48],[500,42]]) {
    const pdf = await PDFDocument.create();
    const [pw, ph] = [595.28, 841.89];   // A4 portrait, points
    const page = pdf.addPage([pw, ph]);
    // V2.81 (Rajesh 2026-12-26): each cropped side at ACTUAL PVC card size
    // 85.6 x 54 mm on the A4 page - not stretched, not full-page. Image is
    // fitted inside that box keeping its own aspect (never distorted).
    const MM = 72 / 25.4, cardW = 85.6 * MM, cardH = 54 * MM;
    const slotX = (pw - cardW) / 2, gap = 18 * MM;
    const topY = ph - 30 * MM - cardH;                    // front, upper
    const slots = [[slotX, topY, cardW, cardH],
                   [slotX, topY - gap - cardH, cardW, cardH]];   // back below
    var placements = [];
    for (let i = 0; i < 2; i++) {
      let sh = await shrinkImage(cropped[i].buf, cropped[i].mime, dim, q);
      let chk = await checkImage(sh.buf, labels[i] + ' pdf-embed');
      if (!chk.ok) {   // shrink produced black/blank: re-encode the checked crop directly
        try { const f = await encodeJpeg(cropped[i].buf, dim, q, false); sh = { buf: f.buf, mime: f.mime }; chk = await checkImage(sh.buf, labels[i] + ' pdf-embed retry'); } catch {}
      }
      if (!chk.ok) return invalid(labels[i] + ' PDF-এ বসানোর ছবি blank/black: ' + chk.reason + ' — PDF তৈরি হয়নি, নিজে upload করুন');
      const img = /png/i.test(sh.mime) ? await pdf.embedPng(sh.buf) : await pdf.embedJpg(sh.buf);
      const [x, y, w, h] = slots[i];
      const k = Math.min(w / img.width, h / img.height);
      let dw = img.width * k, dh = img.height * k;
      // crop already card-aspect (within 6%): place at EXACT PVC size
      const asp = img.width / img.height;
      if (asp > 1.49 && asp < 1.69) { dw = w; dh = h; }
      const dx = x + (w - dw) / 2, dy = y + (h - dh) / 2;
      page.drawImage(img, { x: dx, y: dy, width: dw, height: dh });
      placements.push({ label: labels[i], x: dx, y: dy, widthPt: dw, heightPt: dh,
        widthMm: Math.round(dw / MM * 10) / 10, heightMm: Math.round(dh / MM * 10) / 10,
        slotWidthMm: 85.6, slotHeightMm: 54 });
    }
    const out = Buffer.from(await pdf.save());
    if (out.length < 2 * 1024 * 1024 && out.slice(0, 4).toString() === '%PDF')
      return { buf: out, pageSizePt: [pw, ph], placements,
        crops: cropped.map((c) => ({ bbox: c.bbox, source: c.source, flagged: !!c.flagged, reason: c.reason || '', stats: c.stats || null })),
        flagged: cropped.some((c) => c.flagged),
        warnings: cropped.filter((c) => c.flagged && c.reason).map((c) => c.reason) };
  }
  return invalid('Aadhaar PDF 2 MB-এর নিচে আসেনি — নিজে upload করুন');
}

// ---------- V2.79 local OCR fallback (Gemini primary in Auto mode) ----------
// Rajesh 2026-12-26: OCR mode setting Auto / Gemini only / Local only.
// Local engine, nothing leaves the PC: Tesseract if installed on the PC
// (eng+ben when available), else Windows' built-in offline OCR
// (Windows.Media.Ocr via PowerShell, language packs already on the PC).
// No extra download is bundled - the release zip pack list is fixed, and
// Windows OCR is part of Windows 10/11. English card text is enough for
// name/DOB/number/address; Bengali depends on installed language packs.
// V2.81 multi-layout (Rajesh 2026-12-26): Aadhaar comes as PVC card,
// paper letter / e-Aadhaar print, masked Aadhaar, old laminated card -
// name/DOB/address sit in different places on each. Classify by CUES,
// never by position: front cues = DOB/year-of-birth, gender, name label,
// 12-digit (or masked XXXX XXXX 1234) number; back cues = Address label,
// S/O-W/O relation, UIDAI/help/www.uidai.gov.in, PIN with post/dist.
function ocrCues(text) {
  const t = String(text || ''); const low = t.toLowerCase();
  const digits = t.replace(/\D/g, '');
  let front = 0, back = 0;
  if (/date of birth|year of birth|\bdob\b|জন্ম\s*তারিখ|জন্মতারিখ/.test(low)) front += 3;
  if (/\b(male|female)\b|পুরুষ|মহিলা/.test(low)) front += 2;
  if (/\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b/.test(t)) front += 2;
  if (/[xX]{4}[\s-]?[xX]{4}[\s-]?\d{4}/.test(t)) front += 2;          // masked Aadhaar
  if (/\bname\s*[:\-]/i.test(t)) front += 2;
  if (/government of india|unique identification authority/.test(low)) front += 1;
  if (/\baddress\b|ঠিকানা/.test(low)) back += 3;
  if (/\b[sdwc]\s*\/\s*o\b/.test(low)) back += 2;
  if (/uidai|help@uidai|www\.uidai|1947/.test(low)) back += 2;
  if (/\b\d{6}\b/.test(t) && /address|pin|post|dist|village|vill/.test(low)) back += 2;
  if (/download date|issue date|enrolment|enrollment/.test(low)) back += 1;  // e-Aadhaar letter
  return { front, back, letters: t.replace(/[^a-zA-Z\u0980-\u09FF]/g, '').length, digits: digits.length };
}
function classifyOcrText(text) {
  const c = ocrCues(text);
  if (c.front >= 3 && c.front > c.back) return 'front';
  if (c.back >= 3 && c.back >= c.front) return 'back';
  if (c.front >= 2 && c.front > c.back) return 'front';
  if (c.back >= 2 && c.back > c.front) return 'back';
  if (c.letters < 25 && c.digits < 10) return 'photo';
  return 'other';
}
function parseLocalOcrTexts(texts) {
  const roles = (texts || []).map(classifyOcrText);
  const out = { roles, name:'', father:'', mother:'', dob:'', gender:'', address:'', village:'',
    post_office:'', pin:'', district:'', block:'', gram_panchayat:'', aadhaar:'', aadhaar_last4:'', _engine:'local' };
  const all = (texts || []).join('\n');
  const num = /\b(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})\b/.exec(all);
  if (num) { out.aadhaar = num[1] + num[2] + num[3]; out.aadhaar_last4 = num[3]; }
  const dob = /\b(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4})\b/.exec(all);
  if (dob) out.dob = ('0'+dob[1]).slice(-2) + '/' + ('0'+dob[2]).slice(-2) + '/' + dob[3];
  else { const y = /year of birth\D{0,12}(\d{4})/i.exec(all); if (y) out.dob = '01/01/' + y[1]; }
  if (/\bfemale\b|মহিলা/i.test(all)) out.gender = 'Female';
  else if (/\bmale\b|পুরুষ/i.test(all)) out.gender = 'Male';
  const rel = /\b([SDWC])\s*\/\s*O\b[:\s]*([A-Za-z][A-Za-z .]{2,40})/i.exec(all);
  if (rel) { const nm = rel[2].split(/[,:\n]/)[0].trim(); if (/^[SDC]$/i.test(rel[1])) out.father = nm; else out.mother = nm; }
  const pin = /\b(\d{6})\b/.exec(all); if (pin) out.pin = pin[1];
  const po = /(?:p\.?\s*o\.?|post office)[:\s-]*([A-Za-z][A-Za-z .]{2,30})/i.exec(all);
  if (po) out.post_office = po[1].split(/[,:\n]/)[0].trim();
  // Name (V2.81, layout-independent): score every name-like line on the
  // front (and letter) text - explicit "Name:" label wins, then the line
  // just above DOB, then a Title/UPPER-case 2-4 word line that is not a
  // header/label/address line. Works for PVC (name above DOB), paper
  // letter (name in the To/address block), masked and old cards.
  const nameFrom = (txt) => {
    const labelled = /\bname\s*[:\-]\s*([A-Za-z][A-Za-z .]{2,45})/i.exec(txt || '');
    if (labelled) return labelled[1].split(/[,:;\n]/)[0].trim().replace(/\s+/g, ' ');
    const ls = String(txt || '').split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
    const skip = /government|india|unique|identification|aadhaar|authority|भारत|সরকার|date of birth|year of birth|dob|male|female|address|village|post|dist|pin|uidai|download|issue|enrol|signature|qr code|\d{4}/i;
    const nameLike = (x) => /^[A-Za-z][A-Za-z .]{3,45}$/.test(x) && x.split(/\s+/).length >= 2 &&
      x.split(/\s+/).length <= 5 && !skip.test(x);
    const dobAt = ls.findIndex((x) => /date of birth|year of birth|\bdob\b/i.test(x));
    if (dobAt > 0) for (let i = dobAt - 1; i >= Math.max(0, dobAt - 3); i--)
      if (nameLike(ls[i])) return ls[i].replace(/\s+/g, ' ');
    // letter layout: name is the first name-like line, often after "To"
    const toAt = ls.findIndex((x) => /^to\b[:]?$/i.test(x));
    if (toAt >= 0) for (let i = toAt + 1; i < Math.min(ls.length, toAt + 4); i++)
      if (nameLike(ls[i])) return ls[i].replace(/\s+/g, ' ');
    const cands = ls.filter(nameLike);
    // prefer ALL-CAPS or Title Case lines (printed name), earliest first
    const printed = cands.find((x) => x === x.toUpperCase() || /^[A-Z][a-z]+(\s+[A-Z][a-z]+)+$/.test(x));
    return (printed || cands[0] || '').replace(/\s+/g, ' ');
  };
  const frontText = (texts || [])[roles.indexOf('front')] || '';
  out.name = nameFrom(frontText) || nameFrom(all);
  if (out.father && out.name && out.father.toLowerCase() === out.name.toLowerCase()) out.name = nameFrom(frontText.replace(out.father, ''));
  // Village: line after Address label, first comma part, letters only.
  const backText = (texts || [])[roles.indexOf('back')] || '';
  const addrAt = backText.search(/address/i);
  if (addrAt >= 0) {
    const seg = backText.slice(addrAt).split(/\r?\n/).slice(0, 4).join(' ');
    out.address = seg.replace(/address[:\s]*/i, '').slice(0, 140).trim();
    const vm = /(?:village|vill\.?|gram)[:\s-]*([A-Za-z][A-Za-z .]{2,30})/i.exec(seg);
    if (vm) out.village = vm[1].split(/[,:\n]/)[0].trim();
  }
  if (!roles.includes('photo')) {
    const spare = roles.indexOf('other');
    if (spare >= 0 && roles.filter((r) => r === 'other').length === 1) roles[spare] = 'photo';
  }
  return out;
}
// V2.81 Windows OCR fix. v2.79 read NO text on Rajesh's PC. Likely causes,
// all fixed here: (1) TryCreateFromUserProfileLanguages() returns null
// when the profile language has no OCR pack - now en-US/en-IN/bn-IN/hi-IN
// are tried explicitly first (same as the GUI Cyber OCR script);
// (2) the whole photo was OCR'd at 1600px, so a card small on a table had
// unreadably tiny text - now the locally-cropped card is upscaled and
// contrast-stretched first, full frame second; (3) stderr/exit code were
// swallowed - failures now log the real reason (never image content).
const WIN_OCR_PS = [
  'param([Parameter(Mandatory)][string]$Path)',
  "$ErrorActionPreference = 'Stop'",
  '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8',
  '$Path = (Resolve-Path $Path).Path',
  'Add-Type -AssemblyName System.Runtime.WindowsRuntime',
  '$asTask = $null',
  'foreach ($m in [System.WindowsRuntimeSystemExtensions].GetMethods()) { try { $ps = @($m.GetParameters()); if ($m.Name -eq "AsTask" -and $ps.Count -eq 1 -and $ps[0].ParameterType.Name -like "IAsyncOperation*") { $asTask = $m; break } } catch {} }',
  'if (-not $asTask) { [Console]::Error.WriteLine("WINRT_ASYNC_BRIDGE_NOT_FOUND"); exit 4 }',
  'function Await($op, $type) { if (-not $op) { throw "WINRT_NULL_OPERATION" }; $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); if (-not $t) { throw "WINRT_NULL_TASK" }; $t.Wait(-1) | Out-Null; $t.Result }',
  '$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]',
  '$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]',
  '$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]',
  '$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]',
  '$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]',
  '$engine = $null; $langUsed = ""',
  'foreach ($tag in @("en-US","en-IN","bn-IN","hi-IN")) {',
  '  try { $e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag)) } catch { $e = $null }',
  '  if ($e) { $engine = $e; $langUsed = $tag; break }',
  '}',
  'if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); $langUsed = "user-profile" }',
  'if (-not $engine) { [Console]::Error.WriteLine("NO_OCR_LANGUAGE_PACK"); exit 3 }',
  '[Console]::Error.WriteLine("WIN_OCR_LANG=" + $langUsed)',
  '$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])',
  '$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])',
  '$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])',
  '$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])',
  'if (-not $bitmap) { [Console]::Error.WriteLine("WIN_OCR_NULL_BITMAP"); exit 5 }',
  '$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])',
  'if (-not $result) { [Console]::Error.WriteLine("WIN_OCR_NULL_RESULT"); exit 6 }',
  'foreach ($line in @($result.Lines)) { if ($line) { $line.Text } }',
].join('\n');
function runOcrCmd(cmd, args, timeoutMs) {
  return new Promise((resolve) => {
    let out = '', err = '', done = false;
    let child;
    try { child = spawn(cmd, args, { windowsHide: true }); }
    catch (e) { return resolve({ text: null, err: String(e && e.message || e), rc: -1 }); }
    const timer = setTimeout(() => { try { child.kill(); } catch {} }, timeoutMs || 60000);
    child.stdout.on('data', (d) => { out += d; });
    child.stderr.on('data', (d) => { err += d; });
    child.on('error', (e) => { clearTimeout(timer); if (!done) { done = true; resolve({ text: null, err: e.message, rc: -1 }); } });
    child.on('close', (rc) => { clearTimeout(timer); if (!done) { done = true;
      resolve({ text: rc === 0 && out.trim() ? out : null, err: err.trim(), rc }); } });
  });
}
// OCR-friendly variant: grayscale + contrast stretch, target width ~2000px
// (upscale a small card crop, downscale a huge photo). JPEG buffer or null.
async function ocrVariant(buf, targetW) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    const W = Math.max(600, Math.min(2400, targetW || 2000));
    const sc = W / img.width, H = Math.max(200, Math.round(img.height * sc));
    const c = createCanvas(W, H), x = c.getContext('2d');
    x.fillStyle = '#ffffff'; x.fillRect(0, 0, W, H);
    x.drawImage(img, 0, 0, W, H);
    const id = x.getImageData(0, 0, W, H), d = id.data;
    let lo = 255, hi = 0;
    const gray = new Uint8Array(W * H);
    for (let i = 0, k = 0; i < d.length; i += 4, k++) {
      const g = (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) | 0;
      gray[k] = g; if (g < lo) lo = g; if (g > hi) hi = g;
    }
    const span = Math.max(40, hi - lo);
    for (let i = 0, k = 0; i < d.length; i += 4, k++) {
      let g = ((gray[k] - lo) * 255 / span) | 0; if (g < 0) g = 0; if (g > 255) g = 255;
      d[i] = d[i + 1] = d[i + 2] = g; d[i + 3] = 255;
    }
    x.putImageData(id, 0, 0);
    return c.toBuffer('image/jpeg', 90);
  } catch { return null; }
}
async function ocrLocal(images, logFn, opts) {
  opts = opts || {};
  const lg = logFn || log;
  if (!images || !images.length) return {};
  const os = require('os');
  const texts = [];
  let engine = '';
  const psFile = path.join(os.tmpdir(), 'rajesh-win-ocr.ps1');
  if (process.platform === 'win32' && !opts.runner) {
    try { fs.writeFileSync(psFile, '\ufeff' + WIN_OCR_PS, 'utf8'); } catch {}   // BOM like the GUI script
  }
  for (let i = 0; i < images.length; i++) {
    let text = null;
    if (opts.runner) { text = await opts.runner(images[i], i); engine = engine || 'local-stub'; }
    else {
      // Variants, best first: tight card crop upscaled, then full frame.
      const variants = [];
      try {
        const crop = await localCropCard(images[i].buf, images[i].mime).catch(() => null);
        if (crop && crop.buf) { const v = await ocrVariant(crop.buf, 2000); if (v) variants.push({ buf: v, tag: 'card-crop' }); }
      } catch {}
      const full = await ocrVariant(images[i].buf, 2000);
      if (full) variants.push({ buf: full, tag: 'full-frame' });
      if (!variants.length) {
        const small = await shrinkImage(images[i].buf, images[i].mime, 2000, 90);
        variants.push({ buf: small.buf, tag: 'shrunk' });
      }
      const reasons = [];
      for (const variant of variants) {
        if (text && ocrCues(text).letters >= 60) break;   // already readable
        const tmp = path.join(os.tmpdir(), 'rajesh-ocr-' + process.pid + '-' + i + '-' + variant.tag + '.jpg');
        try {
          fs.writeFileSync(tmp, variant.buf);
          // 1) Tesseract if installed on the PC (eng+ben, else eng)
          for (const lang of ['eng+ben', 'eng']) {
            const r = await runOcrCmd('tesseract', [tmp, 'stdout', '-l', lang, '--psm', '6'], 60000);
            if (r.text) { if (!text || r.text.length > text.length) text = r.text; engine = 'tesseract ' + lang; break; }
            if (r.rc !== -1) reasons.push('tesseract ' + lang + ' rc=' + r.rc + (r.err ? ' ' + r.err.slice(-120) : ''));
          }
          // 2) Windows built-in offline OCR
          if ((!text || ocrCues(text).letters < 60) && process.platform === 'win32') {
            const r = await runOcrCmd('powershell',
              ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', psFile, '-Path', tmp], 90000);
            if (r.text) {
              if (!text || r.text.length > text.length) text = r.text;
              const m = /WIN_OCR_LANG=([^\s]+)/.exec(r.err || '');
              engine = 'Windows OCR offline' + (m ? ' (' + m[1] + ')' : '');
            } else {
              reasons.push('Windows OCR rc=' + r.rc + (r.err ? ' ' + r.err.replace(/WIN_OCR_LANG=\S+/, '').trim().slice(-200) : ''));
            }
          }
        } catch (e) { reasons.push(e.message); }
        finally { try { fs.unlinkSync(tmp); } catch {} }
      }
      if (!text) lg('⚠️ Local OCR image ' + (i + 1) + ': no text (' +
        ([...new Set(reasons)].join(' | ').slice(0, 300) || 'engine unavailable') + ')');
    }
    texts.push(text || '');
  }
  if (!texts.some((t) => t.trim())) {
    lg('⚠️ Local OCR: no text read on any image - check the reason lines above (language pack / unreadable photo)');
    return {};
  }
  const data = parseLocalOcrTexts(texts);
  data._texts = texts;   // V2.81 side cues for role resolution; never logged
  data._engine = 'local: ' + (engine || 'local');
  lg('📜 Local OCR [' + data._engine + '] name=' + (data.name ? 'read' : 'EMPTY') +
     ' roles=' + JSON.stringify(data.roles) + ' (****' + (data.aadhaar_last4 || '????') + ')');
  return data;
}
function mergeOcr(primary, fallback) {
  if (!primary || !Object.keys(primary).length) return fallback || {};
  if (!fallback || !Object.keys(fallback).length) return primary;
  const out = { ...primary };
  for (const k of Object.keys(fallback)) {
    if (k === 'roles') continue;
    if (!out[k] && fallback[k]) out[k] = fallback[k];
  }
  const rolesOk = Array.isArray(out.roles) && out.roles.length === (fallback.roles || []).length &&
    ['front','back','photo'].every((r) => out.roles.includes(r));
  if (!rolesOk && Array.isArray(fallback.roles) && fallback.roles.length) out.roles = fallback.roles;
  out._engine = (primary._model ? 'gemini:' + primary._model : primary._engine || 'gemini') +
    ' + local fallback fields';
  return out;
}

// ---------- OCR via Gemini vision (V2.74: ALL images, downscaled, JSON mode,
// retry next model when the name is empty; log model+roles, never full number) ----------
async function ocrAadhaar(geminiKey, model, images, logFn, opts) {
  opts = opts || {};
  const lg = logFn || log;
  if (!images || !images.length) return {};
  // V2.79 OCR mode (Settings): auto = Gemini primary, local fallback when
  // Gemini is unavailable/incomplete; gemini = Gemini only; local = local
  // only, nothing leaves the PC.
  const mode = String(opts.mode || (typeof CFG !== 'undefined' && CFG.ocrMode) || 'auto').toLowerCase();
  if (mode === 'local') { lg('📜 OCR mode: Local only (nothing leaves this PC)'); return ocrLocal(images, lg, opts); }
  if (!geminiKey) {
    if (mode === 'gemini') { lg('⚠️ OCR mode Gemini only but no Gemini key set'); return {}; }
    lg('📜 OCR: no Gemini key - local OCR taking over');
    return ocrLocal(images, lg, opts);
  }
  const fetchImpl = opts.fetchImpl || fetch;
  const parts = [{ text: 'Images sent unsorted by a customer for a West Bengal Gram Panchayat certificate. First classify EACH image in order as "front", "back", "photo" or "other". FRONT = Aadhaar front (PVC card or paper): printed card with a SMALL photo of the person on the card, the holder name printed in English (often with Bengali/Hindi name above it), DOB, 12-digit number, and usually a Government of India header. A PVC front card lying on a table/keyboard is FRONT, never photo, even though a face is visible on it. BACK = Aadhaar back: printed card with address text, large QR code, UIDAI text, NO large face - it may be photographed small on a table/floor, still call it "back", never "photo". PHOTO = passport/person photo ONLY: a LARGE human face filling much of the frame, no card edges, no printed card text, no QR code, no printed address. If you can see a card rectangle, printed name/DOB/number or a Government header, it is NOT photo. A card lying on a table is never a photo. The same portrait may be sent more than once; classify each copy "photo". Then read ONLY the Aadhaar card. The name is the English printed holder name on the FRONT card next to the small photo and above the DOB line - always return it when a front card is visible, never leave name empty in that case. Reply with ONLY a JSON object, no other text: {"roles":["front","back","photo"],"name":"","father":"","mother":"","dob":"DD/MM/YYYY","gender":"Male/Female","address":"","village":"","post_office":"","pin":"","district":"","block":"","gram_panchayat":"","aadhaar":"12 digits","aadhaar_last4":""}. roles length must equal number of images (' + images.length + '). Read DOB exactly as printed DD/MM/YYYY (year-only cards: 01/01/YYYY). Village = village/town from back address. Use English spellings as printed. Empty string when not readable. Never guess.' }];
  { // V2.77 parallel shrink at 768px: classification/OCR stays readable, upload+Gemini faster
    const smalls = await Promise.all(images.map((im) => shrinkImage(im.buf, im.mime, 1024, 82)));
    for (const small of smalls) parts.push({ inlineData: { mimeType: small.mime, data: small.buf.toString('base64') } });
  }
  const models = [...new Set([model, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest', 'gemini-3.8-flash'].filter(Boolean))];
  let best = null;
  for (const mdl of models) {
    try {
      const r = await fetchImpl(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(mdl)}:generateContent`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
        body: JSON.stringify({ contents: [{ role: 'user', parts }],
          generationConfig: { maxOutputTokens: 500, temperature: 0, responseMimeType: 'application/json' } }),
        signal: AbortSignal.timeout(35000),
      });
      if (!r.ok) throw new Error('Gemini HTTP ' + r.status);
      const j = await r.json();
      const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
      const data = parseOcrJson(ans);
      data._model = mdl;
      const rolesOk = Array.isArray(data.roles) && data.roles.length === images.length;
      lg('📜 Aadhaar OCR [' + mdl + '] name=' + (data.name ? 'read' : 'EMPTY') + ' roles=' + JSON.stringify(data.roles || []) + ' (****' + (data.aadhaar_last4 || '????') + ')');
      if (data.name && rolesOk) return data;
      if (!best || (data.name && !best.name) || (rolesOk && !(Array.isArray(best.roles) && best.roles.length === images.length))) best = data;
      lg('⚠️ Aadhaar OCR [' + mdl + '] incomplete (' + (!data.name ? 'name empty' : 'roles mismatch') + ') - trying next model');
    } catch (e) { lg('⚠️ Aadhaar OCR failed [' + mdl + ']: ' + e.message); }
  }
  if (best && best.name && Array.isArray(best.roles) && best.roles.length === images.length) return best;
  // V2.81 focused name recovery: roles came back but name EMPTY (Rajesh
  // 15:53 log, PVC front misread as photo). One small call on the non-back
  // images only, asking just for the printed holder name/DOB/gender.
  if (best && !best.name) {
    try {
      const cand = images.filter((im, i) => !best.roles || best.roles[i] !== 'back');
      const fp = [{ text: 'One of these images is the FRONT of an Indian Aadhaar card (PVC or paper): a printed card with a small photo, holder name in English, DOB and 12-digit number, often on a table. The other may be a passport portrait - ignore it. Read ONLY the front card. Reply ONLY JSON: {"name":"","dob":"DD/MM/YYYY","gender":"Male/Female","aadhaar_last4":""}. Name = English printed holder name next to the small photo, above the DOB line. Never guess.' }];
      for (const im of cand) { const sm = await shrinkImage(im.buf, im.mime, 1280, 85); fp.push({ inlineData: { mimeType: sm.mime, data: sm.buf.toString('base64') } }); }
      const r = await fetchImpl(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(models[0])}:generateContent`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
        body: JSON.stringify({ contents: [{ role: 'user', parts: fp }],
          generationConfig: { maxOutputTokens: 200, temperature: 0, responseMimeType: 'application/json' } }),
        signal: AbortSignal.timeout(35000) });
      if (r.ok) {
        const j = await r.json();
        const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
        const d = parseOcrJson(ans);
        if (d.name) { best.name = d.name; if (!best.dob && d.dob) best.dob = d.dob;
          if (!best.gender && d.gender) best.gender = d.gender;
          if (!best.aadhaar_last4 && d.aadhaar_last4) best.aadhaar_last4 = d.aadhaar_last4;
          lg('📜 Aadhaar OCR focused front retry: name=read'); }
        else lg('⚠️ Aadhaar OCR focused front retry: name still EMPTY');
      } else lg('⚠️ Aadhaar OCR focused front retry: Gemini HTTP ' + r.status);
    } catch (e) { lg('⚠️ Aadhaar OCR focused front retry failed: ' + e.message); }
    if (best.name && Array.isArray(best.roles) && best.roles.length === images.length) return best;
  }
  if (mode === 'gemini') return best || {};
  lg('📜 OCR: Gemini unavailable/incomplete - local OCR taking over');
  const localData = await ocrLocal(images, lg, opts).catch(() => ({}));
  return mergeOcr(best || {}, localData);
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
    try { const WS = (typeof WebSocket !== 'undefined') ? WebSocket : require('ws'); ws = new WS(wsUrl); } catch { return finish(null); }
    const timer = setTimeout(() => { try { ws.close(); } catch {} finish(null); }, 8000);
    ws.onopen = () => ws.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression, returnByValue: true } }));
    ws.onmessage = (ev) => {
      try {
        const j = JSON.parse(String(ev.data));
        if (j.id === 1) { clearTimeout(timer); try { ws.close(); } catch {} finish(j.result && j.result.result ? j.result.result.value : null); }
      } catch {}
    };
    ws.onerror = () => { clearTimeout(timer); finish(null); };
  });
}

function cdpCall(wsUrl,customer){return new Promise(res=>{let done=false;const fin=v=>{if(!done){done=true;res(v);}};let ws;try{const WS=(typeof WebSocket!=='undefined')?WebSocket:require('ws');ws=new WS(wsUrl);}catch{return fin(null);}
 const tm=setTimeout(()=>{try{ws.close();}catch{}fin(null);},8000);let id=0;const pending={};
 const send=(m,pr)=>new Promise(r=>{pending[++id]=r;ws.send(JSON.stringify({id,method:m,params:pr}));});
 ws.onopen=async()=>{try{const doc=await send('DOM.getDocument',{depth:-1});const rootId=doc&&doc.result&&doc.result.root&&doc.result.root.nodeId;
  let doneUp=0;
  for(const kind of ['pdf','photo']){const file=kind==='pdf'?customer._pdf:customer._photo; if(!file)continue;
   let q=await send('DOM.querySelectorAll',{nodeId:rootId,selector:'input[type=file][data-rajesh-kind="'+kind+'"]'});
   let nodes=(q&&q.result&&q.result.nodeIds)||[];
   if(!nodes.length){ // fallback: untagged inputs, decide by accept attribute
    q=await send('DOM.querySelectorAll',{nodeId:rootId,selector:'input[type=file]'});const all=(q&&q.result&&q.result.nodeIds)||[];nodes=[];
    for(const nid of all){const desc=await send('DOM.describeNode',{nodeId:nid});const attrs=((desc&&desc.result&&desc.result.node&&desc.result.node.attributes)||[]).join(' ');
     const isPdf=/pdf/i.test(attrs); if((kind==='pdf')===isPdf)nodes.push(nid);}}
   if(kind==='pdf')nodes=nodes.slice(0,2); // V2.78: Supporting Document 3 upload stays blank
   const seenKey=kind==='pdf'?'_upPdf':'_upPhoto';
   if(nodes.length>(customer[seenKey]||0)){for(const nid of nodes)await send('DOM.setFileInputFiles',{nodeId:nid,files:[file]});
    customer[seenKey]=nodes.length;doneUp+=nodes.length;}}
  clearTimeout(tm);try{ws.close();}catch{}fin(doneUp);}catch{fin(null);}};
 ws.onmessage=ev=>{try{const j=JSON.parse(String(ev.data));if(pending[j.id]){pending[j.id](j);delete pending[j.id];}}catch{}};
 ws.onerror=()=>fin(null);});}
async function cdpUpload(wsUrl,customer){ const n=await cdpCall(wsUrl,customer);
 if(n)log('📜 Portal upload: '+n+' file field(s) set (photo <100KB, Aadhaar PDF <2MB)'); return n||0; }
// Opens the portal and keeps autofilling (login/service/form pages included).
// V2.74 truthfulness: events via onEvent - 'opened' (browser spawned),
// 'cdp-ok' (portal target seen + eval answered), 'form-detected',
// 'form-filled' {filled,total} ONLY when the form is detected and fields were
// actually filled, 'otp', 'tracking', 'failed' {reason}. Returns false when
// the browser is missing, spawn fails, or CDP never answers within cdpFailMs
// (default 60 s) - it does not claim success after a silent 30-minute loop.
// Captcha/OTP/Submit stay manual. opts are injectable for dummy tests.
async function openPortalAndFill({ browser, profileDir, customer, log: logFn, onTracking, onEvent, deadlineMs, cdpFailMs, pollMs, spawnImpl, targetsImpl, evalImpl, uploadImpl }) {
  const lg = logFn || log;
  const ev = (type, extra) => { try { if (onEvent) onEvent({ type, ...(extra || {}) }); } catch {} };
  if (!browser) { lg('⚠️ Portal auto-fill: Chrome/Edge not found on this PC'); ev('failed', { reason: 'Chrome/Edge not found on this PC' }); return false; }
  try { fs.mkdirSync(profileDir, { recursive: true }); } catch {}
  const args = [`--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${profileDir}`,
    '--no-first-run', '--no-default-browser-check', PORTAL_URL];
  let child = null, spawnError = '';
  try {
    child = (spawnImpl || spawn)(browser, args, { detached: true, stdio: 'ignore' });
    if (child && child.on) child.on('error', (e) => { spawnError = e.message; });
    if (child && child.unref) child.unref();
  } catch (e) { lg('⚠️ Portal auto-fill: browser did not start: ' + e.message); ev('failed', { reason: 'browser did not start: ' + e.message }); return false; }
  lg('📜 Portal browser opening (wbpms.in/citizen) - waiting for the page; login/captcha/OTP/Submit are yours');
  ev('opened', {});
  const script = fillScript(customer);
  const start = Date.now();
  const deadline = start + (deadlineMs != null ? deadlineMs : 30 * 60000);
  const cdpDeadline = start + (cdpFailMs != null ? cdpFailMs : 60000);
  let cdpOk = false, trackingSent = false, otpAnnounced = false, formAnnounced = false, filledAnnounced = false, lastTotal = 0;
  while (Date.now() < deadline) {
    await sleep(pollMs != null ? pollMs : 2500);
    if (spawnError) { lg('⚠️ Portal auto-fill: browser failed to start: ' + spawnError); ev('failed', { reason: 'browser failed to start: ' + spawnError }); return false; }
    let targets = [];
    try { targets = await (targetsImpl ? targetsImpl() : cdpTargets()); } catch { targets = []; }
    for (const t of targets || []) {
      if (t.type !== 'page' || !/wbpms\.in/i.test(t.url || '') || !t.webSocketDebuggerUrl) continue;
      const raw = evalImpl ? await evalImpl(t.webSocketDebuggerUrl, script) : await cdpEval(t.webSocketDebuggerUrl, script);
      let st = null; try { st = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch {}
      if (raw == null || !st) continue;
      if (!cdpOk) { cdpOk = true; lg('📜 Portal page reached (CDP ok) - login করুন, certificate form খুললেই field ভরবে'); ev('cdp-ok', {}); }
      if (st.otp && !otpAnnounced) { otpAnnounced = true; lg('📜 Portal OTP screen reached — Rajesh, OTP নিজে বসান; form খুললেই বাকিটা নিজে ভরবে'); ev('otp', {}); }
      if (st.form) {
        if (!formAnnounced) { formAnnounced = true; lg('📜 Portal certificate form detected — auto-filling'); ev('form-detected', {}); }
        if (customer._pdf || customer._photo) {
          try { if (uploadImpl) await uploadImpl(t.webSocketDebuggerUrl, customer); else await cdpUpload(t.webSocketDebuggerUrl, customer); } catch {}
        }
        if (st.total > lastTotal) {
          lastTotal = st.total;
          lg('📜 Portal form auto-filled: ' + st.total + ' field(s) so far, green marks — please check, then captcha/OTP/Submit yourself');
          ev('form-filled', { filled: st.filled || 0, total: st.total });
          filledAnnounced = true;
        }
      }
      if (!trackingSent && onTracking) {
        const txt = evalImpl ? await evalImpl(t.webSocketDebuggerUrl, 'document.body?document.body.innerText.slice(0,6000):""')
                             : await cdpEval(t.webSocketDebuggerUrl, 'document.body?document.body.innerText.slice(0,6000):""');
        const track = findTracking(txt);
        if (track) { trackingSent = true; lg('📜 Portal success — tracking number noted: ' + track); ev('tracking', { tracking: track }); try { await onTracking(track); } catch (e) { lg('⚠️ tracking save failed: ' + e.message); } }
      }
    }
    if (trackingSent) return true;
    if (!cdpOk && Date.now() >= cdpDeadline) {
      lg('⚠️ Portal CDP never answered (browser/profile/port problem) - auto-fill NOT running, fill manually');
      ev('failed', { reason: 'portal CDP did not answer - auto-fill not running' });
      return false;
    }
  }
  if (!cdpOk) { ev('failed', { reason: 'portal CDP did not answer - auto-fill not running' }); return false; }
  lg('📜 Portal auto-fill watch ended (form filled: ' + (filledAnnounced ? lastTotal + ' field(s)' : 'not seen') + ')');
  return filledAnnounced || trackingSent;
}

module.exports = { PORTAL_URL, sanitizeCustomer, parseNotes, parseOcrJson, findTracking, fillScript, combineAadhaarPdf, compressPhotoUnder100KB, prepareCertPhoto, removeBgWhite, ocrAadhaar, ocrLocal, parseLocalOcrTexts, classifyOcrText, ocrCues, ocrModeOf, localOnlyMode, geminiKeyFor, ocrVariant, WIN_OCR_PS, mergeOcr, openPortalAndFill, dedupeBundleFiles, classifyGate, resolveCertRoles, dedupePerceptual, missingBn, reclassifyCandidates, validateCropBox, cropCard, localCropCard, localCropCandidates, analyzeCardFrame, verifyWhiteBg, floodFillWhiteBg, cleanChildEnv, imageStats, validateImageStats, checkImage, encodeJpeg, shrinkImage, cropWithBox };
