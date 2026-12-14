'use strict';
/*  wa-baileys.js  –  WhatsApp through Baileys (no Chrome / no browser).
 *  It looks like the small part of whatsapp-web.js that local-print-server.js uses, so the rest of the bot (onMessage, sendReply,
 *  outbox, password-PDF flow …) did not have to change:
 *     client.on('qr' | 'authenticated' | 'ready' | 'disconnected' | 'auth_failure' | 'message')
 *     client.initialize() · sendMessage(chatId, text | MessageMedia, {caption}) · getNumberId() · getContactLidAndPhone() · logout() · destroy() · info.wid.user
 *  Chat ids keep the old shape: "<digits>@c.us" for phone chats ("@lid" stays "@lid"), so ids already queued in the website's outbox still work.
 */
const fs = require('fs');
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

const digitsOf = (jid) => String(jid || '').split('@')[0].split(':')[0].replace(/\D/g, '');
const fromJid = (jid) => String(jid || '').replace(/@s\.whatsapp\.net$/, '@c.us');                // Baileys -> the id style the bot already knows
const toJid = (id) => { id = String(id || ''); if (/@c\.us$/.test(id)) return id.replace(/@c\.us$/, '@s.whatsapp.net'); return id.includes('@') ? id : digitsOf(id) + '@s.whatsapp.net'; };

class BaileysClient extends EventEmitter {
  constructor(opt = {}) {
    super();
    this.authDir = opt.authDir;
    this.log = opt.log || (() => {});
    this.sock = null; this.info = null; this._dead = false; this._seen = new Set(); this._starting = null;
  }

  async initialize() { if (!this._starting) this._starting = this._start().finally(() => { this._starting = null; }); await this._starting; }

  async _start() {
    if (this._dead) return;
    const B = await loadBaileys();
    fs.mkdirSync(this.authDir, { recursive: true });
    const { state, saveCreds } = await B.useMultiFileAuthState(this.authDir);
    let version; try { version = (await B.fetchLatestBaileysVersion()).version; } catch {}            // needs internet; falls back to the library's built-in version
    const sock = B.make({
      auth: state, ...(version ? { version } : {}), logger: silent, browser: ['RajeshPrintAgent', 'Chrome', '1.0.0'],
      printQRInTerminal: false, markOnlineOnConnect: false, syncFullHistory: false, generateHighQualityLinkPreview: false,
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
        this.emit('authenticated'); this.emit('ready');
      }
      if (connection === 'close') {
        this.info = null;
        const code = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output && lastDisconnect.error.output.statusCode;
        if (code === B.DisconnectReason.loggedOut) { this._wipeAuth(); this.emit('disconnected', 'LOGOUT'); return; }   // phone removed the device -> a fresh QR next time
        if (code === B.DisconnectReason.restartRequired) { this.initialize().catch((e) => this.emit('disconnected', e.message)); return; }   // normal right after scanning the QR
        this.emit('disconnected', 'code ' + code);
      }
    });
    sock.ev.on('messages.upsert', ({ messages, type }) => {
      if (sock !== this.sock || this._dead || type !== 'notify') return;
      for (const m of messages || []) {
        let msg = null;
        try { msg = this._wrap(B, sock, m); } catch (e) { this.log('⚠️  could not read a message: ' + e.message); }
        if (msg) this.emit('message', msg);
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
    const c = B.normalizeMessageContent(m.message) || {};
    let type = 'unknown', body = '', media = null;
    if (c.conversation != null) { type = 'chat'; body = c.conversation; }
    else if (c.extendedTextMessage) { type = 'chat'; body = c.extendedTextMessage.text || ''; }
    else if (c.imageMessage) { type = 'image'; body = c.imageMessage.caption || ''; media = c.imageMessage; }
    else if (c.documentMessage) { type = 'document'; body = c.documentMessage.caption || ''; media = c.documentMessage; }
    const self = this;
    return {
      from: fromJid(jid), fromMe: !!m.key.fromMe, isStatus: jid === 'status@broadcast', type, body, hasMedia: !!media,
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

  async sendMessage(chatId, content, opts = {}) {
    if (!this.sock || !this.info) throw new Error('WhatsApp is not connected');
    const jid = toJid(chatId);
    if (content instanceof MessageMedia) {
      const buf = Buffer.from(content.data, 'base64');
      if (/^image\//.test(content.mimetype)) return this.sock.sendMessage(jid, { image: buf, mimetype: content.mimetype, caption: opts.caption || '' });
      return this.sock.sendMessage(jid, { document: buf, mimetype: content.mimetype, fileName: content.filename || 'file', caption: opts.caption || '' });
    }
    return this.sock.sendMessage(jid, { text: String(content == null ? '' : content) });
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
    const s = this.sock; this.sock = null;
    try { if (s && s.ev && s.ev.removeAllListeners) s.ev.removeAllListeners(); } catch {}
    try { if (s) s.end(undefined); } catch {}
  }
}

module.exports = { BaileysClient, MessageMedia };
