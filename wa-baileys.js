'use strict';
/*  wa-baileys.js  –  WhatsApp through Baileys (no Chrome / no browser).
 *  It looks like the small part of whatsapp-web.js that local-print-server.js uses, so the rest of the bot (onMessage, sendReply,
 *  outbox, password-PDF flow …) did not have to change:
 *     client.on('qr' | 'authenticated' | 'ready' | 'disconnected' | 'auth_failure' | 'message')
 *     client.initialize() · sendMessage(chatId, text | MessageMedia, {caption}) · getNumberId() · getContactLidAndPhone() · logout() · destroy() · info.wid.user
 *  Chat ids keep the old shape: "<digits>@c.us" for phone chats ("@lid" stays "@lid"), so ids already queued in the website's outbox still work.
 */
const fs = require('fs');
try { require('dns').setDefaultResultOrder('ipv4first'); } catch {}
const path = require('path');
const { EventEmitter } = require('events');

class MessageMedia {                                   // same constructor as whatsapp-web.js: (mimetype, base64 data, filename)
  constructor(mimetype, data, filename) { this.mimetype = mimetype; this.data = data; this.filename = filename; }
}

const silent = { level: 'silent', child() { return silent; }, trace() {}, debug() {}, info() {}, warn() {}, error() {}, fatal() {} };   // Baileys is very chatty

let _B = null;
async function loadBaileys() {                         // dynamic import: works for both the CommonJS (6.x) and ESM-only (7.x) builds
  if (_B) return _B;
  const m = await import('@whiskeysockets/baileys');
  const d = m.default && (typeof m.default === 'object' || typeof m.default === 'function') ? m.default : {};
  const pick = (k) => (m[k] !== undefined ? m[k] : d[k]);
  const make = typeof m.makeWASocket === 'function' ? m.makeWASocket : typeof m.default === 'function' ? m.default : (d.makeWASocket || d.default);
  if (typeof make !== 'function') throw new Error('Baileys loaded, but makeWASocket was not found – check the installed version');
  _B = {
    make,
    useMultiFileAuthState: pick('useMultiFileAuthState'),
    fetchLatestBaileysVersion: pick('fetchLatestBaileysVersion'),
    DisconnectReason: pick('DisconnectReason') || { loggedOut: 401, restartRequired: 515 },
    downloadMediaMessage: pick('downloadMediaMessage'),
    normalizeMessageContent: pick('normalizeMessageContent') || ((x) => x),
  };
  return _B;
}

function isFreshAppend(ts, nowMs) {   // Baileys timestamp: seconds (number or Long-like)
  const sec = Number(ts && typeof ts === 'object' ? (ts.low != null ? ts.low : ts.toNumber ? ts.toNumber() : NaN) : ts);
  if (!isFinite(sec) || sec <= 0) return false;
  const age = ((nowMs || Date.now()) / 1000) - sec;
  return age >= -300 && age <= 900;
}
// V2.88 HD dual upload: a photo sent with WhatsApp's HD toggle arrives as TWO
// messages with different ids - the standard copy first, then the HD copy
// linked to it by messageContextInfo.messageAssociation
// (associationType HD_IMAGE_DUAL_UPLOAD=10 / HD_VIDEO_DUAL_UPLOAD=5 /
// HEVC_VIDEO_DUAL_UPLOAD=19 / STREAMED_HD_VIDEO_DUAL_UPLOAD=22,
// parentMessageKey = the standard copy), sometimes wrapped in
// associatedChildMessage. Counting both made one HD photo count as 2.
// hdParentId = the standard copy's message id for such a copy, else ''.
// Album children (MEDIA_ALBUM=1) are separate photos and never match.
const HD_ASSOC_TYPES = new Set([5, 10, 19, 22, 'HD_VIDEO_DUAL_UPLOAD', 'HD_IMAGE_DUAL_UPLOAD', 'HEVC_VIDEO_DUAL_UPLOAD', 'STREAMED_HD_VIDEO_DUAL_UPLOAD', 'ORIGINAL_IMAGE_DUAL_UPLOAD', 'ORIGINAL_VIDEO_DUAL_UPLOAD']);
function hdParentIdOf(raw, normalized) {
  try {
    const spots = [normalized, raw,
      raw && raw.associatedChildMessage && raw.associatedChildMessage.message,
      normalized && normalized.associatedChildMessage && normalized.associatedChildMessage.message];
    for (const s of spots) {
      const a = s && s.messageContextInfo && s.messageContextInfo.messageAssociation;
      if (a && HD_ASSOC_TYPES.has(a.associationType) && a.parentMessageKey && a.parentMessageKey.id) return String(a.parentMessageKey.id);
    }
  } catch {}
  return '';
}
const digitsOf = (jid) => String(jid || '').split('@')[0].split(':')[0].replace(/\D/g, '');
const fromJid = (jid) => String(jid || '').replace(/@s\.whatsapp\.net$/, '@c.us');                // Baileys -> the id style the bot already knows
const toJid = (id) => { id = String(id || ''); if (/@c\.us$/.test(id)) return id.replace(/@c\.us$/, '@s.whatsapp.net'); return id.includes('@') ? id : digitsOf(id) + '@s.whatsapp.net'; };

class BaileysClient extends EventEmitter {
  constructor(opt = {}) {
    super();
    this.authDir = opt.authDir;
    this.log = opt.log || (() => {});
    this.sock = null; this.info = null; this._registered = false; this._consec428 = 0; this._forceFreshVersion = false; this._dead = false; this._seen = new Set(); this._starting = null; this._pendingKeys = new Map(); this._presenceTimer = null;
  }

  async initialize() { if (!this._starting) this._starting = this._start().finally(() => { this._starting = null; }); await this._starting; }

  async _start() {
    if (this._dead) return;
    const B = await loadBaileys();
    fs.mkdirSync(this.authDir, { recursive: true });
    const { state, saveCreds } = await B.useMultiFileAuthState(this.authDir);
    this._registered = !!(state && state.creds && state.creds.registered);
    const versionCachePath = require('path').join(require('path').dirname(this.authDir), 'wa-version-cache.json');
    let cachedVersion = null, cachedAt = 0;
    try { const c = JSON.parse(fs.readFileSync(versionCachePath, 'utf8')); if (Array.isArray(c.version)) { cachedVersion = c.version; cachedAt = c.at || 0; } } catch {}
    let version;
    for (const fn of [B.fetchLatestWaWebVersion, B.fetchLatestBaileysVersion]) {
      if (typeof fn !== 'function') continue;
      try { const r = await Promise.race([fn(), new Promise((_, rej) => setTimeout(() => rej(new Error('version fetch timed out after 8s')), 8000))]);
        if (r && r.version && r.isLatest) { version = r.version; this._forceFreshVersion = false; try { fs.writeFileSync(versionCachePath, JSON.stringify({ version, at: Date.now() })); } catch {} break; }
      } catch {}
    }
    if (!version && cachedVersion && !(this._forceFreshVersion && Date.now() - cachedAt > 6 * 3600 * 1000)) version = cachedVersion;
    const sock = B.make({
      auth: state, ...(version ? { version } : {}), logger: silent, browser: ['RajeshPrintAgent', 'Chrome', '1.0.0'],
      printQRInTerminal: false, connectTimeoutMs: 30000, markOnlineOnConnect: true, syncFullHistory: false, generateHighQualityLinkPreview: false,
    });
    this.sock = sock;
    sock.ev.on('creds.update', saveCreds);
    sock.ev.on('connection.update', (u) => {
      if (sock !== this.sock || this._dead) return;
      const { connection, lastDisconnect, qr } = u || {};
      if (qr) this.emit('qr', qr);
      if (connection === 'open') {
        const id = (sock.user && sock.user.id) || '';
        this.info = { wid: { user: digitsOf(id) } };
        this.sendPresenceAvailable();   // v2.22: online presence -> customer gets double tick (delivered)
        if (this._presenceTimer) clearInterval(this._presenceTimer);
        this._presenceTimer = setInterval(() => this.sendPresenceAvailable(), 45000);
        if (this._presenceTimer.unref) this._presenceTimer.unref();
        this._registered = true; this._consec428 = 0; this.emit('authenticated'); this.emit('ready');
      }
      if (connection === 'close') {
        this.info = null;
        if (this._presenceTimer) { clearInterval(this._presenceTimer); this._presenceTimer = null; }
        const code = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output && lastDisconnect.error.output.statusCode;
        if (code === 428) { this._consec428++; if (this._consec428 >= 2) this._forceFreshVersion = true; } else if (code !== 408) this._consec428 = 0;
        if (code === B.DisconnectReason.loggedOut) { this._registered = false; this._wipeAuth(); this.emit('disconnected', 'LOGOUT', { code, registered: false }); return; }
        if (code === B.DisconnectReason.restartRequired) { this.initialize().catch((e) => this.emit('disconnected', e.message, { code, registered: this._registered })); return; }
        this.emit('disconnected', 'code ' + code, { code, registered: this._registered });
      }
    });
    sock.ev.on('messages.upsert', ({ messages, type }) => {
      if (sock !== this.sock || this._dead) return;
      // V2.73: 'append' = messages that arrived while the bot was offline/reconnecting.
      // Dropping them lost customer files; accept only FRESH ones (<=15 min) so a
      // history sync can never flood old orders. Message-id dedupe still applies.
      if (type !== 'notify' && type !== 'append') return;
      for (const m of messages || []) {
        if (type === 'append' && !isFreshAppend(m && m.messageTimestamp)) continue;
        let msg = null;
        try { msg = this._wrap(B, sock, m); } catch (e) { this.log('⚠️  could not read a message: ' + e.message); }
        if (msg) { this.sendSeen(msg).catch(() => {}); this.emit('message', msg); }   // v2.22: blue tick, async - never delays the reply
      }
    });
  }

  // Baileys message -> the small whatsapp-web.js style object that onMessage() reads
  _wrap(B, sock, m) {
    if (!m || !m.key || !m.message) return null;
    const id = m.key.id;
    if (id) { if (this._seen.has(id)) return null; this._seen.add(id); if (this._seen.size > 300) this._seen.delete(this._seen.values().next().value); }
    const jid = m.key.remoteJid || '';
    const alt = m.key.remoteJidAlt || m.key.senderPn || '';                                         // the phone jid when the chat id is a privacy "@lid"
    let c = B.normalizeMessageContent(m.message) || {};
    if (!c.imageMessage && !c.documentMessage && c.associatedChildMessage && c.associatedChildMessage.message) {
      c = B.normalizeMessageContent(c.associatedChildMessage.message) || c;   // V2.88 HD/album child wrapper
    }
    const hdParentId = hdParentIdOf(m.message, c);
    let type = 'unknown', body = '', media = null;
    if (c.conversation != null) { type = 'chat'; body = c.conversation; }
    else if (c.extendedTextMessage) { type = 'chat'; body = c.extendedTextMessage.text || ''; }
    else if (c.imageMessage) { type = 'image'; body = c.imageMessage.caption || ''; media = c.imageMessage; }
    else if (c.documentMessage) { type = 'document'; body = c.documentMessage.caption || ''; media = c.documentMessage; }
    else if (c.audioMessage) { type = 'audio'; media = c.audioMessage; }   // v2.26 voice note (ptt) / audio -> Gemini help
    const self = this;
    return {
      from: fromJid(jid), _key: m.key, hdParentId, fromMe: !!m.key.fromMe, isStatus: jid === 'status@broadcast', type, body, hasMedia: !!media, ptt: !!(media && media.ptt), seconds: (media && media.seconds) || 0, mimetype: (media && media.mimetype) || '',
      async getContact() {
        let number = '';
        if (/@s\.whatsapp\.net$/.test(jid)) number = digitsOf(jid);
        else if (/@s\.whatsapp\.net$/.test(alt)) number = digitsOf(alt);
        else { const r = await self.getContactLidAndPhone([jid]).catch(() => null); number = (r && r[0] && r[0].pn) || ''; }
        return { number, pushname: m.pushName || '', name: m.pushName || '', id: { _serialized: fromJid(jid) } };
      },
      async downloadMedia() {
        if (!media) return null;
        const buf = await B.downloadMediaMessage(m, 'buffer', {}, { logger: silent, reuploadRequest: sock.updateMediaMessage });
        return { buf: Buffer.isBuffer(buf) ? buf : Buffer.from(buf), mimetype: media.mimetype || '', filename: media.fileName || '' };   // v2.8: no base64 round-trip
      },
    };
  }

  // v2.22 ticks: presence available = double tick (delivered); readMessages = blue tick (seen)
  async sendPresenceAvailable() {
    try { if (this.sock && this.info && this.sock.sendPresenceUpdate) await this.sock.sendPresenceUpdate('available'); } catch {}
  }
  async sendSeen(msgOrChat) {
    if (!this.sock || !this.sock.readMessages) return;
    let keys = [];
    if (msgOrChat && msgOrChat._key) {
      const k = msgOrChat._key;
      if (k.fromMe || k.remoteJid === 'status@broadcast') return;
      keys = [k];
      const arr = this._pendingKeys.get(k.remoteJid) || [];
      arr.push(k); if (arr.length > 20) arr.splice(0, arr.length - 20);
      this._pendingKeys.set(k.remoteJid, arr);
    } else if (typeof msgOrChat === 'string') {
      keys = this._pendingKeys.get(toJid(msgOrChat)) || [];
    }
    if (!keys.length) return;
    this.sendPresenceAvailable().catch(() => {});
    await this.sock.readMessages(keys);
  }

  async sendMessage(chatId, content, opts = {}) {
    if (!this.sock || !this.info) throw new Error('WhatsApp is not connected');
    const jid = toJid(chatId);
    if (content instanceof MessageMedia) {
      const buf = Buffer.from(content.data, 'base64');
      const r = /^image\//.test(content.mimetype)
        ? await this.sock.sendMessage(jid, { image: buf, mimetype: content.mimetype, caption: opts.caption || '' })
        : await this.sock.sendMessage(jid, { document: buf, mimetype: content.mimetype, fileName: content.filename || 'file', caption: opts.caption || '' });
      this.sendSeen(chatId).catch(() => {});   // v2.22: blue tick again after reply
      return r;
    }
    const r = await this.sock.sendMessage(jid, { text: String(content == null ? '' : content) });
    this.sendSeen(chatId).catch(() => {});
    return r;
  }

  async getNumberId(digits) {                                                                       // { _serialized } for a registered number, else null
    if (!this.sock || !this.info) throw new Error('WhatsApp is not connected');
    const r = await this.sock.onWhatsApp(String(digits).replace(/\D/g, '') + '@s.whatsapp.net');
    const x = Array.isArray(r) ? r[0] : null;
    return x && x.exists ? { _serialized: fromJid(x.jid) } : null;
  }

  async getContactLidAndPhone(lids) {                                                               // [{ lid, pn }] – only works when this Baileys version keeps a LID map
    const map = this.sock && this.sock.signalRepository && this.sock.signalRepository.lidMapping;
    if (!map || typeof map.getPNForLID !== 'function') return [];
    const out = [];
    for (const lid of lids || []) { try { const pn = await map.getPNForLID(lid); out.push({ lid, pn: digitsOf(pn) }); } catch { out.push({ lid, pn: '' }); } }
    return out;
  }

  _wipeAuth() {                                                                                     // only ever our own "baileys-auth" folder
    try { if (path.basename(this.authDir) === 'baileys-auth') fs.rmSync(this.authDir, { recursive: true, force: true }); } catch {}
  }
  async logout() { try { if (this.sock) await this.sock.logout(); } catch {} this._wipeAuth(); }
  async destroy() {
    this._dead = true;
    if (this._presenceTimer) { clearInterval(this._presenceTimer); this._presenceTimer = null; }
    const s = this.sock; this.sock = null;
    try { if (s && s.ev && s.ev.removeAllListeners) s.ev.removeAllListeners(); } catch {}
    try { if (s) s.end(undefined); } catch {}
  }
}

module.exports = { BaileysClient, MessageMedia, isFreshAppend, hdParentIdOf };
