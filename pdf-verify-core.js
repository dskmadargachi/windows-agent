/* ===== PDF signature verification core (pure: no DOM) =====
   Real cryptography via WebCrypto. Parses PDF signature dictionaries
   (/ByteRange + hex /Contents), the detached CMS/PKCS#7 SignedData,
   X.509 certificates, and builds the chain to a trusted root.
   Nothing here trusts a root merely because the PDF contains it. */
(function (global) {
  "use strict";
  var subtle = (global.crypto && global.crypto.subtle) || null;

  /* ---------- byte helpers ---------- */
  function hex(bytes) {
    var s = "";
    for (var i = 0; i < bytes.length; i++) s += bytes[i].toString(16).padStart(2, "0");
    return s;
  }
  function bytesEqual(a, b) {
    if (a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }
  function concatBytes(parts) {
    var n = 0, i;
    for (i = 0; i < parts.length; i++) n += parts[i].length;
    var out = new Uint8Array(n), off = 0;
    for (i = 0; i < parts.length; i++) { out.set(parts[i], off); off += parts[i].length; }
    return out;
  }
  function pemToDer(pem) {
    var b64 = pem.replace(/-----[^-]+-----/g, "").replace(/\s+/g, "");
    var bin = atob(b64), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function derToPem(der) {
    var bin = "", i;
    for (i = 0; i < der.length; i += 0x8000) bin += String.fromCharCode.apply(null, der.subarray(i, i + 0x8000));
    var b64 = btoa(bin).replace(/(.{64})/g, "$1\n");
    return "-----BEGIN CERTIFICATE-----\n" + b64 + "\n-----END CERTIFICATE-----";
  }
  function b64ToDer(b64) {
    var bin = atob(String(b64).replace(/\s+/g, "")), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function derToB64(der) {
    var bin = "", i;
    for (i = 0; i < der.length; i += 0x8000) bin += String.fromCharCode.apply(null, der.subarray(i, i + 0x8000));
    return btoa(bin);
  }
  async function sha256Hex(bytes) {
    var h = await subtle.digest("SHA-256", bytes);
    return hex(new Uint8Array(h));
  }

  /* ---------- ASN.1 DER parser ---------- */
  function parseAsn1(bytes, offset) {
    offset = offset || 0;
    if (offset >= bytes.length) throw new Error("asn1_eof");
    var start = offset;
    var b0 = bytes[offset++];
    var cls = b0 >> 6, constructed = !!(b0 & 0x20), tag = b0 & 0x1f;
    if (tag === 0x1f) {
      tag = 0;
      var tb;
      do { tb = bytes[offset++]; tag = tag * 128 + (tb & 0x7f); } while (tb & 0x80);
    }
    if (offset >= bytes.length) throw new Error("asn1_eof");
    var lb = bytes[offset++];
    var length;
    if (lb === 0x80) throw new Error("asn1_indefinite");
    if (lb & 0x80) {
      var n = lb & 0x7f;
      if (n === 0 || n > 4) throw new Error("asn1_bad_length");
      length = 0;
      for (var i = 0; i < n; i++) length = length * 256 + bytes[offset++];
    } else length = lb;
    var contentStart = offset, end = offset + length;
    if (end > bytes.length) throw new Error("asn1_overrun");
    return {
      cls: cls, constructed: constructed, tag: tag, start: start,
      headerLen: contentStart - start, contentStart: contentStart,
      length: length, end: end, bytes: bytes,
      raw: function () { return bytes.subarray(start, end); },
      content: function () { return bytes.subarray(contentStart, end); }
    };
  }
  function children(node) {
    var out = [], off = node.contentStart;
    while (off < node.end) {
      var c = parseAsn1(node.bytes, off);
      out.push(c);
      off = c.end;
    }
    return out;
  }
  function oidToString(node) {
    var c = node.content();
    if (!c.length) return "";
    var parts = [Math.floor(c[0] / 40), c[0] % 40], val = 0;
    for (var i = 1; i < c.length; i++) {
      val = val * 128 + (c[i] & 0x7f);
      if (!(c[i] & 0x80)) { parts.push(val); val = 0; }
    }
    return parts.join(".");
  }
  function intHex(node) { return hex(node.content()).replace(/^(00)+/, "") || "0"; }
  function bitStringBytes(node) {
    var c = node.content();
    if (!c.length) return new Uint8Array(0);
    return c.subarray(1); // first byte = unused-bit count (0 for signatures)
  }
  function decodeString(node) {
    var c = node.content();
    try {
      if (node.tag === 12) return new TextDecoder("utf-8").decode(c);            // UTF8String
      if (node.tag === 30) return new TextDecoder("utf-16be").decode(c);        // BMPString
      if (node.tag === 28) return new TextDecoder("utf-32be").decode(c);        // UniversalString
    } catch (e) { /* fall through */ }
    var s = "";
    for (var i = 0; i < c.length; i++) s += String.fromCharCode(c[i]);           // Printable/IA5/Teletex approx
    return s;
  }
  function parseTime(node) {
    var s = decodeString(node).trim();
    var m;
    if (node.tag === 23) { // UTCTime YYMMDDHHMMSS(Z|+HHMM)
      m = s.match(/^(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?(Z|[+-]\d{4})?$/);
      if (!m) return null;
      var yy = parseInt(m[1], 10);
      var year = yy < 50 ? 2000 + yy : 1900 + yy;
      return timeWithTz(year, m[2], m[3], m[4], m[5], m[6] || "00", m[7]);
    }
    m = s.match(/^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?(?:\.\d+)?(Z|[+-]\d{4})?$/);
    if (!m) return null;
    return timeWithTz(parseInt(m[1], 10), m[2], m[3], m[4], m[5], m[6] || "00", m[7]);
  }
  function timeWithTz(year, mo, d, h, mi, sec, tz) {
    var t = Date.UTC(year, +mo - 1, +d, +h, +mi, +sec);
    if (tz && tz !== "Z") {
      var sign = tz[0] === "+" ? 1 : -1;
      t -= sign * (parseInt(tz.slice(1, 3), 10) * 60 + parseInt(tz.slice(3, 5), 10)) * 60000;
    }
    return new Date(t);
  }

  /* ---------- X.509 names & certificates ---------- */
  var ATTR_NAMES = {
    "2.5.4.3": "CN", "2.5.4.10": "O", "2.5.4.11": "OU", "2.5.4.6": "C",
    "2.5.4.8": "ST", "2.5.4.7": "L", "2.5.4.5": "serialNumber",
    "1.2.840.113549.1.9.1": "emailAddress", "0.9.2342.19200300.100.1.25": "DC",
    "2.5.4.97": "organizationIdentifier", "2.5.4.4": "surname", "2.5.4.42": "givenName"
  };
  function parseName(node) {
    var attrs = {}, order = [];
    children(node).forEach(function (rdn) {
      children(rdn).forEach(function (atv) {
        var kv = children(atv);
        if (kv.length < 2) return;
        var oid = oidToString(kv[0]);
        var key = ATTR_NAMES[oid] || oid;
        var val = decodeString(kv[1]);
        if (!attrs[key]) attrs[key] = val;
        order.push(key + "=" + val);
      });
    });
    return { attrs: attrs, display: order.join(", ") };
  }

  async function parseCertificate(der) {
    var top = parseAsn1(der, 0);
    if (top.tag !== 16) throw new Error("cert_not_sequence");
    var parts = children(top);
    if (parts.length !== 3) throw new Error("cert_bad_structure");
    var tbs = parts[0], tbsParts = children(tbs);
    var i = 0, certVersion = 1;
    if (tbsParts[0].cls === 2 && tbsParts[0].tag === 0) { // version [0]
      i = 1;
      try { certVersion = children(tbsParts[0])[0].content()[0] + 1; } catch (e) { certVersion = 3; }
    }
    var serial = intHex(tbsParts[i]);
    var issuerNode = tbsParts[i + 2];
    var validity = children(tbsParts[i + 3]);
    var subjectNode = tbsParts[i + 4];
    var spkiNode = tbsParts[i + 5];
    var spkiParts = children(spkiNode);
    var spkiAlgParts = children(spkiParts[0]);
    var issuer = parseName(issuerNode), subject = parseName(subjectNode);
    var cert = {
      der: der.subarray(top.start, top.end),
      tbsRaw: tbs.raw(),
      serial: serial,
      issuerRaw: issuerNode.raw(), subjectRaw: subjectNode.raw(),
      issuer: issuer, subject: subject,
      notBefore: parseTime(validity[0]), notAfter: parseTime(validity[1]),
      spkiRaw: spkiNode.raw(),
      spkiAlg: oidToString(spkiAlgParts[0]),
      spkiAlgParams: spkiAlgParts[1] || null,
      sigAlg: oidToString(children(parts[1])[0]),
      sigAlgParams: children(parts[1])[1] || null,
      signature: bitStringBytes(parts[2]),
      isCA: false, ski: null, aki: null, keyUsageCertSign: null, aiaUrls: [],
      version: certVersion, publicKeyAlgorithm: null, publicKeyDetail: null,
      signatureAlgorithm: null
    };
    cert.publicKeyAlgorithm = {
      "1.2.840.113549.1.1.1": "RSA", "1.2.840.10045.2.1": "EC",
      "1.3.101.112": "Ed25519", "1.3.101.113": "Ed448",
      "1.2.840.10040.4.1": "DSA"
    }[cert.spkiAlg] || cert.spkiAlg;
    cert.signatureAlgorithm = {
      "1.2.840.113549.1.1.5": "SHA-1 with RSA", "1.2.840.113549.1.1.11": "SHA-256 with RSA",
      "1.2.840.113549.1.1.12": "SHA-384 with RSA", "1.2.840.113549.1.1.13": "SHA-512 with RSA",
      "1.2.840.113549.1.1.10": "RSASSA-PSS",
      "1.2.840.10045.4.3.2": "SHA-256 with ECDSA", "1.2.840.10045.4.3.3": "SHA-384 with ECDSA",
      "1.2.840.10045.4.3.4": "SHA-512 with ECDSA", "1.3.101.112": "Ed25519"
    }[cert.sigAlg] || cert.sigAlg;
    try {
      if (cert.spkiAlg === "1.2.840.113549.1.1.1") {
        var rsaSeq = parseAsn1(bitStringBytes(spkiParts[1]), 0);
        var modulus = children(rsaSeq)[0].content();
        while (modulus.length > 1 && modulus[0] === 0) modulus = modulus.subarray(1);
        var topBits = 0, topByte = modulus[0];
        while (topByte) { topBits++; topByte >>= 1; }
        cert.publicKeyDetail = ((modulus.length - 1) * 8 + topBits) + "-bit";
      } else if (cert.spkiAlg === "1.2.840.10045.2.1" && cert.spkiAlgParams) {
        var curveOid2 = oidToString(cert.spkiAlgParams);
        cert.publicKeyDetail = (typeof CURVES !== "undefined" && CURVES[curveOid2])
          ? CURVES[curveOid2].name : curveOid2;
      }
    } catch (e) { /* public key detail is display-only */ }
    // extensions [3]
    for (var j = i + 6; j < tbsParts.length; j++) {
      var extra = tbsParts[j];
      if (extra.cls === 2 && extra.tag === 3) {
        var extSeq = children(extra)[0];
        children(extSeq).forEach(function (ext) {
          var ep = children(ext);
          var oid = oidToString(ep[0]);
          var valNode = ep[ep.length - 1];
          try {
            var inner = parseAsn1(valNode.content(), 0);
            if (oid === "2.5.29.19") { // basicConstraints
              children(inner).forEach(function (x) { if (x.tag === 1) cert.isCA = x.content()[0] !== 0; });
            } else if (oid === "2.5.29.14") { // subjectKeyIdentifier
              cert.ski = hex(inner.content());
            } else if (oid === "2.5.29.35") { // authorityKeyIdentifier
              children(inner).forEach(function (x) { if (x.cls === 2 && x.tag === 0) cert.aki = hex(x.content()); });
            } else if (oid === "1.3.6.1.5.5.7.1.1") { // authorityInfoAccess: caIssuers URL
              children(inner).forEach(function (ad) {
                var ap = children(ad);
                if (ap.length >= 2 && oidToString(ap[0]) === "1.3.6.1.5.5.7.48.2" &&
                    ap[1].cls === 2 && ap[1].tag === 6) {
                  var url = decodeString(ap[1]).trim();
                  if (/^https?:\/\//i.test(url)) cert.aiaUrls.push(url);
                }
              });
            } else if (oid === "2.5.29.15") { // keyUsage: bit 5 = keyCertSign
              var kb = inner.content();
              if (kb.length > 1) cert.keyUsageCertSign = !!(kb[1] & 0x04);
            }
          } catch (e) { /* extension we cannot parse: ignore */ }
        });
      }
    }
    cert.fingerprint = await sha256Hex(cert.der);
    return cert;
  }

  /* ---------- algorithm tables ---------- */
  var DIGEST_OIDS = {
    "1.3.14.3.2.26": "SHA-1", "2.16.840.1.101.3.4.2.1": "SHA-256",
    "2.16.840.1.101.3.4.2.2": "SHA-384", "2.16.840.1.101.3.4.2.3": "SHA-512"
  };
  var SIG_DIGEST_OIDS = { // signature algorithm -> digest (when not carried separately)
    "1.2.840.113549.1.1.4": "MD5", "1.2.840.113549.1.1.5": "SHA-1",
    "1.2.840.113549.1.1.11": "SHA-256", "1.2.840.113549.1.1.12": "SHA-384",
    "1.2.840.113549.1.1.13": "SHA-512", "1.2.840.113549.1.1.14": "SHA-224",
    "1.2.840.10045.4.1": "SHA-1", "1.2.840.10045.4.3.1": "SHA-224",
    "1.2.840.10045.4.3.2": "SHA-256", "1.2.840.10045.4.3.3": "SHA-384",
    "1.2.840.10045.4.3.4": "SHA-512"
  };
  var CURVES = {
    "1.2.840.10045.3.1.7": { name: "P-256", size: 32 },
    "1.3.132.0.34": { name: "P-384", size: 48 },
    "1.3.132.0.35": { name: "P-521", size: 66 }
  };

  function parsePssParams(paramsNode) {
    var out = { hash: "SHA-1", saltLength: 20 };
    if (!paramsNode) return out;
    children(paramsNode).forEach(function (field) {
      var inner = children(field)[0];
      if (!inner) return;
      if (field.tag === 0) { var o = oidToString(children(inner)[0]); if (DIGEST_OIDS[o]) out.hash = DIGEST_OIDS[o]; }
      if (field.tag === 2) { var c = inner.content(), v = 0; for (var i = 0; i < c.length; i++) v = v * 256 + c[i]; out.saltLength = v; }
    });
    return out;
  }

  var keyCache = {};
  async function importPublicKey(cert, algParams) {
    var cacheKey = cert.fingerprint + "|" + JSON.stringify(algParams);
    if (keyCache[cacheKey]) return keyCache[cacheKey];
    var key = await subtle.importKey("spki", cert.spkiRaw, algParams, false, ["verify"]);
    keyCache[cacheKey] = key;
    return key;
  }


  /* Manual RSASSA-PKCS1-v1_5 verification fallback. Some Indian DSC
     signing software emits a DigestInfo whose AlgorithmIdentifier has
     NO NULL parameters (49 bytes for SHA-256 instead of the standard
     51). Adobe accepts it; strict WebCrypto verification rejects it,
     which made genuine birth/death certificates show a red cross.
     Here the RSA public operation is done with BigInt and the block
     is checked strictly otherwise: 00 01 FF..FF 00 DigestInfo, with
     the digest compared to the hash of the data. */
  var DIGEST_INFO_OIDS = {
    "SHA-1": "1.3.14.3.2.26", "SHA-224": "2.16.840.1.101.3.4.2.4",
    "SHA-256": "2.16.840.1.101.3.4.2.1", "SHA-384": "2.16.840.1.101.3.4.2.2",
    "SHA-512": "2.16.840.1.101.3.4.2.3", "MD5": "1.2.840.113549.2.5"
  };
  function bytesToBigInt(bytes) {
    var hexStr = hex(bytes);
    return hexStr ? BigInt("0x" + hexStr) : 0n;
  }
  function modPow(base, exp, mod) {
    var result = 1n;
    base = base % mod;
    while (exp > 0n) {
      if (exp & 1n) result = (result * base) % mod;
      exp >>= 1n;
      base = (base * base) % mod;
    }
    return result;
  }
  async function verifyRsaPkcs1Manual(cert, hashName, signature, data) {
    try {
      if (!DIGEST_INFO_OIDS[hashName]) return null;
      var spkiParts = children(parseAsn1(cert.spkiRaw, 0));
      var rsaSeq = parseAsn1(bitStringBytes(spkiParts[1]), 0);
      var rsaParts = children(rsaSeq);
      var modulus = bytesToBigInt(rsaParts[0].content());
      var exponent = bytesToBigInt(rsaParts[1].content());
      var k = Math.ceil(modulus.toString(16).length / 2);
      if (signature.length !== k) return false;
      var m = modPow(bytesToBigInt(signature), exponent, modulus);
      var block = new Uint8Array(k);
      var mHex = m.toString(16).padStart(k * 2, "0");
      for (var i = 0; i < k; i++) block[i] = parseInt(mHex.substr(i * 2, 2), 16);
      if (block[0] !== 0x00 || block[1] !== 0x01) return false;
      var sep = 2;
      while (sep < k && block[sep] === 0xff) sep++;
      if (sep < 10 || sep >= k || block[sep] !== 0x00) return false;
      var digestInfo = parseAsn1(block.subarray(sep + 1), 0);
      if (digestInfo.tag !== 16 || digestInfo.end !== k - sep - 1) return false;
      var diParts = children(digestInfo);
      if (diParts.length !== 2) return false;
      var algParts = children(diParts[0]);
      if (oidToString(algParts[0]) !== DIGEST_INFO_OIDS[hashName]) return false;
      if (algParts.length > 1 && algParts[1].tag !== 5) return false; // params must be NULL or absent
      var expected;
      if (hashName === "MD5") expected = md5(data);
      else if (hashName === "SHA-224") return null; // WebCrypto has no SHA-224
      else expected = new Uint8Array(await subtle.digest(hashName, data));
      return bytesEqual(diParts[1].content(), expected);
    } catch (e) { return null; }
  }

  /* Verify `signature` over `data` with cert's public key.
     sigAlgOid: from CMS SignerInfo or cert signatureAlgorithm.
     digestName: digest to use for RSA/ECDSA when sigAlg doesn't carry it.
     Returns true / false / null (algorithm not supported here). */
  async function verifyWithCert(cert, sigAlgOid, sigAlgParams, digestName, signature, data) {
    try {
      var key, params;
      if (cert.spkiAlg === "1.2.840.113549.1.1.1") { // RSA
        if (sigAlgOid === "1.2.840.113549.1.1.10") { // RSASSA-PSS
          var pss = parsePssParams(sigAlgParams);
          key = await importPublicKey(cert, { name: "RSA-PSS", hash: pss.hash });
          params = { name: "RSA-PSS", saltLength: pss.saltLength };
        } else {
          var hash = SIG_DIGEST_OIDS[sigAlgOid] || digestName;
          if (!hash) return null;
          if (hash === "SHA-224" || hash === "MD5") return await verifyRsaPkcs1Manual(cert, hash, signature, data);
          key = await importPublicKey(cert, { name: "RSASSA-PKCS1-v1_5", hash: hash });
          params = { name: "RSASSA-PKCS1-v1_5" };
          var strictOk = await subtle.verify(params, key, signature, data);
          if (strictOk) return true;
          // Genuine Indian DSC signatures may carry a DigestInfo with
          // absent NULL parameters; check the block manually before
          // calling the signature invalid.
          var manualOk = await verifyRsaPkcs1Manual(cert, hash, signature, data);
          return manualOk === true ? true : false;
        }
        return await subtle.verify(params, key, signature, data);
      }
      if (cert.spkiAlg === "1.2.840.10045.2.1") { // EC
        var curveOid = cert.spkiAlgParams ? oidToString(cert.spkiAlgParams) : "";
        var curve = CURVES[curveOid];
        if (!curve) return null;
        var ehash = SIG_DIGEST_OIDS[sigAlgOid] || digestName;
        if (!ehash || ehash === "SHA-224") return null;
        key = await importPublicKey(cert, { name: "ECDSA", namedCurve: curve.name });
        // ECDSA signature in CMS/X.509 is SEQUENCE of two INTEGERs -> raw r||s
        var seq = parseAsn1(signature, 0), ints = children(seq);
        if (ints.length !== 2) return false;
        var raw = new Uint8Array(curve.size * 2);
        [0, 1].forEach(function (k) {
          var v = ints[k].content();
          while (v.length > curve.size && v[0] === 0) v = v.subarray(1);
          raw.set(v, k * curve.size + (curve.size - v.length));
        });
        return await subtle.verify({ name: "ECDSA", hash: ehash }, key, raw, data);
      }
      if (cert.spkiAlg === "1.3.101.112") { // Ed25519
        key = await importPublicKey(cert, { name: "Ed25519" });
        return await subtle.verify({ name: "Ed25519" }, key, signature, data);
      }
      return null;
    } catch (e) {
      // Key-import / algorithm problems mean "cannot check here",
      // never "signature invalid".
      return null;
    }
  }

  /* ---------- CMS SignedData ---------- */
  function parseCms(der) {
    var top = parseAsn1(der, 0); // trailing zero padding in /Contents is ignored
    var parts = children(top);
    var contentType = oidToString(parts[0]);
    if (contentType !== "1.2.840.113549.1.7.2") throw new Error("cms_not_signed_data");
    var signedData = children(children(parts[1])[0]);
    var idx = 0;
    idx++; // version
    idx++; // digestAlgorithms SET
    var encap = children(signedData[idx++]);
    var eContentType = oidToString(encap[0]);
    var eContent = null;
    if (encap[1]) { // [0] EXPLICIT OCTET STRING (adbe.pkcs7.sha1 carries the document hash here)
      try { eContent = children(encap[1])[0].content(); } catch (e) { eContent = null; }
    }
    var certNodes = [], signerInfoNodes = [];
    for (; idx < signedData.length; idx++) {
      var node = signedData[idx];
      if (node.cls === 2 && node.tag === 0) {
        // certificates [0] IMPLICIT: children are certs (or other choices)
        var off = node.contentStart;
        while (off < node.end) {
          var c = parseAsn1(node.bytes, off);
          if (c.cls === 0 && c.tag === 16) certNodes.push(c.raw());
          off = c.end;
        }
      } else if (node.cls === 0 && node.tag === 17) {
        signerInfoNodes = children(node);
      }
    }
    return { eContentType: eContentType, eContent: eContent, certDers: certNodes, signerInfos: signerInfoNodes };
  }

  function parseSignerInfo(node) {
    var p = children(node), i = 0;
    i++; // version
    var sid = p[i++];
    var sidInfo = {};
    if (sid.cls === 2 && sid.tag === 0) sidInfo.ski = hex(sid.content());
    else {
      var sidParts = children(sid);
      sidInfo.issuerRaw = sidParts[0].raw();
      sidInfo.serial = intHex(sidParts[1]);
    }
    var digestAlg = oidToString(children(p[i++])[0]);
    var signedAttrs = null;
    if (p[i] && p[i].cls === 2 && p[i].tag === 0) signedAttrs = p[i++];
    var sigAlgParts = children(p[i++]);
    var sigAlg = oidToString(sigAlgParts[0]);
    var sigAlgParams = sigAlgParts[1] || null;
    var signature = p[i++].content();
    var attrs = {}, unsignedAttrs = {};
    if (signedAttrs) {
      children(signedAttrs).forEach(function (attr) {
        var ap = children(attr);
        attrs[oidToString(ap[0])] = children(ap[1]);
      });
    }
    if (p[i] && p[i].cls === 2 && p[i].tag === 1) { // unsignedAttrs [1]
      children(p[i]).forEach(function (attr) {
        var ap = children(attr);
        unsignedAttrs[oidToString(ap[0])] = children(ap[1]);
      });
    }
    return {
      sid: sidInfo, digestAlg: digestAlg, signedAttrs: signedAttrs,
      sigAlg: sigAlg, sigAlgParams: sigAlgParams, signature: signature,
      attrs: attrs, unsignedAttrs: unsignedAttrs
    };
  }

  /* ---------- PDF signature dictionaries ---------- */
  function pdfDictString(winText, key) {
    var re = new RegExp("/" + key + "\\s*(\\((?:\\\\.|[^\\\\()])*\\)|<([0-9A-Fa-f\\s]+)>)");
    var m = winText.match(re);
    if (!m) return null;
    if (m[2]) { // hex string, usually UTF-16BE with BOM
      var hexs = m[2].replace(/\s+/g, ""), bytes = [];
      for (var i = 0; i + 1 < hexs.length; i += 2) bytes.push(parseInt(hexs.substr(i, 2), 16));
      try {
        if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder("utf-16be").decode(new Uint8Array(bytes.slice(2)));
        return new TextDecoder("utf-8").decode(new Uint8Array(bytes));
      } catch (e) { return null; }
    }
    var raw = m[1].slice(1, -1).replace(/\\([nrtbf()\\])/g, function (_, c) {
      return { n: "\n", r: "\r", t: "\t", b: "\b", f: "\f", "(": "(", ")": ")", "\\": "\\" }[c];
    }).replace(/\\[0-7]{1,3}/g, function (o) { return String.fromCharCode(parseInt(o.slice(1), 8)); });
    if (raw.charCodeAt(0) === 0xfe && raw.charCodeAt(1) === 0xff) {
      var out = "";
      for (var j = 2; j + 1 < raw.length; j += 2) out += String.fromCharCode(raw.charCodeAt(j) * 256 + raw.charCodeAt(j + 1));
      return out;
    }
    return raw;
  }

  /* Signature dictionary text (/Reason, /Location, /Name, /ContactInfo).
     In a password-protected PDF these strings are ENCRYPTED like /M;
     decoding the raw bytes prints ciphertext gibberish on the badge
     (e-PAN). So: keep raw bytes, decrypt with the file key when the
     password is known, and only ever surface clean printable text. */
  function cleanSigText(s) {
    if (s == null) return null;
    s = String(s).replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();
    if (!s || s.length > 200) return null;
    if (!/^[\p{L}\p{M}\p{N} .,\-\/():;'"&+@#%₹_]+$/u.test(s)) return null;
    var letters = (s.match(/[\p{L}\p{M}]/gu) || []).length;
    var nonSpace = s.replace(/ /g, "").length;
    if (!letters || letters / nonSpace < 0.35) return null;
    return s;
  }
  function decodePdfTextBytes(bytes) {
    if (!bytes || !bytes.length) return null;
    if (bytes[0] === 0xfe && bytes[1] === 0xff) {
      try { return new TextDecoder("utf-16be").decode(bytes.subarray(2)); } catch (e) { return null; }
    }
    if (bytes[0] === 0xff && bytes[1] === 0xfe) {
      try { return new TextDecoder("utf-16le").decode(bytes.subarray(2)); } catch (e) { return null; }
    }
    try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); }
    catch (e) { return latin1(bytes); }
  }
  function pdfDictStringBytes(winText, key) {
    var re = new RegExp("/" + key + "(?![A-Za-z0-9])\\s*", "g"), m;
    while ((m = re.exec(winText)) !== null) {
      var parsed = pdfStringBytesAt(winText, m.index + m[0].length);
      if (parsed) return parsed.bytes;
    }
    return null;
  }
  function sigTextFields(winText) {
    var out = {};
    [["name", "Name"], ["reason", "Reason"], ["location", "Location"], ["contactInfo", "ContactInfo"]]
      .forEach(function (pair) {
        var bytes = pdfDictStringBytes(winText, pair[1]);
        out[pair[0]] = bytes ? cleanSigText(decodePdfTextBytes(bytes)) : null;
        out[pair[0] + "Bytes"] = bytes;
      });
    if (!out.name) {
      var tb = pdfDictStringBytes(winText, "T");
      out.name = tb ? cleanSigText(decodePdfTextBytes(tb)) : null;
      out.nameBytes = tb;
    }
    return out;
  }
  /* ---------- signature date (/M) extraction ----------
     The badge date comes from the signature dictionary's /M entry
     (Adobe shows the same). The dictionary can be large (/Prop_Build,
     /Reference, ...), /M can be a hex string or an indirect reference,
     and in a password-protected PDF (e-Aadhaar) the /M string itself
     is encrypted, so its raw bytes are kept for decryption once the
     user has entered the password. */
  function latin1(bytes) {
    var s = "";
    for (var i = 0; i < bytes.length; i += 0x8000) {
      s += String.fromCharCode.apply(null, bytes.subarray(i, Math.min(i + 0x8000, bytes.length)));
    }
    return s;
  }
  function pdfStringBytesAt(text, idx) {
    // Parse a PDF literal (...) or hex <...> string at idx -> raw bytes
    if (text[idx] === "(") {
      var out = [], depth = 1, i = idx + 1;
      while (i < text.length && depth > 0) {
        var ch = text[i++];
        if (ch === "\\") {
          var n = text[i++];
          if (n === "n") out.push(10);
          else if (n === "r") out.push(13);
          else if (n === "t") out.push(9);
          else if (n === "b") out.push(8);
          else if (n === "f") out.push(12);
          else if (n === "(" || n === ")" || n === "\\") out.push(n.charCodeAt(0));
          else if (n >= "0" && n <= "7") {
            var oct = n;
            while (oct.length < 3 && text[i] >= "0" && text[i] <= "7") oct += text[i++];
            out.push(parseInt(oct, 8) & 0xff);
          } else if (n === "\r") { if (text[i] === "\n") i++; }
          else if (n !== "\n" && n !== undefined) out.push(n.charCodeAt(0));
        } else if (ch === "(") { depth++; out.push(40); }
        else if (ch === ")") { depth--; if (depth > 0) out.push(41); }
        else out.push(ch.charCodeAt(0) & 0xff);
      }
      return { bytes: new Uint8Array(out), end: i };
    }
    if (text[idx] === "<" && text[idx + 1] !== "<") {
      var end = text.indexOf(">", idx);
      if (end < 0) return null;
      var hexs = text.slice(idx + 1, end).replace(/\s+/g, "");
      if (hexs.length % 2) hexs += "0";
      var bytes = new Uint8Array(hexs.length / 2);
      for (var k = 0; k < bytes.length; k++) bytes[k] = parseInt(hexs.substr(k * 2, 2), 16);
      return { bytes: bytes, end: end + 1 };
    }
    return null;
  }
  function enclosingDict(text, posBefore, posAfter) {
    // Text of the << ... >> dictionary enclosing the gap between
    // posBefore and posAfter (the /Contents hex sits in that gap).
    var depth = 0, i, start = -1, end = -1, limit = 400000;
    for (i = posBefore - 1; i >= 1 && posBefore - i < limit; i--) {
      var two = text.substr(i - 1, 2);
      if (two === ">>") { depth++; i--; }
      else if (two === "<<") {
        if (depth === 0) { start = i - 1; break; }
        depth--; i--;
      }
    }
    depth = 0;
    for (i = posAfter; i + 1 < text.length && i - posAfter < limit; i++) {
      var two2 = text.substr(i, 2);
      if (two2 === "<<") { depth++; i++; }
      else if (two2 === ">>") {
        if (depth === 0) { end = i + 2; break; }
        depth--; i++;
      }
    }
    if (start < 0 || end < 0) return null;
    return { start: start, end: end,
             text: text.slice(start, posBefore) + " " + text.slice(posAfter, end) };
  }
  function cleanPdfDateString(s) {
    if (!s) return null;
    s = String(s).trim().replace(/^D:/, "").trim();
    return /^\d{4}(\d{2}(\d{2}(\d{2}(\d{2}(\d{2})?)?)?)?)?/.test(s) ? s : null;
  }
  function sigDateFromDict(dictText, fullText) {
    // -> { date: "20240116055937+05'30'" | null, rawBytes: Uint8Array | null }
    var re = /\/M(?![A-Za-z0-9])\s*/g, m;
    while ((m = re.exec(dictText)) !== null) {
      var idx = m.index + m[0].length;
      var parsed = pdfStringBytesAt(dictText, idx);
      if (parsed) {
        return { date: cleanPdfDateString(latin1(parsed.bytes)), rawBytes: parsed.bytes };
      }
      var ref = dictText.slice(idx, idx + 24).match(/^(\d+)\s+(\d+)\s+R/);
      if (ref && fullText) {
        var objRe = new RegExp("(?:^|[^0-9])" + ref[1] + "\\s+" + ref[2] + "\\s+obj\\s*");
        var om = objRe.exec(fullText);
        if (om) {
          var p2 = pdfStringBytesAt(fullText, om.index + om[0].length);
          if (p2) return { date: cleanPdfDateString(latin1(p2.bytes)), rawBytes: p2.bytes };
        }
      }
    }
    return { date: null, rawBytes: null };
  }
  function parsePdfDate(s) {
    // PDF date: D:YYYYMMDDHHmmSS+05'30' (parts after the year optional)
    if (!s) return null;
    var m = String(s).trim().replace(/^D:/, "").match(
      /^(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?\s*(Z|[+-]\d{2}(?:'?\d{2}'?)?)?/);
    if (!m) return null;
    var t = Date.UTC(+m[1], +(m[2] || 1) - 1, +(m[3] || 1), +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
    if (m[7] && m[7] !== "Z") {
      var tz = m[7].replace(/'/g, "");
      var sign = tz[0] === "+" ? 1 : -1;
      t -= sign * (parseInt(tz.slice(1, 3), 10) * 60 + parseInt(tz.slice(3, 5) || "0", 10)) * 60000;
    } else if (!m[7]) {
      t -= 330 * 60000; // no zone written: Indian documents mean IST
    }
    var d = new Date(t);
    return isNaN(d) ? null : d;
  }

  /* ---------- PDF standard security handler (date string only) ----------
     In a password-protected PDF every string is encrypted, including
     the signature dictionary's /M date. WebCrypto has no MD5/RC4 and
     no raw (unpadded) AES, so the small primitives are implemented
     here. This is used ONLY to decrypt that one date string after the
     user enters the password; failure simply leaves the date out. */
  function md5(input) {
    var S = [7,12,17,22,7,12,17,22,7,12,17,22,7,12,17,22,
             5,9,14,20,5,9,14,20,5,9,14,20,5,9,14,20,
             4,11,16,23,4,11,16,23,4,11,16,23,4,11,16,23,
             6,10,15,21,6,10,15,21,6,10,15,21,6,10,15,21];
    var K = [0xd76aa478,0xe8c7b756,0x242070db,0xc1bdceee,0xf57c0faf,0x4787c62a,0xa8304613,0xfd469501,
             0x698098d8,0x8b44f7af,0xffff5bb1,0x895cd7be,0x6b901122,0xfd987193,0xa679438e,0x49b40821,
             0xf61e2562,0xc040b340,0x265e5a51,0xe9b6c7aa,0xd62f105d,0x02441453,0xd8a1e681,0xe7d3fbc8,
             0x21e1cde6,0xc33707d6,0xf4d50d87,0x455a14ed,0xa9e3e905,0xfcefa3f8,0x676f02d9,0x8d2a4c8a,
             0xfffa3942,0x8771f681,0x6d9d6122,0xfde5380c,0xa4beea44,0x4bdecfa9,0xf6bb4b60,0xbebfbc70,
             0x289b7ec6,0xeaa127fa,0xd4ef3085,0x04881d05,0xd9d4d039,0xe6db99e5,0x1fa27cf8,0xc4ac5665,
             0xf4292244,0x432aff97,0xab9423a7,0xfc93a039,0x655b59c3,0x8f0ccc92,0xffeff47d,0x85845dd1,
             0x6fa87e4f,0xfe2ce6e0,0xa3014314,0x4e0811a1,0xf7537e82,0xbd3af235,0x2ad7d2bb,0xeb86d391];
    var len = input.length;
    var padded = new Uint8Array(((len + 9 + 63) >> 6) << 6);
    padded.set(input);
    padded[len] = 0x80;
    var bits = len * 8;
    for (var b = 0; b < 8; b++) padded[padded.length - 8 + b] = Math.floor(bits / Math.pow(2, b * 8)) & 0xff;
    var a0 = 0x67452301, b0 = -0x10325477, c0 = -0x67452302, d0 = 0x10325476;
    var M = new Int32Array(16);
    for (var off = 0; off < padded.length; off += 64) {
      for (var j = 0; j < 16; j++) {
        M[j] = padded[off + j * 4] | (padded[off + j * 4 + 1] << 8) |
               (padded[off + j * 4 + 2] << 16) | (padded[off + j * 4 + 3] << 24);
      }
      var A = a0, B = b0, C = c0, D = d0;
      for (var i = 0; i < 64; i++) {
        var F, g;
        if (i < 16) { F = (B & C) | (~B & D); g = i; }
        else if (i < 32) { F = (D & B) | (~D & C); g = (5 * i + 1) % 16; }
        else if (i < 48) { F = B ^ C ^ D; g = (3 * i + 5) % 16; }
        else { F = C ^ (B | ~D); g = (7 * i) % 16; }
        F = (F + A + K[i] + M[g]) | 0;
        A = D; D = C; C = B;
        B = (B + ((F << S[i]) | (F >>> (32 - S[i])))) | 0;
      }
      a0 = (a0 + A) | 0; b0 = (b0 + B) | 0; c0 = (c0 + C) | 0; d0 = (d0 + D) | 0;
    }
    var out = new Uint8Array(16);
    [a0, b0, c0, d0].forEach(function (v, vi) {
      for (var b2 = 0; b2 < 4; b2++) out[vi * 4 + b2] = (v >> (b2 * 8)) & 0xff;
    });
    return out;
  }
  function rc4(key, data) {
    var s = new Uint8Array(256), i, j = 0;
    for (i = 0; i < 256; i++) s[i] = i;
    for (i = 0; i < 256; i++) {
      j = (j + s[i] + key[i % key.length]) & 0xff;
      var t = s[i]; s[i] = s[j]; s[j] = t;
    }
    var out = new Uint8Array(data.length), a = 0, b = 0;
    for (i = 0; i < data.length; i++) {
      a = (a + 1) & 0xff; b = (b + s[a]) & 0xff;
      var t2 = s[a]; s[a] = s[b]; s[b] = t2;
      out[i] = data[i] ^ s[(s[a] + s[b]) & 0xff];
    }
    return out;
  }
  var AES_SBOX = null, AES_INV = null;
  function aesTables() {
    if (AES_SBOX) return;
    var p = 1, q = 1, sbox = new Uint8Array(256), inv = new Uint8Array(256);
    do {
      p = p ^ ((p << 1) & 0xff) ^ (p & 0x80 ? 0x1b : 0);
      q ^= (q << 1) & 0xff; q ^= (q << 2) & 0xff; q ^= (q << 4) & 0xff;
      q &= 0xff;
      if (q & 0x80) q ^= 0x09;
      q &= 0xff;
      var x = q, s = q;
      for (var i = 0; i < 4; i++) { x = ((x << 1) | (x >> 7)) & 0xff; s ^= x; }
      s ^= 0x63;
      sbox[p] = s; inv[s] = p;
    } while (p !== 1);
    sbox[0] = 0x63; inv[0x63] = 0;
    AES_SBOX = sbox; AES_INV = inv;
  }
  function aesExpandKey(key) {
    aesTables();
    var Nk = key.length / 4, Nr = Nk + 6;
    var w = new Uint8Array(16 * (Nr + 1));
    w.set(key);
    var rcon = 1;
    for (var i = Nk; i < 4 * (Nr + 1); i++) {
      var t = [w[(i - 1) * 4], w[(i - 1) * 4 + 1], w[(i - 1) * 4 + 2], w[(i - 1) * 4 + 3]];
      if (i % Nk === 0) {
        t = [AES_SBOX[t[1]] ^ rcon, AES_SBOX[t[2]], AES_SBOX[t[3]], AES_SBOX[t[0]]];
        rcon = ((rcon << 1) ^ (rcon & 0x80 ? 0x1b : 0)) & 0xff;
      } else if (Nk > 6 && i % Nk === 4) {
        t = [AES_SBOX[t[0]], AES_SBOX[t[1]], AES_SBOX[t[2]], AES_SBOX[t[3]]];
      }
      for (var j = 0; j < 4; j++) w[i * 4 + j] = w[(i - Nk) * 4 + j] ^ t[j];
    }
    return { w: w, Nr: Nr };
  }
  function aesXtime(a) { return ((a << 1) ^ (a & 0x80 ? 0x1b : 0)) & 0xff; }
  function aesMul(a, b) {
    var r = 0;
    while (b) { if (b & 1) r ^= a; a = aesXtime(a); b >>= 1; }
    return r;
  }
  function aesBlock(expanded, block, decrypt) {
    var w = expanded.w, Nr = expanded.Nr;
    var st = new Uint8Array(16);
    var i, r, c;
    function addKey(round) {
      for (i = 0; i < 16; i++) st[i] ^= w[round * 16 + i];
    }
    function sub(inv) {
      for (i = 0; i < 16; i++) st[i] = inv ? AES_INV[st[i]] : AES_SBOX[st[i]];
    }
    function shift(inv) {
      var old = st.slice();
      for (r = 0; r < 4; r++) for (c = 0; c < 4; c++) {
        var src = inv ? (c - r + 4) % 4 : (c + r) % 4;
        st[r + 4 * c] = old[r + 4 * src];
      }
    }
    function mix(inv) {
      for (c = 0; c < 4; c++) {
        var a = [st[4 * c], st[4 * c + 1], st[4 * c + 2], st[4 * c + 3]];
        if (!inv) {
          st[4 * c]     = aesMul(a[0], 2) ^ aesMul(a[1], 3) ^ a[2] ^ a[3];
          st[4 * c + 1] = a[0] ^ aesMul(a[1], 2) ^ aesMul(a[2], 3) ^ a[3];
          st[4 * c + 2] = a[0] ^ a[1] ^ aesMul(a[2], 2) ^ aesMul(a[3], 3);
          st[4 * c + 3] = aesMul(a[0], 3) ^ a[1] ^ a[2] ^ aesMul(a[3], 2);
        } else {
          st[4 * c]     = aesMul(a[0], 14) ^ aesMul(a[1], 11) ^ aesMul(a[2], 13) ^ aesMul(a[3], 9);
          st[4 * c + 1] = aesMul(a[0], 9) ^ aesMul(a[1], 14) ^ aesMul(a[2], 11) ^ aesMul(a[3], 13);
          st[4 * c + 2] = aesMul(a[0], 13) ^ aesMul(a[1], 9) ^ aesMul(a[2], 14) ^ aesMul(a[3], 11);
          st[4 * c + 3] = aesMul(a[0], 11) ^ aesMul(a[1], 13) ^ aesMul(a[2], 9) ^ aesMul(a[3], 14);
        }
      }
    }
    st.set(block.subarray(0, 16));
    if (!decrypt) {
      addKey(0);
      for (var round = 1; round < Nr; round++) { sub(false); shift(false); mix(false); addKey(round); }
      sub(false); shift(false); addKey(Nr);
    } else {
      addKey(Nr);
      for (var round2 = Nr - 1; round2 >= 1; round2--) { shift(true); sub(true); addKey(round2); mix(true); }
      shift(true); sub(true); addKey(0);
    }
    return st;
  }
  function aesCbc(key, iv, data, decrypt) {
    var expanded = aesExpandKey(key);
    var out = new Uint8Array(data.length - (data.length % 16));
    var prev = iv;
    for (var off = 0; off < out.length; off += 16) {
      var block = data.subarray(off, off + 16);
      if (!decrypt) {
        var x = new Uint8Array(16);
        for (var i = 0; i < 16; i++) x[i] = block[i] ^ prev[i];
        var enc = aesBlock(expanded, x, false);
        out.set(enc, off);
        prev = enc;
      } else {
        var dec = aesBlock(expanded, block, true);
        for (var j = 0; j < 16; j++) dec[j] ^= prev[j];
        out.set(dec, off);
        prev = block;
      }
    }
    return out;
  }
  function pkcs7Unpad(data) {
    if (!data.length) return data;
    var n = data[data.length - 1];
    if (n < 1 || n > 16 || n > data.length) return data;
    for (var i = 1; i <= n; i++) if (data[data.length - i] !== n) return data;
    return data.subarray(0, data.length - n);
  }
  var PDF_PWD_PADDING = new Uint8Array([
    0x28,0xbf,0x4e,0x5e,0x4e,0x75,0x8a,0x41,0x64,0x00,0x4e,0x56,0xff,0xfa,0x01,0x08,
    0x2e,0x2e,0x00,0xb6,0xd0,0x68,0x3e,0x80,0x2f,0x0c,0xa9,0xfe,0x64,0x53,0x69,0x7a]);
  function parseEncryptDict(text) {
    var dictText = null;
    var refs = [], m, re = /\/Encrypt\s+(\d+)\s+(\d+)\s+R/g;
    while ((m = re.exec(text)) !== null) refs.push(m);
    if (refs.length) {
      var last = refs[refs.length - 1];
      var objRe = new RegExp("(?:^|[^0-9])" + last[1] + "\\s+" + last[2] + "\\s+obj\\b", "g");
      var om, found = null;
      while ((om = objRe.exec(text)) !== null) found = om;
      if (found) {
        var endObj = text.indexOf("endobj", found.index);
        if (endObj > found.index) dictText = text.slice(found.index, endObj);
      }
    }
    if (!dictText) {
      var inline = /\/Encrypt\s*<</.exec(text);
      if (inline) {
        var bounds = enclosingDict(text, inline.index + inline[0].length, inline.index + inline[0].length);
        if (bounds) dictText = bounds.text;
      }
    }
    if (!dictText || !/\/Filter\s*\/Standard/.test(dictText)) return null;
    if (/\/StrF\s*\/Identity/.test(dictText)) return null; // strings stored plain
    function intField(key) {
      var mm = dictText.match(new RegExp("/" + key + "(?![A-Za-z0-9])\\s+(-?\\d+)"));
      return mm ? parseInt(mm[1], 10) : null;
    }
    function stringField(key) {
      var mm = new RegExp("/" + key + "(?![A-Za-z0-9])\\s*").exec(dictText);
      if (!mm) return null;
      var parsed = pdfStringBytesAt(dictText, mm.index + mm[0].length);
      return parsed ? parsed.bytes : null;
    }
    var cfm = dictText.match(/\/CFM\s*\/([A-Za-z0-9]+)/);
    var id = null, idRe = /\/ID\s*\[\s*<([0-9A-Fa-f\s]+)>/g, idm;
    while ((idm = idRe.exec(text)) !== null) {
      var hexs = idm[1].replace(/\s+/g, "");
      if (hexs.length % 2) hexs += "0";
      id = new Uint8Array(hexs.length / 2);
      for (var i = 0; i < id.length; i++) id[i] = parseInt(hexs.substr(i * 2, 2), 16);
    }
    var lengthVal = intField("Length");
    return {
      V: intField("V") || 0, R: intField("R") || 0,
      lengthBits: lengthVal ? (lengthVal <= 32 ? lengthVal * 8 : lengthVal) : 40,
      P: intField("P") || 0,
      encryptMetadata: !/\/EncryptMetadata\s+false/.test(dictText),
      cfm: cfm ? cfm[1] : null,
      O: stringField("O"), U: stringField("U"),
      OE: stringField("OE"), UE: stringField("UE"),
      id: id
    };
  }
  function padPassword(pwBytes) {
    var out = new Uint8Array(32);
    out.set(pwBytes.subarray(0, 32));
    if (pwBytes.length < 32) out.set(PDF_PWD_PADDING.subarray(0, 32 - pwBytes.length), pwBytes.length);
    return out;
  }
  function fileKeyFromUserPassword(enc, pwBytes) {
    var keyLen = Math.max(5, Math.min(16, Math.floor(enc.lengthBits / 8)));
    var pBytes = new Uint8Array(4);
    var p = enc.P | 0;
    for (var i = 0; i < 4; i++) pBytes[i] = (p >> (i * 8)) & 0xff;
    var parts = [padPassword(pwBytes), enc.O, pBytes, enc.id || new Uint8Array(0)];
    if (enc.R >= 4 && !enc.encryptMetadata) parts.push(new Uint8Array([0xff, 0xff, 0xff, 0xff]));
    var digest = md5(concatBytes(parts));
    if (enc.R >= 3) {
      for (var n = 0; n < 50; n++) digest = md5(digest.subarray(0, keyLen));
    }
    return digest.subarray(0, keyLen);
  }
  function checkUserPassword(enc, fileKey) {
    if (!enc.U) return false;
    if (enc.R === 2) return bytesEqual(rc4(fileKey, PDF_PWD_PADDING), enc.U.subarray(0, 32));
    var val = md5(concatBytes([PDF_PWD_PADDING, enc.id || new Uint8Array(0)]));
    var data = rc4(fileKey, val);
    for (var i = 1; i <= 19; i++) {
      var k = new Uint8Array(fileKey.length);
      for (var j = 0; j < fileKey.length; j++) k[j] = fileKey[j] ^ i;
      data = rc4(k, data);
    }
    return bytesEqual(data, enc.U.subarray(0, 16));
  }
  function userPasswordFromOwner(enc, pwBytes) {
    var keyLen = Math.max(5, Math.min(16, Math.floor(enc.lengthBits / 8)));
    var digest = md5(padPassword(pwBytes));
    if (enc.R >= 3) for (var n = 0; n < 50; n++) digest = md5(digest);
    var ownerKey = digest.subarray(0, enc.R === 2 ? 5 : keyLen);
    var data = enc.O.subarray(0, 32);
    if (enc.R === 2) return rc4(ownerKey, data);
    for (var i = 19; i >= 0; i--) {
      var k = new Uint8Array(ownerKey.length);
      for (var j = 0; j < ownerKey.length; j++) k[j] = ownerKey[j] ^ i;
      data = rc4(k, data);
    }
    return data; // padded user password
  }
  async function hashR5R6(enc, pwBytes, salt, udata) {
    var k = new Uint8Array(await subtle.digest("SHA-256", concatBytes([pwBytes, salt, udata])));
    if (enc.R < 6) return k;
    var count = 0;
    while (true) {
      count++;
      var k1base = concatBytes([pwBytes, k, udata]);
      var k1 = new Uint8Array(k1base.length * 64);
      for (var i = 0; i < 64; i++) k1.set(k1base, i * k1base.length);
      var e = aesCbc(k.subarray(0, 16), k.subarray(16, 32), k1, false);
      var sum = 0;
      for (var j = 0; j < 16; j++) sum += e[j];
      var alg = ["SHA-256", "SHA-384", "SHA-512"][sum % 3];
      k = new Uint8Array(await subtle.digest(alg, e));
      if (count >= 64 && e[e.length - 1] <= count - 32) break;
    }
    return k.subarray(0, 32);
  }
  async function deriveFileKey(enc, password) {
    // -> Uint8Array file key, or null when the password does not match
    if (!enc || !enc.O || !enc.U) return null;
    if (enc.R >= 5) {
      var pw = new TextEncoder().encode(String(password).normalize("NFKC")).subarray(0, 127);
      var zeroIv = new Uint8Array(16);
      if (enc.UE && enc.U.length >= 48) {
        var uh = await hashR5R6(enc, pw, enc.U.subarray(32, 40), new Uint8Array(0));
        if (bytesEqual(uh, enc.U.subarray(0, 32))) {
          var uk = await hashR5R6(enc, pw, enc.U.subarray(40, 48), new Uint8Array(0));
          return aesCbc(uk, zeroIv, enc.UE.subarray(0, 32), true);
        }
      }
      if (enc.OE && enc.O.length >= 48) {
        var oh = await hashR5R6(enc, pw, enc.O.subarray(32, 40), enc.U.subarray(0, 48));
        if (bytesEqual(oh, enc.O.subarray(0, 32))) {
          var ok = await hashR5R6(enc, pw, enc.O.subarray(40, 48), enc.U.subarray(0, 48));
          return aesCbc(ok, zeroIv, enc.OE.subarray(0, 32), true);
        }
      }
      return null;
    }
    var pwLatin = new Uint8Array(String(password).length);
    for (var i = 0; i < pwLatin.length; i++) pwLatin[i] = String(password).charCodeAt(i) & 0xff;
    var key = fileKeyFromUserPassword(enc, pwLatin);
    if (checkUserPassword(enc, key)) return key;
    var userPw = userPasswordFromOwner(enc, pwLatin);
    key = fileKeyFromUserPassword(enc, userPw);
    if (checkUserPassword(enc, key)) return key;
    return null;
  }
  function decryptPdfString(enc, fileKey, objNum, objGen, data) {
    if (!data || !data.length) return null;
    if (enc.R >= 5 || enc.cfm === "AESV3") {
      if (data.length < 32) return null;
      return pkcs7Unpad(aesCbc(fileKey, data.subarray(0, 16), data.subarray(16), true));
    }
    if (objNum == null) return null;
    var salt = enc.cfm === "AESV2" ? new Uint8Array([0x73, 0x41, 0x6c, 0x54]) : new Uint8Array(0);
    var objBytes = new Uint8Array([
      objNum & 0xff, (objNum >> 8) & 0xff, (objNum >> 16) & 0xff,
      (objGen || 0) & 0xff, ((objGen || 0) >> 8) & 0xff]);
    var digest = md5(concatBytes([fileKey, objBytes, salt]));
    var objKey = digest.subarray(0, Math.min(fileKey.length + 5, 16));
    if (enc.cfm === "AESV2") {
      if (data.length < 32) return null;
      return pkcs7Unpad(aesCbc(objKey, data.subarray(0, 16), data.subarray(16), true));
    }
    return rc4(objKey, data);
  }

  function extractPdfSignatures(bytes) {
    var text = "";
    var CH = 0x8000;
    for (var i = 0; i < bytes.length; i += CH) {
      text += String.fromCharCode.apply(null, bytes.subarray(i, Math.min(i + CH, bytes.length)));
    }
    var sigs = [], seen = {};
    var re = /\/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]/g, m;
    while ((m = re.exec(text)) !== null) {
      var a = +m[1], b = +m[2], c = +m[3], d = +m[4];
      if (a + b > bytes.length || c + d > bytes.length || c < a + b) continue;
      var gapStart = a + b, gapEnd = c;
      if (seen[gapStart]) continue;
      // The gap between the two ranges holds the hex /Contents <...>
      var gap = text.slice(gapStart, gapEnd);
      var hexMatch = gap.match(/<([0-9A-Fa-f\s]+)>/);
      var contentsHex = null;
      if (hexMatch) contentsHex = hexMatch[1].replace(/\s+/g, "");
      if (!contentsHex || contentsHex.length < 32) {
        // Fallback: look for /Contents <hex> near the ByteRange
        var win = text.slice(Math.max(0, m.index - 4000), m.index + 4000);
        var cm = win.match(/\/Contents\s*<([0-9A-Fa-f\s]{64,})>/);
        if (cm) contentsHex = cm[1].replace(/\s+/g, "");
      }
      if (!contentsHex) continue;
      seen[gapStart] = true;
      if (contentsHex.length % 2) contentsHex += "0";
      var cms = new Uint8Array(contentsHex.length / 2);
      for (var k = 0; k < cms.length; k++) cms[k] = parseInt(contentsHex.substr(k * 2, 2), 16);
      var winText = text.slice(Math.max(0, gapStart - 4000), gapStart) + " " +
        text.slice(gapEnd, gapEnd + 4000);
      var sub = winText.match(/\/SubFilter\s*\/([A-Za-z0-9_.]+)/);
      var dict = enclosingDict(text, gapStart, gapEnd);
      var dateInfo = sigDateFromDict(dict ? dict.text : winText, text);
      if (!dateInfo.rawBytes && dict) {
        // /M may sit outside a nested-dict boundary we misread; widen.
        dateInfo = sigDateFromDict(
          text.slice(Math.max(0, gapStart - 30000), gapStart) + " " +
          text.slice(gapEnd, gapEnd + 30000), text);
        if (!dateInfo.date) dateInfo.rawBytes = null; // avoid decrypting a stranger's string
      }
      var objNum = null, objGen = 0;
      if (dict) {
        var objHead = text.slice(Math.max(0, dict.start - 40), dict.start)
          .match(/(\d+)\s+(\d+)\s+obj\s*$/);
        if (objHead) { objNum = parseInt(objHead[1], 10); objGen = parseInt(objHead[2], 10); }
      }
      sigs.push(Object.assign(sigTextFields(winText), {
        byteRange: [a, b, c, d],
        signedBytes: concatBytes([bytes.subarray(a, a + b), bytes.subarray(c, c + d)]),
        cmsDer: cms,
        subFilter: sub ? sub[1] : null,
        pdfSigningDate: dateInfo.date,
        pdfSigningDateBytes: dateInfo.rawBytes,
        sigObjNum: objNum, sigObjGen: objGen,
        coversWholeFile: a === 0 && (c + d >= bytes.length ||
          bytes.subarray(c + d).every(function (x) { return x === 10 || x === 13 || x === 32 || x === 9 || x === 0; })),
        appendedBytes: Math.max(0, bytes.length - (c + d))
      }));
    }
    sigs.sort(function (x, y) { return (x.byteRange[2] + x.byteRange[3]) - (y.byteRange[2] + y.byteRange[3]); });
    return { signatures: sigs, hasByteRangeText: /\/ByteRange/.test(text) };
  }

  /* Some PDFs keep the signature dictionary inside a compressed object
     stream, so /ByteRange never appears in the raw bytes. Decompress the
     Flate streams and search there too; /ByteRange offsets still refer to
     the original file. */
  async function decompressFlate(data) {
    if (typeof DecompressionStream === "undefined") return null;
    try {
      var ds = new DecompressionStream("deflate");
      var stream = new Blob([data]).stream().pipeThrough(ds);
      var buf = await new Response(stream).arrayBuffer();
      if (buf.byteLength > 32 * 1048576) return null;
      return new Uint8Array(buf);
    } catch (e) { return null; }
  }
  async function extractPdfSignaturesAsync(bytes) {
    var base = extractPdfSignatures(bytes);
    var seen = {};
    base.signatures.forEach(function (sg) { seen[sg.byteRange[0] + sg.byteRange[1]] = true; });
    var text = "";
    var CH = 0x8000, i;
    for (i = 0; i < bytes.length; i += CH) {
      text += String.fromCharCode.apply(null, bytes.subarray(i, Math.min(i + CH, bytes.length)));
    }
    var streamRe = /stream\r?\n/g, m, tried = 0;
    while ((m = streamRe.exec(text)) !== null && tried < 300) {
      if (text.slice(m.index - 3, m.index) === "end") continue; // endstream
      var start = m.index + m[0].length;
      var head = text.slice(Math.max(0, m.index - 600), m.index);
      if (!/FlateDecode/.test(head)) continue;
      var lenMatch = head.match(/\/Length\s+(\d+)(?!\s+\d+\s+R)/);
      var end = lenMatch ? start + parseInt(lenMatch[1], 10) : text.indexOf("endstream", start);
      if (end < 0 || end > bytes.length) continue;
      if (end - start > 8 * 1048576) continue;
      tried++;
      var plain = await decompressFlate(bytes.subarray(start, end));
      if (!plain) continue;
      var ptext = "";
      for (i = 0; i < plain.length; i += CH) {
        ptext += String.fromCharCode.apply(null, plain.subarray(i, Math.min(i + CH, plain.length)));
      }
      if (!/\/ByteRange/.test(ptext)) continue;
      var re = /\/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]/g, bm;
      while ((bm = re.exec(ptext)) !== null) {
        var a = +bm[1], b = +bm[2], c = +bm[3], d = +bm[4];
        if (a + b > bytes.length || c + d > bytes.length || c < a + b || seen[a + b]) continue;
        var gap = text.slice(a + b, c);
        var hexMatch = gap.match(/<([0-9A-Fa-f\s]+)>/);
        var contentsHex = hexMatch ? hexMatch[1].replace(/\s+/g, "") : null;
        if (!contentsHex || contentsHex.length < 32) {
          var win = ptext.slice(Math.max(0, bm.index - 8000), bm.index + 8000);
          var cm = win.match(/\/Contents\s*<([0-9A-Fa-f\s]{64,})>/);
          if (cm) contentsHex = cm[1].replace(/\s+/g, "");
        }
        if (!contentsHex) continue;
        seen[a + b] = true;
        if (contentsHex.length % 2) contentsHex += "0";
        var cms = new Uint8Array(contentsHex.length / 2);
        for (var k = 0; k < cms.length; k++) cms[k] = parseInt(contentsHex.substr(k * 2, 2), 16);
        var winText = ptext.slice(Math.max(0, bm.index - 3000), bm.index + 3000);
        var sub = winText.match(/\/SubFilter\s*\/([A-Za-z0-9_.]+)/);
        var dict = enclosingDict(ptext, bm.index, bm.index);
        var dateInfo = sigDateFromDict(dict ? dict.text : winText, ptext);
        base.signatures.push(Object.assign(sigTextFields(winText), {
          byteRange: [a, b, c, d],
          signedBytes: concatBytes([bytes.subarray(a, a + b), bytes.subarray(c, c + d)]),
          cmsDer: cms,
          subFilter: sub ? sub[1] : null,
          pdfSigningDate: dateInfo.date,
          pdfSigningDateBytes: dateInfo.rawBytes,
          sigObjNum: null, sigObjGen: 0,
          coversWholeFile: a === 0 && (c + d >= bytes.length ||
            bytes.subarray(c + d).every(function (x) { return x === 10 || x === 13 || x === 32 || x === 9 || x === 0; })),
          appendedBytes: Math.max(0, bytes.length - (c + d))
        }));
        base.hasByteRangeText = true;
      }
    }
    base.signatures.sort(function (x, y) { return (x.byteRange[2] + x.byteRange[3]) - (y.byteRange[2] + y.byteRange[3]); });
    return base;
  }

  /* ---------- chain building ---------- */
  async function buildChain(signerCert, pool, trustedRoots) {
    var chain = [signerCert], current = signerCert, guard = 0;
    while (guard++ < 12) {
      var trusted = null;
      for (var t = 0; t < trustedRoots.length; t++) {
        if (trustedRoots[t].cert.fingerprint === current.fingerprint) trusted = trustedRoots[t];
      }
      if (trusted && trusted.source === "cca") return { chain: chain, trust: "trusted-cca", root: trusted };
      /* A user-added trust for this cert must not stop the walk: if the
         chain can still reach a CCA root, that official result wins
         (owner death-cert case: signer was manually trusted earlier,
         then sub-CA intermediates were bundled). User trust is only
         the fallback when no issuer candidate continues the chain. */
      var candidates = [];
      pool.concat(trustedRoots.map(function (r) { return r.cert; })).forEach(function (cand) {
        if (cand.fingerprint === current.fingerprint) return;
        if (bytesEqual(cand.subjectRaw, current.issuerRaw)) candidates.push(cand);
        else if (current.aki && cand.ski && cand.ski === current.aki) candidates.push(cand);
      });
      // Prefer a trusted root among candidates
      candidates.sort(function (x, y) {
        var xt = trustedRoots.some(function (r) { return r.cert.fingerprint === x.fingerprint; }) ? 0 : 1;
        var yt = trustedRoots.some(function (r) { return r.cert.fingerprint === y.fingerprint; }) ? 0 : 1;
        return xt - yt;
      });
      var issuer = null, anyCandidate = candidates.length > 0, unsupported = false;
      for (var ci = 0; ci < candidates.length; ci++) {
        var ok = await verifyWithCert(candidates[ci], current.sigAlg, current.sigAlgParams, null, current.signature, current.tbsRaw);
        if (ok === true) { issuer = candidates[ci]; break; }
        if (ok === null) unsupported = true;
      }
      if (!issuer) {
        if (trusted) return { chain: chain, trust: "trusted-user", root: trusted };
        var topInfo = {
          topCert: current,
          missingIssuerName: current.issuer.attrs.CN || current.issuer.display,
          missingIssuerDisplay: current.issuer.display
        };
        if (anyCandidate && !unsupported) return Object.assign({ chain: chain, trust: "invalid", root: null, reason: "chain_signature_invalid" }, topInfo);
        if (anyCandidate && unsupported) return Object.assign({ chain: chain, trust: "unknown", root: null, reason: "chain_algorithm_unsupported" }, topInfo);
        var selfSigned = bytesEqual(current.subjectRaw, current.issuerRaw);
        return Object.assign({ chain: chain, trust: "unknown", root: null, reason: selfSigned ? "untrusted_root" : "chain_incomplete" }, topInfo);
      }
      chain.push(issuer);
      current = issuer;
    }
    return { chain: chain, trust: "unknown", root: null, reason: "chain_too_long" };
  }

  function certSummary(cert) {
    return {
      name: cert.subject.attrs.CN || cert.subject.display,
      org: cert.subject.attrs.O || "",
      issuerName: cert.issuer.attrs.CN || cert.issuer.display,
      subjectDisplay: cert.subject.display,
      issuerDisplay: cert.issuer.display,
      serial: cert.serial,
      notBefore: cert.notBefore ? cert.notBefore.toISOString() : null,
      notAfter: cert.notAfter ? cert.notAfter.toISOString() : null,
      isCA: cert.isCA,
      fingerprint: cert.fingerprint,
      version: cert.version,
      publicKeyAlgorithm: cert.publicKeyAlgorithm,
      publicKeyDetail: cert.publicKeyDetail,
      signatureAlgorithm: cert.signatureAlgorithm,
      subjectKeyId: cert.ski, authorityKeyId: cert.aki
    };
  }

  /* ---------- main verification ---------- */
  var intermediateCache = { key: null, certs: null };
  async function parseIntermediates(list) {
    if (!list || !list.length) return [];
    if (intermediateCache.key === list && intermediateCache.certs) return intermediateCache.certs;
    var certs = [];
    for (var i = 0; i < list.length; i++) {
      try { certs.push(await parseCertificate(b64ToDer(list[i]))); } catch (e) { /* skip */ }
    }
    intermediateCache = { key: list, certs: certs };
    return certs;
  }

  /* AIA fallback: fetch ONLY the issuer certificate named in the signer's
     Authority Information Access extension. No document data is sent.
     The fetched certificate is not trusted by itself: it still has to
     chain by signature to a pinned CCA root. */
  async function fetchIssuerCert(url) {
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 9000) : null;
    try {
      var fetchUrl = url.replace(/^http:\/\//i, "https://"); // https page cannot fetch http (mixed content)
      var resp;
      try {
        resp = await fetch(fetchUrl, { signal: ctrl ? ctrl.signal : undefined, credentials: "omit", referrerPolicy: "no-referrer" });
      } catch (e1) {
        if (fetchUrl === url) throw e1;
        resp = await fetch(url, { signal: ctrl ? ctrl.signal : undefined, credentials: "omit", referrerPolicy: "no-referrer" });
      }
      if (!resp.ok) throw new Error("http_" + resp.status);
      var buf = new Uint8Array(await resp.arrayBuffer());
      if (buf.length > 512 * 1024) throw new Error("too_large");
      var certs = [];
      var text = "";
      try { text = new TextDecoder("utf-8", { fatal: false }).decode(buf); } catch (e) { /* binary */ }
      if (text.indexOf("BEGIN CERTIFICATE") >= 0) {
        certs.push(await parseCertificate(pemToDer(text)));
      } else {
        try { certs.push(await parseCertificate(buf)); }
        catch (e) { // certs-only PKCS#7 bundle
          var cms = parseCms(buf);
          for (var i = 0; i < cms.certDers.length; i++) {
            try { certs.push(await parseCertificate(cms.certDers[i])); } catch (e2) { /* skip */ }
          }
        }
      }
      if (!certs.length) throw new Error("no_certificate");
      return certs;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function verifyPdf(bytes, trust, options) {
    // trust: { roots:[{name,source:'cca'|'user',pem|der}], intermediates:[derB64] }
    // (a plain array is treated as the roots list, for older callers)
    options = options || {};
    if (Array.isArray(trust)) trust = { roots: trust, intermediates: [] };
    trust = trust || {};
    var roots = [];
    var rootList = trust.roots || [];
    for (var r = 0; r < rootList.length; r++) {
      try {
        var der = rootList[r].der ? b64ToDer(rootList[r].der) : pemToDer(rootList[r].pem);
        roots.push({ name: rootList[r].name, source: rootList[r].source, cert: await parseCertificate(der) });
      } catch (e) { /* skip unparsable root */ }
    }
    var intermediates = await parseIntermediates(trust.intermediates || []);
    var extracted = await extractPdfSignaturesAsync(bytes);
    // Password-protected PDF: the /M date string is encrypted. With the
    // user's password (or an empty user password on permissions-only
    // files) it can be decrypted so the badge shows date/time/zone.
    var encCtx = null;
    if (extracted.signatures.some(function (sg) {
      return (!sg.pdfSigningDate && sg.pdfSigningDateBytes) ||
        sg.nameBytes || sg.reasonBytes || sg.locationBytes || sg.contactInfoBytes;
    })) {
      try {
        var enc = parseEncryptDict(latin1(bytes));
        if (enc) {
          var candidates = options.password != null ? [options.password, ""] : [""];
          for (var ci2 = 0; ci2 < candidates.length && !encCtx; ci2++) {
            var fk = await deriveFileKey(enc, candidates[ci2]);
            if (fk) encCtx = { enc: enc, fileKey: fk };
          }
        }
      } catch (e) { encCtx = null; }
    }
    var result = {
      fileSize: bytes.length,
      fileSha256: await sha256Hex(bytes),
      signatureCount: extracted.signatures.length,
      hasByteRangeText: extracted.hasByteRangeText,
      signatures: [],
      status: "none" // green | user-trusted | red | yellow | none
    };
    if (!extracted.signatures.length) return result;

    for (var s = 0; s < extracted.signatures.length; s++) {
      var sig = extracted.signatures[s];
      var out = {
        subFilter: sig.subFilter, byteRange: sig.byteRange,
        name: sig.name || null, reason: sig.reason || null,
        location: sig.location || null, contactInfo: sig.contactInfo || null,
        coversWholeFile: sig.coversWholeFile, appendedBytes: sig.appendedBytes,
        integrity: "unknown", signatureValid: "unknown", trust: "unknown",
        trustReason: null, rootName: null, rootSource: null,
        digestAlg: null, signingTime: null, signingTimeSource: null,
        signer: null, signerIssuerName: null, chain: [],
        chainTopName: null, missingIssuerName: null, missingIssuerDisplay: null,
        aia: [], aiaUrls: [], trustCandidate: null,
        validityAtSigning: "unknown", validityReason: null, validityDetails: [],
        expiredNowButValidAtSigning: false,
        status: "yellow", errors: []
      };
      if (encCtx && sig.sigObjNum != null) {
        ["name", "reason", "location", "contactInfo"].forEach(function (f) {
          if (!sig[f + "Bytes"]) return;
          try {
            var plain = decryptPdfString(encCtx.enc, encCtx.fileKey,
              sig.sigObjNum, sig.sigObjGen, sig[f + "Bytes"]);
            out[f] = plain ? cleanSigText(decodePdfTextBytes(plain)) : null;
          } catch (e) { out[f] = null; }
        });
      } else if (encCtx) {
        ["name", "reason", "location", "contactInfo"].forEach(function (f) {
          out[f] = cleanSigText(out[f]);
        });
      }
      try {
        var cms = parseCms(sig.cmsDer);
        var pool = [];
        for (var ci = 0; ci < cms.certDers.length; ci++) {
          try { pool.push(await parseCertificate(cms.certDers[ci])); } catch (e) { /* non-cert entry */ }
        }
        if (!cms.signerInfos.length) throw new Error("cms_no_signer");
        var si = parseSignerInfo(cms.signerInfos[0]);
        out.digestAlg = DIGEST_OIDS[si.digestAlg] || si.digestAlg;

        // signer certificate
        var signerCert = null;
        pool.forEach(function (cert) {
          if (si.sid.serial && cert.serial === si.sid.serial && si.sid.issuerRaw && bytesEqual(cert.issuerRaw, si.sid.issuerRaw)) signerCert = cert;
          else if (si.sid.ski && cert.ski === si.sid.ski) signerCert = cert;
        });
        if (!signerCert && pool.length === 1) signerCert = pool[0];
        if (signerCert) {
          out.signer = certSummary(signerCert);
          out.signerIssuerName = signerCert.issuer.attrs.CN || signerCert.issuer.display;
        }

        // Signing time, in order: CMS signingTime attribute, RFC 3161
        // timestamp token, then the signature dictionary's /M date —
        // decrypted first when the PDF is password-protected.
        var stAttr = si.attrs["1.2.840.113549.1.9.5"];
        if (stAttr && stAttr[0]) {
          var st = parseTime(stAttr[0]);
          if (st) { out.signingTime = st.toISOString(); out.signingTimeSource = "cms"; }
        }
        if (!out.signingTime && si.unsignedAttrs["1.2.840.113549.1.9.16.2.14"]) {
          try {
            var token = parseCms(si.unsignedAttrs["1.2.840.113549.1.9.16.2.14"][0].raw());
            if (token.eContent) {
              var tstInfo = children(parseAsn1(token.eContent, 0));
              var genTime = tstInfo[4] && parseTime(tstInfo[4]);
              if (genTime) {
                out.signingTime = genTime.toISOString();
                out.signingTimeSource = "timestamp";
              }
            }
          } catch (e) { /* no usable timestamp token */ }
        }
        if (!out.signingTime && sig.pdfSigningDate) {
          var pd = parsePdfDate(sig.pdfSigningDate);
          if (pd) { out.signingTime = pd.toISOString(); out.signingTimeSource = "pdf"; }
        }
        if (!out.signingTime && encCtx && sig.pdfSigningDateBytes) {
          try {
            var plain = decryptPdfString(encCtx.enc, encCtx.fileKey,
              sig.sigObjNum, sig.sigObjGen, sig.pdfSigningDateBytes);
            var dd = plain && parsePdfDate(latin1(plain));
            if (dd) { out.signingTime = dd.toISOString(); out.signingTimeSource = "pdf-decrypted"; }
          } catch (e) { /* date stays unknown */ }
        }

        // (a) document integrity
        var digestName = DIGEST_OIDS[si.digestAlg];
        var mdAttr = si.attrs["1.2.840.113549.1.9.4"];
        var isSha1SubFilter = sig.subFilter === "adbe.pkcs7.sha1";
        if (isSha1SubFilter && cms.eContent) {
          // eContent is the SHA-1 hash of the signed byte range;
          // messageDigest must be the hash of that eContent.
          var docHash = new Uint8Array(await subtle.digest("SHA-1", sig.signedBytes));
          var okDoc = bytesEqual(docHash, cms.eContent);
          var okMd = true;
          if (digestName && mdAttr && mdAttr[0]) {
            var mdHash = new Uint8Array(await subtle.digest(digestName, cms.eContent));
            okMd = bytesEqual(mdHash, mdAttr[0].content());
          }
          out.integrity = okDoc && okMd ? "pass" : "fail";
        } else if (digestName && mdAttr && mdAttr[0]) {
          var actual = new Uint8Array(await subtle.digest(digestName, sig.signedBytes));
          out.integrity = bytesEqual(actual, mdAttr[0].content()) ? "pass" : "fail";
        }

        // (b) CMS signature mathematically valid
        if (signerCert) {
          var dataToVerify;
          if (si.signedAttrs) {
            // SignedAttrs is signed as SET OF (tag 0x31), not [0] (0xA0)
            var raw = si.signedAttrs.raw().slice();
            raw[0] = 0x31;
            dataToVerify = raw;
          } else if (cms.eContent) dataToVerify = cms.eContent;
          else dataToVerify = sig.signedBytes;
          var valid = await verifyWithCert(signerCert, si.sigAlg, si.sigAlgParams, digestName, si.signature, dataToVerify);
          out.signatureValid = valid === true ? "pass" : valid === false ? "fail" : "unknown";
          if (!si.signedAttrs && valid === true && out.integrity === "unknown") out.integrity = "pass";
          if (!si.signedAttrs && !cms.eContent && valid === false) out.integrity = "fail";
        }

        // (c) chain: PDF-embedded certs + bundled intermediates + pinned
        // roots, with an AIA fetch only if a link is still missing.
        if (signerCert) {
          var chainPool = pool.concat(intermediates);
          var built = await buildChain(signerCert, chainPool, roots);
          var triedUrls = {};
          var attempts = 0;
          while (built.trust === "unknown" && built.reason === "chain_incomplete" &&
                 options.aia !== false && typeof fetch === "function" && attempts < 3) {
            var urls = (built.topCert && built.topCert.aiaUrls) || [];
            var url = null;
            for (var ui = 0; ui < urls.length; ui++) {
              if (!triedUrls[urls[ui]]) { url = urls[ui]; break; }
            }
            if (!url) break;
            triedUrls[url] = true;
            attempts++;
            try {
              var fetched = await fetchIssuerCert(url);
              fetched.forEach(function (fc) {
                if (!chainPool.some(function (x) { return x.fingerprint === fc.fingerprint; })) chainPool.push(fc);
              });
              out.aia.push({ url: url, ok: true, certName: fetched[0].subject.attrs.CN || fetched[0].subject.display });
              built = await buildChain(signerCert, chainPool, roots);
            } catch (e) {
              out.aia.push({ url: url, ok: false, error: String((e && e.message) || e) });
              break;
            }
          }
          out.chain = built.chain.map(certSummary);
          out.trust = built.trust;
          out.trustReason = built.reason || null;
          out.missingIssuerName = built.missingIssuerName || null;
          out.missingIssuerDisplay = built.missingIssuerDisplay || null;
          if (built.root) { out.rootName = built.root.name; out.rootSource = built.root.source; }
          out.chainTopName = built.chain.length ? (built.chain[built.chain.length - 1].subject.attrs.CN || built.chain[built.chain.length - 1].subject.display) : null;
          if (built.trust === "unknown" && built.reason === "chain_incomplete" && built.topCert) {
            out.aiaUrls = built.topCert.aiaUrls || [];
          }
          // Candidate for the user's explicit "Add to Trust" is filled in
          // after the validity check below (it is also offered when the
          // chain reaches a CCA root but a certificate had expired by
          // signing time, e.g. a 2025 ration card signed with a signer
          // certificate that expired in 2023).

          // (d) validity AT SIGNING TIME (expired-today certs still pass
          // if everything was valid when the document was signed)
          var now = new Date();
          if (!out.signingTime) {
            out.validityAtSigning = "unknown";
            out.validityReason = "no_signing_time";
          } else {
            var when = new Date(out.signingTime);
            if (when.getTime() > now.getTime() + 48 * 3600 * 1000) {
              out.validityAtSigning = "unknown";
              out.validityReason = "signing_time_future";
            } else {
              var validityOk = true, validityKnown = true;
              built.chain.forEach(function (cert) {
                var okAt = null;
                if (!cert.notBefore || !cert.notAfter) validityKnown = false;
                else {
                  okAt = when >= cert.notBefore && when <= cert.notAfter;
                  if (!okAt) validityOk = false;
                  if (okAt && now > cert.notAfter) out.expiredNowButValidAtSigning = true;
                }
                out.validityDetails.push({
                  name: cert.subject.attrs.CN || cert.subject.display,
                  notBefore: cert.notBefore ? cert.notBefore.toISOString() : null,
                  notAfter: cert.notAfter ? cert.notAfter.toISOString() : null,
                  okAtSigning: okAt,
                  expiredNow: cert.notAfter ? now > cert.notAfter : null
                });
              });
              for (var bi = 1; bi < built.chain.length; bi++) {
                if (!built.chain[bi].isCA) { validityOk = false; out.validityReason = "intermediate_not_ca"; }
                if (built.chain[bi].keyUsageCertSign === false) { validityOk = false; out.validityReason = "intermediate_cannot_sign_certs"; }
              }
              if (!validityOk && !out.validityReason) out.validityReason = "expired_at_signing";
              out.validityAtSigning = !validityKnown ? "unknown" : validityOk ? "pass" : "fail";
            }
          }

          // (e) "Add to Trust" candidate — only for an intact signature
          // whose identity is not officially confirmed: either the chain
          // stops short of a trusted root (candidate = highest cert
          // reached), or the chain reaches a CCA root but validity at
          // signing time failed / is unknown, e.g. the signer certificate
          // had already expired when the document was signed (candidate =
          // the signer certificate itself, the narrowest trust). A
          // tampered or mismatched signature never gets a candidate, so
          // trust can never turn it valid.
          var intactSig = out.integrity === "pass" && out.signatureValid === "pass";
          var candCert = null;
          if (intactSig && built.trust === "unknown" && built.topCert) candCert = built.topCert;
          else if (intactSig && built.trust === "trusted-cca" && out.validityAtSigning !== "pass") candCert = signerCert;
          if (candCert) {
            out.trustCandidate = {
              name: candCert.subject.attrs.CN || candCert.subject.display,
              subjectDisplay: candCert.subject.display,
              issuerName: candCert.issuer.attrs.CN || candCert.issuer.display,
              fingerprint: candCert.fingerprint.replace(/(..)/g, "$1:").replace(/:$/, "").toUpperCase(),
              isSelfSigned: bytesEqual(candCert.subjectRaw, candCert.issuerRaw),
              isSignerCertificate: candCert.fingerprint === signerCert.fingerprint,
              certificate: certSummary(candCert),
              der: derToB64(candCert.der)
            };
          }
        }
      } catch (e) {
        out.errors.push(String((e && e.message) || e));
      }

      // Two separate answers, reported separately in the UI:
      //  signatureCheck — does the CMS signature mathematically match the
      //    document bytes (intact, unchanged after signing)?
      //  identityCheck — does the chain reach a bundled CCA root
      //    (cca), a root the user explicitly trusted (user), or neither?
      out.signatureCheck =
        (out.integrity === "fail" || out.signatureValid === "fail") ? "fail" :
        (out.integrity === "pass" && out.signatureValid === "pass") ? "pass" : "unknown";
      // Identity is only meaningful for the document as signed: if the
      // signature does not match these bytes, identity shows red too,
      // never a green tick beside a tampered document.
      // Official CCA identity stays strict: chain to a pinned CCA root
      // AND every certificate valid at signing time. A certificate the
      // user explicitly added via "Add to Trust" is their own decision
      // (made after an expiry warning), so it confirms identity even
      // when the certificate had expired by signing time — but it is
      // always reported as user trust, never as CCA verification. A
      // tampered signature is invalid either way.
      out.identityCheck =
        (out.signatureCheck === "fail") ? "invalid" :
        (out.signatureCheck === "pass" && out.trust === "trusted-cca" && out.validityAtSigning === "pass") ? "cca" :
        (out.signatureCheck === "pass" && out.trust === "trusted-user") ? "user" : "unknown";

      // per-signature status: official green is ONLY for a chain pinned
      // to a bundled CCA root with validity at signing time. User-added
      // trust is a distinct state.
      if (out.integrity === "fail" || out.signatureValid === "fail") out.status = "red";
      else if (out.integrity === "pass" && out.signatureValid === "pass" && out.trust === "trusted-user") out.status = "user-trusted";
      else if (out.integrity === "pass" && out.signatureValid === "pass" && out.validityAtSigning === "pass" && out.trust === "trusted-cca") out.status = "green";
      else out.status = "yellow";
      result.signatures.push(out);
    }

    var last = result.signatures[result.signatures.length - 1];
    var covered = last.coversWholeFile || last.appendedBytes === 0;
    if (result.signatures.some(function (x) { return x.status === "red"; })) result.status = "red";
    else if (covered && result.signatures.every(function (x) { return x.status === "green"; })) result.status = "green";
    else if (covered && result.signatures.every(function (x) { return x.status === "green" || x.status === "user-trusted"; })) result.status = "user-trusted";
    else result.status = "yellow";
    result.appendedAfterLastSignature = last.appendedBytes;
    return result;
  }

  global.PdfVerify = {
    verifyPdf: verifyPdf,
    parseCertificate: parseCertificate,
    pemToDer: pemToDer,
    derToPem: derToPem,
    sha256Hex: sha256Hex,
    certSummary: certSummary,
    b64ToDer: b64ToDer,
    derToB64: derToB64,
    _extractPdfSignatures: extractPdfSignatures,
    _extractPdfSignaturesAsync: extractPdfSignaturesAsync,
    _md5: md5, _rc4: rc4, _aesCbc: aesCbc,
    _parseEncryptDict: parseEncryptDict, _deriveFileKey: deriveFileKey,
    _decryptPdfString: decryptPdfString, _parsePdfDate: parsePdfDate
  };
})(typeof window !== "undefined" ? window : globalThis);
