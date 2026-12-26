'use strict';
/* GENERATED SYNC (V2.74): same body as makePortalAuto() inlined in
 * local-print-server.js (the runtime copy), plus CFG/log shims so this file
 * also works standalone / in dummy tests. Edit the inline body, re-sync. */
const CFG = { geminiKey: (process.env.GEMINI_API_KEY || '').trim(), geminiModel: (process.env.GEMINI_MODEL || 'gemini-3.5-flash-lite').trim() };
const log = (...a) => console.log(new Date().toLocaleTimeString('en-IN', { hour12: false }), ...a);

/* Rajesh Shop Portal Auto (V2.74 cert gate/crop/photo/portal truthfulness; V2.60 form-detect; V2.49) — TRUE automatic form fill on the shop PC.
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
  if(!out.annual_income) out.annual_income=String(80000+Math.floor(Math.random()*41)*500); // Rajesh: random 80,000-1,00,000 everyone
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
document.querySelectorAll('input,select,textarea,[role=combobox]').forEach(function(el){
 var type=(el.type||'').toLowerCase(); var L=lab(el);
 var own=[el.name,el.id,el.placeholder,el.getAttribute&&el.getAttribute('aria-label')].filter(Boolean).join(' '); if(/captcha|otp|password|security code/i.test(own))return;
 // tag file inputs for CDP upload: photo (<100KB) vs supporting PDF (<2MB)
 if(type==='file'){if(!__form)return;var acc=(el.getAttribute('accept')||'').toLowerCase();
  el.setAttribute('data-rajesh-kind',(/pdf/.test(acc)||/supporting|document|aadhaar|doc/i.test(L))?'pdf':'photo');return;}
 if(['submit','button','password','hidden'].indexOf(type)>=0)return;
 // (1) Supporting Document 1 AND 2 -> Aadhaar Card (owner rule 2026-12-23)
 var isDocSelect=(el.tagName==='SELECT'&&(/supporting|document type|id proof|document/i.test(L)));
 if(isDocSelect){if(el.dataset.rajeshDoc)return;
  for(var j=0;j<el.options.length;j++){if(/aadhaar/i.test(el.options[j].textContent)){
   if(el.value!==el.options[j].value){setVal(el,el.options[j].value);filled++;}
   el.dataset.rajeshDoc='1';break;}} return;}
 if(el.getAttribute&&el.getAttribute('role')==='combobox'&&/supporting|document/i.test(L)){
  if(!el.dataset.rajeshDoc&&!/aadhaar/i.test(el.textContent)){el.dataset.rajeshDoc='1';window.__rajeshDocPending=true;el.click();} return;}
 // (2) Document Number 1 AND 2 -> same Aadhaar number (portal field only)
 if(el.tagName==='INPUT'&&/document.*(no|number)|doc.*(no|number)|aadhaar.*(no|number)|id.*(no|number)/i.test(L)){
  if(C._aadhaar&&C._aadhaar.length===12&&isPlaceholder(el)){setVal(el,C._aadhaar);filled++;} return;}
 if(type==='radio'||type==='checkbox'){var rv=(el.value||'')+' '+L;
  if(type==='checkbox'&&/income certificate/i.test(rv)&&!el.checked&&!el.disabled){el.click();filled++;return;}
  if(type==='checkbox'&&/documents? (are )?ready|i confirm|ready to apply|সব কাগজ/i.test(rv)&&!el.checked){el.click();return;}
  if(C.gender&&new RegExp(C.gender,'i').test(rv)&&!el.checked){el.click();filled++;} return;}
 if(!isPlaceholder(el))return;               // never overwrite owner/customer typing
 for(var i=0;i<F.length;i++){if(F[i][0].test(L)&&C[F[i][1]]){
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
// Crop tightness: a near-full-frame box means the card was not really found
// (uncropped photo would go into the PDF). Reject it and retry another route.
function validateCropBox(b) {
  if (!b || !(b.w > 0.25) || !(b.h > 0.15) || b.x < 0 || b.y < 0 || b.x + b.w > 1.02 || b.y + b.h > 1.02)
    return { ok: false, reason: 'invalid bbox' };
  if (b.w >= 0.97 && b.h >= 0.92) return { ok: false, reason: 'near-full-frame bbox (card not tightly found)' };
  if (b.w * b.h >= 0.95) return { ok: false, reason: 'near-full-frame bbox area' };
  return { ok: true, reason: '' };
}
function cleanChildEnv(env) {
  // Same clean-env rule as passport_sheet.py _clean_env(): a frozen/PyInstaller
  // parent must not poison a system Python child (python3xx.dll conflict).
  const out = { ...(env || process.env) };
  for (const k of Object.keys(out))
    if (['PYTHONHOME','PYTHONPATH','PYTHONSTARTUP','PYTHONEXECUTABLE','PYTHONPLATLIBDIR','TCL_LIBRARY','TK_LIBRARY','_MEIPASS2'].includes(k) || k.startsWith('_PYI')) delete out[k];
  return out;
}

// ---------- Aadhaar front+back -> ONE upload PDF (front top, back bottom, A4) ----------
async function shrinkImage(buf, mime, maxDim, quality) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    const k = Math.min(1, (maxDim || 1600) / Math.max(img.width, img.height));
    const c = createCanvas(Math.max(1, Math.round(img.width * k)), Math.max(1, Math.round(img.height * k)));
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return { buf: c.toBuffer('image/jpeg', quality || 82), mime: 'image/jpeg' };
  } catch { return { buf, mime }; }
}
// Owner rule 2026-12-23 17:06 + V2.74: certificate photo background removed
// (white bg) FIRST, through the SAME passport_sheet.py ensure_rembg route as
// the passport flow (clean env, system-Python discovery, one-time install,
// remove.bg fallback) via its --cert-photo-filter mode. Returns null on any
// failure - the caller must alert the owner and must NOT silently upload the
// original photo as if it were processed.
function removeBgWhite(buf, opts) {
  opts = opts || {};
  return new Promise((resolve) => {
    const { spawn } = require('child_process');
    const scriptCands = [opts.scriptPath, process.env.PASSPORT_SHEET_PATH,
      path.join(__dirname, 'passport_sheet.py'), path.join(process.cwd(), 'passport_sheet.py')].filter(Boolean);
    const script = scriptCands.find((p) => { try { return fs.existsSync(p); } catch { return false; } });
    if (!script) { log('⚠️ photo background-remove: passport_sheet.py not found next to the Agent - cannot use the ensure_rembg route'); return resolve(null); }
    const tries = opts.pythonTries || (process.platform === 'win32'
      ? [['py', ['-3.12']], ['py', ['-3.11']], ['py', ['-3.10']], ['py', ['-3.13']], ['py', ['-3']], ['python', []], ['python3', []]]
      : [['python3', []], ['python', []]]);
    let i = 0;
    const attempt = () => {
      if (i >= tries.length) { log('⚠️ photo background-remove unavailable (no Python/rembg route worked) - original photo NOT used as processed'); return resolve(null); }
      const [cmd, pre] = tries[i++];
      let out = [], err = '', done = false, child;
      try { child = spawn(cmd, [...pre, script, '--cert-photo-filter'], { windowsHide: true, env: cleanChildEnv() }); }
      catch { return attempt(); }
      const timer = setTimeout(() => { try { child.kill(); } catch {} if (!done) { done = true; attempt(); } }, opts.timeoutMs || 300000);
      child.stdout.on('data', (d) => out.push(d));
      child.stderr.on('data', (d) => { err += d; });
      child.on('error', () => { clearTimeout(timer); if (!done) { done = true; attempt(); } });
      child.on('close', (rc) => {
        clearTimeout(timer); if (done) return; done = true;
        const jpg = Buffer.concat(out);
        if (rc !== 0 || jpg.length < 500) {
          log('⚠️ photo background-remove via passport_sheet.py failed (' + cmd + ' rc=' + rc + ')' + (err ? ': ' + err.trim().slice(-200) : ''));
          return attempt();
        }
        log('📜 Certificate photo background removed (white bg, passport_sheet ensure_rembg route)');
        resolve({ buf: jpg, mime: 'image/jpeg', method: 'passport_sheet' });
      });
      child.stdin.on('error', () => {});
      child.stdin.end(buf);
    };
    attempt();
  });
}
// Owner rule 2026-12-23: portal photo must be UNDER 100 KB. V2.74: hard-verify
// - if no step gets under the limit this THROWS instead of returning an
// oversize photo that the portal would reject.
async function compressPhotoUnder100KB(buf, mime) {
  if (buf && buf.length < 100 * 1024 && /jpe?g/i.test(mime || '')) return { buf, mime: 'image/jpeg' };
  for (const [dim, q] of [[900,86],[760,82],[640,78],[540,74],[460,70],[400,64],[340,58],[300,52],[260,46],[220,42],[180,38],[150,34]]) {
    const r = await shrinkImage(buf, mime, dim, q);
    if (r.buf.length < 100 * 1024 && /jpe?g/i.test(r.mime || '')) return r;
  }
  throw new Error('photo could not be compressed under 100 KB');
}

async function cropWithBox(buf, b) {
  const { createCanvas, loadImage } = require('@napi-rs/canvas');
  const img = await loadImage(buf);
  const x0 = Math.max(0, Math.round(b.x * img.width)), y0 = Math.max(0, Math.round(b.y * img.height));
  const ow = Math.max(1, Math.min(img.width - x0, Math.round(b.w * img.width)));
  const oh = Math.max(1, Math.min(img.height - y0, Math.round(b.h * img.height)));
  const o = createCanvas(ow, oh);
  o.getContext('2d').drawImage(img, x0, y0, ow, oh, 0, 0, ow, oh);
  return { buf: o.toBuffer('image/jpeg', 88), mime: 'image/jpeg' };
}
// Local (no-AI) card crop. Returns {buf,mime,bbox} or null when no tight card
// rectangle is found; the caller validates tightness either way.
async function localCropCard(buf, mime) {
  try {
    const { createCanvas, loadImage } = require('@napi-rs/canvas');
    const img = await loadImage(buf);
    const W = Math.min(800, img.width), H = Math.max(1, Math.round(img.height * W / img.width));
    const c = createCanvas(W, H), x = c.getContext('2d'); x.drawImage(img, 0, 0, W, H);
    const d = x.getImageData(0, 0, W, H).data;
    const corner = (cx, cy) => { const i = (cy * W + cx) * 4; return [d[i], d[i + 1], d[i + 2]]; };
    const cs = [corner(2, 2), corner(W - 3, 2), corner(2, H - 3), corner(W - 3, H - 3)];
    let minX = W, minY = H, maxX = 0, maxY = 0, cnt = 0;
    for (let yy = 0; yy < H; yy += 2) for (let xx = 0; xx < W; xx += 2) {
      const i = (yy * W + xx) * 4;
      const dist = Math.min(...cs.map((k) => Math.abs(d[i] - k[0]) + Math.abs(d[i + 1] - k[1]) + Math.abs(d[i + 2] - k[2])));
      if (dist > 70) { cnt++; if (xx < minX) minX = xx; if (xx > maxX) maxX = xx; if (yy < minY) minY = yy; if (yy > maxY) maxY = yy; }
    }
    if (!cnt || maxX - minX < W * .3 || maxY - minY < H * .2) return null;
    const pad = 8; minX = Math.max(0, minX - pad); minY = Math.max(0, minY - pad);
    maxX = Math.min(W - 1, maxX + pad); maxY = Math.min(H - 1, maxY + pad);
    let bw = maxX - minX, bh = maxY - minY; const R = 85.6 / 53.98;   // card aspect
    if (bw / bh < R) { const nw = bh * R; minX = Math.max(0, minX - (nw - bw) / 2); bw = Math.min(W - minX, nw); }
    else { const nh = bw / R; minY = Math.max(0, minY - (nh - bh) / 2); bh = Math.min(H - minY, nh); }
    const bbox = { x: minX / W, y: minY / H, w: bw / W, h: bh / H };
    const cropped = await cropWithBox(buf, bbox);
    return { ...cropped, bbox };
  } catch { return null; }
}
// V2.74 crop: downscale before the Gemini bbox call (JSON mode), log
// path+bbox, validate tightness. A near-full-frame/invalid Gemini box retries
// the local crop (and vice versa); if neither is tight, the best available
// crop is used but FLAGGED so the owner is alerted - never silently uncropped.
async function cropCard(buf, mime, opts) {
  opts = opts || {};
  const label = opts.label || opts.path || 'card';
  const geminiKey = opts.geminiKey != null ? opts.geminiKey : CFG.geminiKey;
  const fetchImpl = opts.fetchImpl || fetch;
  let geminiBest = null, geminiWhy = '';
  if (geminiKey) {
    const models = [...new Set([opts.model || CFG.geminiModel, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest'].filter(Boolean))];
    const small = await shrinkImage(buf, mime, 1024, 80);   // downscale before bbox call
    for (const mdl of models) {
      try {
        const r = await fetchImpl('https://generativelanguage.googleapis.com/v1beta/models/' + encodeURIComponent(mdl) + ':generateContent', {
          method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
          body: JSON.stringify({ contents: [{ role: 'user', parts: [
            { text: 'Find the ID card rectangle in this photo. Reply ONLY JSON {"x":0,"y":0,"w":0,"h":0} as fractions 0-1 of image width/height, tight around card edges only. If no card, {"x":0,"y":0,"w":0,"h":0}.' },
            { inlineData: { mimeType: small.mime, data: small.buf.toString('base64') } }] }],
            generationConfig: { maxOutputTokens: 100, responseMimeType: 'application/json' } }),
          signal: AbortSignal.timeout(45000) });
        if (!r.ok) throw new Error('Gemini HTTP ' + r.status);
        const j = await r.json();
        const ans = ((((j.candidates || [])[0] || {}).content || {}).parts || []).map((x) => x.text || '').join('');
        const b = parseOcrJson(ans);
        const v = validateCropBox(b);
        log('📜 crop ' + label + ' gemini[' + mdl + '] bbox=' + JSON.stringify(b) + (v.ok ? '' : ' REJECTED: ' + v.reason));
        if (v.ok) { const c = await cropWithBox(buf, b); return { ...c, bbox: b, source: 'gemini', flagged: false }; }
        geminiWhy = v.reason;
        if (b && b.w > 0 && b.h > 0 && !geminiBest) { try { geminiBest = { ...(await cropWithBox(buf, b)), bbox: b, source: 'gemini' }; } catch {} }
        break;   // a answered-but-untight box: retry local/other, not more models
      } catch (e) { geminiWhy = e.message; log('⚠️ Gemini crop failed [' + mdl + '] ' + label + ': ' + e.message); }
    }
  }
  const local = await localCropCard(buf, mime);
  if (local) {
    const v = validateCropBox(local.bbox);
    log('📜 crop ' + label + ' local bbox=' + JSON.stringify(local.bbox) + (v.ok ? '' : ' REJECTED: ' + v.reason));
    if (v.ok) return { ...local, source: 'local', flagged: false };
    if (!geminiBest) geminiBest = { ...local, source: 'local' };
    geminiWhy = geminiWhy || v.reason;
  } else log('📜 crop ' + label + ' local: no tight card rectangle found');
  const best = geminiBest || { buf, mime, bbox: { x: 0, y: 0, w: 1, h: 1 }, source: 'original' };
  log('⚠️ crop ' + label + ' FLAGGED (' + (geminiWhy || 'no tight crop') + ') - best available (' + best.source + ') used, owner must check');
  return { ...best, flagged: true, reason: geminiWhy || 'no tight crop found' };
}
// Exactly front+back (gate-checked by the caller) -> ONE A4 PDF, front top,
// back bottom, hard-verified under 2 MB. Returns {buf, crops, flagged} or
// null. Never slices a longer list down to the first two.
async function combineAadhaarPdf(images, opts) {
  opts = opts || {};
  const imgs = (images || []).filter((i) => i && i.buf && i.buf.length);
  if (imgs.length !== 2) { log('⚠️ Aadhaar PDF combine refused: need exactly front+back, got ' + imgs.length + ' image(s)'); return null; }
  const labels = opts.labels || ['front', 'back'];
  const cropped = [];
  for (let i = 0; i < 2; i++)
    cropped.push(await cropCard(imgs[i].buf, imgs[i].mime, { ...opts, label: (imgs[i].path || imgs[i].name || labels[i]) + ' (' + labels[i] + ')' }));
  const { PDFDocument } = require('pdf-lib');
  for (const [dim, q] of [[1600,82],[1400,78],[1200,72],[1000,66],[850,60],[700,54],[600,48],[500,42]]) {
    const pdf = await PDFDocument.create();
    const [pw, ph] = [595.28, 841.89];
    const page = pdf.addPage([pw, ph]);
    const slots = [[36, ph / 2 + 12, pw - 72, ph / 2 - 48], [36, 36, pw - 72, ph / 2 - 48]];
    for (let i = 0; i < 2; i++) {
      const s = await shrinkImage(cropped[i].buf, cropped[i].mime, dim, q);
      const img = /png/i.test(s.mime) ? await pdf.embedPng(s.buf) : await pdf.embedJpg(s.buf);
      const [x, y, w, h] = slots[i];
      const k = Math.min(w / img.width, h / img.height);
      page.drawImage(img, { x: x + (w - img.width * k) / 2, y: y + (h - img.height * k) / 2, width: img.width * k, height: img.height * k });
    }
    const out = Buffer.from(await pdf.save());
    if (out.length < 2 * 1024 * 1024)
      return { buf: out, crops: cropped.map((c) => ({ bbox: c.bbox, source: c.source, flagged: !!c.flagged, reason: c.reason || '' })),
               flagged: cropped.some((c) => c.flagged) };
  }
  log('⚠️ Aadhaar PDF still >=2 MB after compression - not uploaded');
  return null;
}

// ---------- OCR via Gemini vision (V2.74: ALL images, downscaled, JSON mode,
// retry next model when the name is empty; log model+roles, never full number) ----------
async function ocrAadhaar(geminiKey, model, images, logFn, opts) {
  opts = opts || {};
  const lg = logFn || log;
  if (!geminiKey || !images || !images.length) return {};
  const fetchImpl = opts.fetchImpl || fetch;
  const parts = [{ text: 'Images sent unsorted by a customer for a West Bengal Gram Panchayat certificate. First classify EACH image in order as "front" (Aadhaar front: photo+name+DOB+number), "back" (Aadhaar back: address), "photo" (passport/person photo, no card), or "other". Then read ONLY the Aadhaar card. Reply with ONLY a JSON object, no other text: {"roles":["front","back","photo"],"name":"","father":"","mother":"","dob":"DD/MM/YYYY","gender":"Male/Female","address":"","village":"","post_office":"","pin":"","district":"","block":"","gram_panchayat":"","aadhaar":"12 digits","aadhaar_last4":""}. roles length must equal number of images (' + images.length + '). Read DOB exactly as printed DD/MM/YYYY (year-only cards: 01/01/YYYY). Village = village/town from back address. Use English spellings as printed. Empty string when not readable. Never guess.' }];
  for (const im of images) {   // ALL images - a 6-image duplicate bundle is classified whole
    const small = await shrinkImage(im.buf, im.mime, 1024, 80);   // downscale for Gemini
    parts.push({ inlineData: { mimeType: small.mime, data: small.buf.toString('base64') } });
  }
  const models = [...new Set([model, 'gemini-3.5-flash-lite', 'gemini-flash-lite-latest', 'gemini-3.8-flash'].filter(Boolean))];
  let best = null;
  for (const mdl of models) {
    try {
      const r = await fetchImpl(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(mdl)}:generateContent`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-goog-api-key': geminiKey },
        body: JSON.stringify({ contents: [{ role: 'user', parts }],
          generationConfig: { maxOutputTokens: 800, responseMimeType: 'application/json' } }),
        signal: AbortSignal.timeout(60000),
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
  return best || {};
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

module.exports = { PORTAL_URL, sanitizeCustomer, parseNotes, parseOcrJson, findTracking, fillScript, combineAadhaarPdf, compressPhotoUnder100KB, removeBgWhite, ocrAadhaar, openPortalAndFill, dedupeBundleFiles, classifyGate, validateCropBox, cropCard, localCropCard, cleanChildEnv };

