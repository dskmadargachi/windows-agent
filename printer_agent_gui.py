#!/usr/bin/env python3
"""
Windows Agent (GUI) v2.84  -  rajeshshop.in
Runs on the counter PC. Approve an order on counter.html -> this app prints it
with the right printer & settings, and shows which printers are live.

Build the .exe with BUILD_EXE.bat (see README.txt).
"""
import base64, hashlib, hmac, ipaddress, json, os, platform, queue, random, re, secrets, shutil, socket, subprocess, sys, tempfile, threading, time, uuid
import urllib.error, urllib.request
import http.server, socketserver
from urllib.parse import parse_qs, unquote, urlparse

APP_NAME = "Windows Agent"
APP_VERSION = "2.92"
APP_USER_MODEL_ID = "therajesh.shop.agent"  # internal Windows id - kept so taskbar/shortcut identity does not change
UPDATE_API = "https://api.github.com/repos/dskmadargachi/windows-agent/releases/latest"
UPDATE_PAGE = "https://github.com/dskmadargachi/windows-agent/releases/latest"
SITE_URL = "https://rajeshshop.in"                     # v2.32: shop domain (was therajesh.shop - same website/worker)
OLD_SITE_HOSTS = {"therajesh.shop", "www.therajesh.shop"}

def migrate_site(url):
    """v2.32 domain move: an old saved therajesh.shop base becomes rajeshshop.in automatically.
    Only the site URL is rewritten - agent key, WhatsApp session and every other setting stay untouched."""
    u = str(url or "").strip().rstrip("/")
    if not u:
        return SITE_URL
    host = re.sub(r"^https?://", "", u, flags=re.I).split("/")[0].split(":")[0].lower()
    if host in OLD_SITE_HOSTS:
        return SITE_URL
    return u

def parse_version(v):
    """'v2.12' / '2.12.1' -> (2, 10, 1); unparseable -> ()."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", str(v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()

def version_newer(latest, current=APP_VERSION):
    a, b = parse_version(latest), parse_version(current)
    if not a or not b: return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))
IS_WIN = platform.system() == "Windows"
CNW = 0x08000000 if IS_WIN else 0                      # CREATE_NO_WINDOW: no black console flashes
DRY_RUN = os.environ.get("DRY_RUN") == "1"             # test mode: show commands, print nothing
DEFAULT_HINT = "G3010"                                 # default printer = Canon G3010 series
IMG = {"jpg", "jpeg", "png", "webp", "bmp", "gif", "tif", "tiff", "heic", "heif", "avif"}
OFFICE = {"doc", "docx", "xls", "xlsx", "ppt", "pptx"}

ROLES = [  # key, title shown in the app — one saved profile per job type, applied automatically
    ("bw", "Document B&W"),
    ("color", "Document Colour"),
    ("photo", "Photo 4×6"),
    ("passport", "Passport"),
    ("id", "ID Card"),
    ("a3", "A3"),
]
ROLE_TITLE = dict(ROLES)
DEFAULTS = {"site": "https://rajeshshop.in", "key": "", "auto": True, "poll": 5,
            "roles": {"bw": "", "color": "", "photo": "", "passport": "", "id": "", "a3": ""}, "profiles_auto": {}, "startup": True, "startup_init": False, "tray_hint": False, "photo_fit": "contain", "open_counter": False,
            "sound": True, "theme": "light", "wa_auto": True, "preview_on": False, "paper_bw": "A4", "paper_color": "A4", "paper_passport": "4x6", "paper_id": "A4", "bin_bw": "", "bin_color": "", "bin_passport": "", "bin_id": "", "copies_mode": "loop", "passport_bg": "white", "removebg_key": "",
            "duplex_bw": "single", "duplex_color": "single", "duplex_a3": "single", "duplex_passport": "single", "duplex_id": "single", "p2p_receiver": True,
            "wa_closed": False, "wa_msg_closed": "", "wa_msg_welcome": "", "wa_msg_price": "", "wa_msg_ready": "",
            "wa_report_on": False, "wa_report_time": "21:30", "wa_report_to": "", "wa_report_last": "",
            "tg_on": False, "tg_token": "", "tg_owner": "", "tg_pin": "", "tg_alerts": True}
TG_HELP = ("*Owner commands*\n/status — current status\n/cash — cash-pending orders\n/cashok TOKEN — cash received, print it\n"
           "/done DOCxxxx TRACKING — certificate/scholarship submitted, inform customer\n/open — open the shop\n/close — close the shop\n/report — today's report\n\n"
           "New order, cash-pending and payment alerts will arrive automatically.")
DEFAULT_CLOSED_MSG = "🌙 *দোকান এখন বন্ধ আছে।*\nদোকান খোলা থাকে প্রতিদিন সকাল ৭:৩০ থেকে রাত ৮টা পর্যন্ত। অনুগ্রহ করে খোলার সময় আবার মেসেজ করুন।\n_The shop is closed now. We are open daily from 7:30 AM to 8:00 PM. Please message us during opening hours._"
DEFAULT_PRICE_MSG = "💰 *মূল্য তালিকা*\nসাদাকালো প্রিন্ট (A4): {bw} / পৃষ্ঠা\nরঙিন প্রিন্ট (A4): {color} / পৃষ্ঠা\nফটো প্রিন্ট (৪×৬): {photo}\nপাসপোর্ট ফটো (৪×৬ শিট): {passport}\n\nপ্রিন্টের জন্য অনুগ্রহ করে ছবি বা ফাইল পাঠিয়ে দিন।\n_English: B&W A4 {bw}/page · Color A4 {color}/page · 4x6 photo {photo} · Passport sheet (4x6) {passport}. Please send a photo or file to print._"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "RajeshPrintAgent")
CONFIG_FILE = os.path.join(CONFIG_DIR, "settings.json")


# ------------------------------------------------------------------ helpers
def app_dir():
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


def ensure_passport_sheet_file(log=None):
    """v2.76: the Node certificate-photo route runs passport_sheet.py with a
    system Python, so the file must exist NEXT TO the Agent. The release zip
    now ships it; this also extracts the copy bundled inside the .exe when it
    is missing/stale (the zip pack list omitted it before v2.76, which is why
    the portrait background never became white on the PC)."""
    try:
        dst = os.path.join(app_dir(), "passport_sheet.py")
        src = os.path.join(getattr(sys, "_MEIPASS", ""), "passport_sheet.py")
        if getattr(sys, "frozen", False) and os.path.exists(src):
            if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src):
                shutil.copyfile(src, dst)
                if log: log("passport_sheet.py placed next to the Agent (certificate photo white-background route)")
        return dst if os.path.exists(dst) else ""
    except Exception as e:
        if log: log(f"passport_sheet.py extract failed: {e}")
        return ""


def ext(name):
    return (name.rsplit(".", 1)[-1] if "." in name else "").lower()


_CFG_LOCK = threading.Lock()


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        roles = saved.pop("roles", {})
        cfg.update(saved); cfg["roles"].update(roles)
        # v1.6 migration: passport/id profiles inherit the owner's existing photo/colour choices
        if not cfg["roles"].get("passport") and cfg["roles"].get("photo"):
            cfg["roles"]["passport"] = cfg["roles"]["photo"]
        if not cfg["roles"].get("id") and (cfg["roles"].get("color") or cfg["roles"].get("photo")):
            cfg["roles"]["id"] = cfg["roles"].get("color") or cfg["roles"]["photo"]
    except FileNotFoundError:
        pass
    except Exception:
        try: os.replace(CONFIG_FILE, CONFIG_FILE + ".corrupt")   # keep the bad file for recovery; never silently overwrite it
        except OSError: pass
    migrated = migrate_site(cfg.get("site"))   # v2.32: old therajesh.shop base -> rajeshshop.in
    if migrated != cfg.get("site"):
        cfg["site"] = migrated
        try: save_cfg(cfg)          # persist the new domain; keys/session untouched
        except Exception: pass      # read-only settings file must not stop the agent
    return cfg


def save_cfg(cfg):
    with _CFG_LOCK:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, CONFIG_FILE)


def api(cfg, method, path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(cfg["site"].rstrip("/") + path, data=data, method=method, headers={
        "x-agent-key": cfg["key"], "content-type": "application/json",
        "user-agent": "WindowsAgent/" + APP_VERSION})           # Cloudflare blocks the default Python user-agent
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def download(cfg, file_id, dest):
    req = urllib.request.Request(cfg["site"].rstrip("/") + f"/api/agent/file/{file_id}",
                                 headers={"x-agent-key": cfg["key"], "user-agent": "WindowsAgent/" + APP_VERSION})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 262144)          # big buffer: fewer syscalls, faster stream


# ------------------------------------------------------------------ printers (live status)
def state_of(work_offline, status):
    """Windows Win32_Printer status -> Online / Printing / Offline / Error"""
    if work_offline or status == 7:
        return "Offline"
    if status == 4:
        return "Printing"
    if status in (1, 6):
        return "Error"
    return "Online"


_WS_BROKEN = False          # set if the built-in Windows printer query misbehaves -> use PowerShell instead
_WS_CHECKED = False


def printer_state_from_winspool(attrs, status):
    """PRINTER_INFO_2 Attributes / Status flags -> Online / Printing / Offline / Error"""
    if attrs & 0x400 or status & (0x80 | 0x1000):                       # work-offline attribute, OFFLINE, NOT_AVAILABLE
        return "Offline"
    if status & (0x1 | 0x2 | 0x8 | 0x10 | 0x40 | 0x200 | 0x40000 | 0x100000 | 0x400000):   # paused, error, jam, paper out/problem, memory, no toner, user help, door open
        return "Error"
    if status & 0x400:                                                  # PRINTING
        return "Printing"
    return "Online"


def _list_printers_winspool():
    """Windows printers straight from the spooler API (ctypes): no PowerShell, no WMI, a few milliseconds."""
    import ctypes
    from ctypes import wintypes as wt
    ws = ctypes.WinDLL("winspool.drv")

    class PI2(ctypes.Structure):
        _fields_ = [("pServerName", wt.LPWSTR), ("pPrinterName", wt.LPWSTR), ("pShareName", wt.LPWSTR), ("pPortName", wt.LPWSTR),
                    ("pDriverName", wt.LPWSTR), ("pComment", wt.LPWSTR), ("pLocation", wt.LPWSTR), ("pDevMode", ctypes.c_void_p),
                    ("pSepFile", wt.LPWSTR), ("pPrintProcessor", wt.LPWSTR), ("pDatatype", wt.LPWSTR), ("pParameters", wt.LPWSTR),
                    ("pSecurityDescriptor", ctypes.c_void_p), ("Attributes", wt.DWORD), ("Priority", wt.DWORD), ("DefaultPriority", wt.DWORD),
                    ("StartTime", wt.DWORD), ("UntilTime", wt.DWORD), ("Status", wt.DWORD), ("cJobs", wt.DWORD), ("AveragePPM", wt.DWORD)]
    flags = 0x2 | 0x4                                                   # PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
    need, ret = wt.DWORD(0), wt.DWORD(0)
    ws.EnumPrintersW(flags, None, 2, None, 0, ctypes.byref(need), ctypes.byref(ret))
    if not need.value:
        return []
    buf = (ctypes.c_byte * need.value)()
    if not ws.EnumPrintersW(flags, None, 2, buf, need.value, ctypes.byref(need), ctypes.byref(ret)):
        raise OSError("EnumPrintersW failed")
    arr = ctypes.cast(buf, ctypes.POINTER(PI2))
    n = wt.DWORD(0)
    ws.GetDefaultPrinterW(None, ctypes.byref(n))
    dflt = ""
    if n.value:
        b2 = ctypes.create_unicode_buffer(n.value)
        if ws.GetDefaultPrinterW(b2, ctypes.byref(n)):
            dflt = b2.value
    out = []
    for i in range(ret.value):
        p = arr[i]
        if not p.pPrinterName:
            raise OSError("bad printer record")
        out.append({"name": p.pPrinterName, "state": printer_state_from_winspool(p.Attributes, p.Status), "default": p.pPrinterName == dflt})
    return out


def list_printers():
    global _WS_BROKEN, _WS_CHECKED
    """-> [{'name','state','default'}]"""
    fake = os.environ.get("FAKE_PRINTERS")
    if fake:
        return json.loads(fake)
    out = []
    try:
        if IS_WIN:
            if not _WS_BROKEN:
                try:
                    got = _list_printers_winspool()
                    if got or _WS_CHECKED:
                        return got
                    _WS_CHECKED = True               # empty list: double-check ONCE with PowerShell that there really are no printers
                except Exception:
                    _WS_BROKEN = True
            ps = ("Get-CimInstance Win32_Printer | Select-Object Name,WorkOffline,PrinterStatus,Default "
                  "| ConvertTo-Json -Compress")
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                               timeout=25, creationflags=CNW)
            data = json.loads(r.stdout or "[]")
            for d in ([data] if isinstance(data, dict) else data):
                out.append({"name": d["Name"], "state": state_of(d.get("WorkOffline"), d.get("PrinterStatus")),
                            "default": bool(d.get("Default"))})
            if out and not _WS_BROKEN:
                _WS_BROKEN = True                    # the fast query said "no printers" but PowerShell found some -> never trust the fast one
        elif shutil.which("lpstat"):
            r = subprocess.run(["lpstat", "-p"], capture_output=True, text=True, timeout=10)
            for line in r.stdout.splitlines():
                p = line.split()
                if len(p) > 2 and p[0] == "printer":
                    out.append({"name": p[1], "state": "Offline" if "disabled" in line else "Online", "default": False})
    except Exception:
        pass
    return out


def pick_default(printers, photo=False):
    names = [p["name"] for p in printers]
    hit = [n for n in names if DEFAULT_HINT.lower() in n.lower()]
    if photo:
        ph = [n for n in hit if "photo" in n.lower() or "4x6" in n.lower()]
        if ph:
            return ph[0]
    if hit:
        # for non-photo roles avoid the photo queue
        plain = [n for n in hit if "photo" not in n.lower() and "4x6" not in n.lower()]
        return (plain or hit)[0]
    for p in printers:
        if p.get("default"):
            return p["name"]
    return names[0] if names else ""

# ------------------------------------------------------------------ auto-detect printer capabilities (v1.6)
_CAP_CACHE = {"ts": 0.0, "caps": {}}

def printer_capabilities(force=False):
    """{printer_name: {color, papers[], duplex, trays[]}} read from Windows itself
    (System.Drawing PrinterSettings via PowerShell). {} on any failure — saved/manual
    choices then stay exactly as they are. Owner never needs to send driver/library files."""
    if not force and time.time() - _CAP_CACHE["ts"] < 600:
        return _CAP_CACHE["caps"]
    caps = {}
    fake = os.environ.get("FAKE_CAPS")
    if fake:
        try: caps = json.loads(fake)
        except Exception: caps = {}
    elif IS_WIN:
        ps = r"""
Add-Type -AssemblyName System.Drawing
$out = @()
foreach ($n in [System.Drawing.Printing.PrinterSettings]::InstalledPrinters) {
  try {
    $ps = New-Object System.Drawing.Printing.PrinterSettings
    $ps.PrinterName = $n
    $papers = @($ps.PaperSizes | ForEach-Object { $_.PaperName })
    $trays = @($ps.PaperSources | ForEach-Object { $_.SourceName })
    $out += [pscustomobject]@{ name=$n; color=[bool]$ps.DefaultPageSettings.Color;
      papers=$papers; duplex=[bool]$ps.CanDuplex; trays=$trays }
  } catch {}
}
$out | ConvertTo-Json -Compress -Depth 4
"""
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                               timeout=40, creationflags=CNW)
            data = json.loads(r.stdout or "[]")
            for d in ([data] if isinstance(data, dict) else data):
                caps[d["name"]] = {"color": bool(d.get("color")),
                                   "papers": [str(x) for x in (d.get("papers") or [])],
                                   "duplex": bool(d.get("duplex")),
                                   "trays": [str(x) for x in (d.get("trays") or [])]}
        except Exception:
            caps = {}
    _CAP_CACHE.update(ts=time.time(), caps=caps)
    return caps

def _cap_score(name, cap, role, state="", default=False):
    """How well one printer fits one job-type profile. -999 = cannot do it."""
    n, papers = name.lower(), " ".join(cap.get("papers") or []).lower()
    color = cap.get("color")
    has4x6 = ("4x6" in papers or "4 x 6" in papers or "photo" in n or "4x6" in n)
    has_a3 = "a3" in papers or "a3" in n
    has_a4 = "a4" in papers or not papers
    score = 0
    if state in ("Online", "Printing"): score += 5
    if default: score += 2
    if DEFAULT_HINT.lower() in n: score += 4
    if role == "a3":
        if not has_a3: return -999
        score += 20
    elif role in ("photo", "passport"):
        if color is False: return -999
        score += 20 if has4x6 else 0
        if color: score += 8
        if "photo" in n: score += 6
    elif role == "id":
        if color is False: return -999
        if color: score += 10
        if has_a4: score += 5
        if has4x6: score += 3
    elif role == "color":
        if color is False: return -999
        if color: score += 12
        if has_a4: score += 5
        if cap.get("duplex"): score += 2
        if "photo" in n: score -= 6
    elif role == "bw":
        if has_a4: score += 5
        if color is False: score += 12          # a true mono printer is perfect for B&W
        if any(w in n for w in ("laser", "mono", "mfp")): score += 3
        if cap.get("duplex"): score += 2
        if "photo" in n: score -= 8
    return score

def suggest_profiles(printers, caps=None):
    """Best printer per job type from detected capabilities (name-only fallback when
    capability query failed). A3 stays empty when no A3-capable printer exists."""
    caps = caps if caps is not None else printer_capabilities()
    out = {}
    for role, _t in ROLES:
        best, best_score = "", -999
        for p in printers:
            cap = caps.get(p["name"], {})
            sc = _cap_score(p["name"], cap, role, p.get("state", ""), bool(p.get("default")))
            if sc > best_score:
                best, best_score = p["name"], sc
        out[role] = best if best_score > -999 else ""
    return out

def order_kind(o):
    """Job type of an order: passport / id / photo / doc (from opts.kind, kind, or file name)."""
    try: k = str(json.loads(o.get("opts") or "{}").get("kind") or "").lower()
    except Exception: k = ""
    k = k or str(o.get("kind") or "").lower()
    if "passport" in k: return "passport"
    if k in ("id", "card", "idcard", "id_card", "pvc") or "idcard" in k: return "id"
    if "photo" in k: return "photo"
    name = str(((o.get("files") or [{}])[0] or {}).get("name") or "").lower()
    if name.startswith(READY_SHEET) or "passport" in name: return "passport"
    if "id_card" in name or "idcard" in name: return "id"
    return "doc"

# ------------------------------------------------------------------ queue thumbnails (v1.6, real previews v2.12)
# WhatsApp/Telegram/web files live on the server; the agent downloads a copy once,
# renders a small JPEG (image itself, or PDF first page via PyMuPDF bundled in the
# EXE) and caches it on disk so the Live Queue shows a real preview, not a tile.
_THUMB_CACHE, _THUMB_LOCK, _THUMB_BUSY, _THUMB_FAIL = {}, threading.Lock(), set(), {}
THUMB_DIR = os.path.join(CONFIG_DIR, "thumbs")

def make_thumb_bytes(path, name):
    """Small JPEG bytes preview of a file, or None (caller shows a file-type tile)."""
    try:
        x = ext(name) or ext(path)
        if x == "pdf":
            import fitz                                   # PyMuPDF, bundled in the EXE since v2.12
            doc = fitz.open(path)
            try:
                if doc.needs_pass or not len(doc): return None
                page = doc[0]
                zoom = max(0.2, min(2.0, 240.0 / max(1.0, page.rect.width)))
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
                return pix.tobytes("jpg", jpg_quality=72)
            finally:
                doc.close()
        if x in IMG or x in ("bmp", "tif", "tiff", "gif"):
            from PIL import Image, ImageOps
            import io
            with Image.open(path) as _src:
                im = ImageOps.exif_transpose(_src).convert("RGB")
            try:
                im.thumbnail((240, 240))
                buf = io.BytesIO(); im.save(buf, "JPEG", quality=72); return buf.getvalue()
            finally:
                im.close()
    except Exception:
        return None
    return None

def make_thumb(path, name):
    raw = make_thumb_bytes(path, name)
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode() if raw else ""

_VIEWER_PAGE_CACHE, _VIEWER_PAGE_LOCK = {}, threading.Lock()   # v2.28 rendered-page cache

def render_viewer_page(path, name, page=0, width=1500):
    """Native in-app viewer: render one PDF page / image to a JPEG data URI.
    width=800 is the instant first paint, 1500 the sharp follow-up (v2.28).
    Rendered pages are cached in memory so back/forward is instant.
    Returns (data_uri, page_count, page_index) or raises ValueError."""
    try: stamp = (os.path.getsize(path), int(os.path.getmtime(path)))
    except Exception: stamp = (0, 0)
    ckey = (path, stamp, int(page or 0), int(width))
    with _VIEWER_PAGE_LOCK:
        hit = _VIEWER_PAGE_CACHE.get(ckey)
    if hit: return hit
    x = ext(name) or ext(path)
    if x == "pdf":
        import fitz                                   # PyMuPDF, bundled in the EXE
        doc = fitz.open(path)
        try:
            if doc.needs_pass: raise ValueError("This PDF is password-protected - it cannot be previewed here.")
            if not len(doc): raise ValueError("This PDF has no pages.")
            i = max(0, min(int(page or 0), len(doc) - 1))
            pg = doc[i]
            zoom = max(0.3, min(4.5, float(width) / max(1.0, pg.rect.width)))
            pix = pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            raw = pix.tobytes("jpg", jpg_quality=80 if width <= 1100 else 92)
            out = ("data:image/jpeg;base64," + base64.b64encode(raw).decode(), len(doc), i)
        finally:
            doc.close()
    elif x in IMG or x in ("bmp", "tif", "tiff", "gif"):
        from PIL import Image, ImageOps
        import io
        with Image.open(path) as im0:
            frames = getattr(im0, "n_frames", 1) or 1
            i = max(0, min(int(page or 0), frames - 1))
            if frames > 1: im0.seek(i)
            im = ImageOps.exif_transpose(im0).convert("RGB")
        try:
            im.thumbnail((int(width), int(width * 1.6)))
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=82 if width <= 1100 else 94)
            out = ("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), frames, i)
        finally:
            im.close()
    else:
        raise ValueError("Preview is available for PDF and image files only.")
    with _VIEWER_PAGE_LOCK:
        while len(_VIEWER_PAGE_CACHE) >= 48: _VIEWER_PAGE_CACHE.pop(next(iter(_VIEWER_PAGE_CACHE)), None)
        _VIEWER_PAGE_CACHE[ckey] = out
    return out

def _thumb_key(identity):
    return hashlib.sha1(str(identity).encode()).hexdigest()[:24]

def _thumb_disk_get(key):
    try:
        fp = os.path.join(THUMB_DIR, key + ".jpg")
        if os.path.getmtime(fp) < time.time() - 86400:      # previews never linger (privacy)
            os.remove(fp); return ""
        with open(fp, "rb") as f: raw = f.read()
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode() if raw else ""
    except Exception:
        return ""

def _thumb_disk_put(key, raw):
    try:
        os.makedirs(THUMB_DIR, exist_ok=True)
        fp = os.path.join(THUMB_DIR, key + ".jpg")
        with open(fp + ".tmp", "wb") as f: f.write(raw)
        os.replace(fp + ".tmp", fp)
        # keep the cache small + fresh: drop anything older than a day
        for n in os.listdir(THUMB_DIR):
            q = os.path.join(THUMB_DIR, n)
            if time.time() - os.path.getmtime(q) > 86400: os.remove(q)
    except Exception:
        pass

def _thumb_forget(identity):
    key = _thumb_key(identity)
    with _THUMB_LOCK: _THUMB_CACHE.pop(key, None); _THUMB_FAIL.pop(key, None)
    try: os.remove(os.path.join(THUMB_DIR, key + ".jpg"))
    except Exception: pass


# ------------------------------------------------------------------ icon / taskbar identity
LOGO_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><rect width="1024" height="1024" fill="#EA580C"/><rect x="352" y="92" width="320" height="320" rx="40" fill="#fff"/><g fill="#1C1917"><rect x="400" y="142" width="64" height="64" rx="14"/><rect x="416" y="158" width="32" height="32" rx="8" fill="#fff"/><circle cx="432" cy="174" r="9"/><rect x="560" y="142" width="64" height="64" rx="14"/><rect x="576" y="158" width="32" height="32" rx="8" fill="#fff"/><circle cx="592" cy="174" r="9"/><rect x="400" y="302" width="64" height="64" rx="14"/><rect x="416" y="318" width="32" height="32" rx="8" fill="#fff"/><circle cx="432" cy="334" r="9"/><rect x="496" y="150" width="28" height="28" rx="8"/><rect x="464" y="206" width="28" height="28" rx="8"/><rect x="528" y="206" width="28" height="28" rx="8"/><rect x="592" y="206" width="28" height="28" rx="8"/><rect x="496" y="238" width="28" height="28" rx="8"/><rect x="560" y="238" width="28" height="28" rx="8"/><rect x="464" y="270" width="28" height="28" rx="8"/><rect x="528" y="270" width="28" height="28" rx="8"/><rect x="592" y="270" width="28" height="28" rx="8"/><rect x="496" y="302" width="28" height="28" rx="8"/><rect x="560" y="302" width="28" height="28" rx="8"/><rect x="528" y="334" width="28" height="28" rx="8"/><rect x="592" y="334" width="28" height="28" rx="8"/></g><path d="M168 520v-64a48 48 0 0 1 48-48h592a48 48 0 0 1 48 48v64z" fill="#FDBA74"/><path d="M168 520h688v196a48 48 0 0 1-48 48H216a48 48 0 0 1-48-48z" fill="#1C1917"/><circle cx="780" cy="620" r="26" fill="#22C55E"/><rect x="318" y="552" width="388" height="388" rx="32" fill="#fff"/><rect x="318" y="600" width="388" height="8" fill="#E7E5E4"/><path d="M408 764l84 84 160-176" fill="none" stroke="#16A34A" stroke-width="52" stroke-linecap="round" stroke-linejoin="round"/></svg>'


def icon_path():
    """assets/printer.ico: bundled inside the .exe (PyInstaller --add-data) or next to the script."""
    for base in (getattr(sys, "_MEIPASS", None), app_dir(), os.path.dirname(os.path.abspath(__file__))):
        if base:
            p = os.path.join(base, "assets", "printer.ico")
            if os.path.exists(p):
                return p
    return ""


def set_app_user_model_id():
    """Own taskbar identity (otherwise Windows groups the window under python.exe and shows Python's icon). Call BEFORE any window exists."""
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass


def apply_window_icon(title=None, tries=40):
    """Puts printer.ico on this process's window(s): title bar, taskbar and Alt+Tab (pywebview ignores its icon option on Windows)."""
    ico = icon_path()
    if not (IS_WIN and ico):
        return False
    import ctypes
    from ctypes import wintypes
    title = title or APP_NAME
    u32 = ctypes.windll.user32
    u32.LoadImageW.restype = wintypes.HANDLE
    u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    LR_LOADFROMFILE, IMAGE_ICON, WM_SETICON = 0x10, 1, 0x80
    big = u32.LoadImageW(None, ico, IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
    small = u32.LoadImageW(None, ico, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
    if not (big or small):
        return False
    mypid, done = os.getpid(), [False]
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == mypid:
            buf = ctypes.create_unicode_buffer(256); u32.GetWindowTextW(hwnd, buf, 256)
            if buf.value.startswith(title):
                if small: u32.SendMessageW(hwnd, WM_SETICON, 0, small)     # ICON_SMALL (title bar)
                if big: u32.SendMessageW(hwnd, WM_SETICON, 1, big)         # ICON_BIG   (taskbar, Alt+Tab)
                done[0] = True
        return True
    for _ in range(tries):                                                # the window may not exist yet: retry for ~10 s
        u32.EnumWindows(EnumProc(each), 0)
        if done[0]:
            return True
        time.sleep(0.25)
    return False


# ------------------------------------------------------------------ printing
def find_sumatra():
    base = getattr(sys, "_MEIPASS", app_dir())
    for p in [os.path.join(base, "SumatraPDF.exe"), os.path.join(app_dir(), "SumatraPDF.exe"),
              r"C:\Program Files\SumatraPDF\SumatraPDF.exe", r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\SumatraPDF\SumatraPDF.exe")]:
        if os.path.exists(p):
            return p
    raise RuntimeError("SumatraPDF.exe not found (rebuild the app with SumatraPDF.exe in the folder)")


def run(cmd, log):
    if DRY_RUN:
        log("   [dry-run] " + " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd))
        return
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=CNW)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f"print command failed ({r.returncode})").strip()[:150])


PRINT_OPTS = {"paper_bw": "A4", "paper_color": "A4", "paper_passport": "4x6", "paper_id": "A4",
              "bin_bw": "", "bin_color": "", "bin_passport": "", "bin_id": "", "copies_mode": "loop",
              "duplex_bw": "single", "duplex_color": "single", "duplex_a3": "single",
              "duplex_passport": "single", "duplex_id": "single"}   # per job-type profile: paper / tray / side
PRINT_KEYS = ("paper_bw", "paper_color", "paper_passport", "paper_id", "bin_bw", "bin_color", "bin_passport", "bin_id",
              "copies_mode", "duplex_bw", "duplex_color", "duplex_a3", "duplex_passport", "duplex_id")


def order_duplex(order):
    """The customer's own print-side choice from the website/P2P order -> True/False, or None when the order does not say
    (older / WhatsApp orders: then the Printers & Rules default applies)."""
    if not isinstance(order, dict):
        return None
    if order.get("duplex") is not None:
        return bool(order["duplex"]) and str(order["duplex"]).lower() not in ("0", "false", "single")
    if str(order.get("sides") or "").lower() in ("duplex", "double"):
        return True
    if str(order.get("sides") or "").lower() == "single":
        return False
    try:
        o = json.loads(order.get("opts") or "{}")
    except Exception:
        o = {}
    if o.get("duplex") is not None:
        return bool(o["duplex"]) and str(o["duplex"]).lower() not in ("0", "false", "single")
    if str(o.get("sides") or "").lower() in ("duplex", "double"):
        return True
    if str(o.get("sides") or "").lower() == "single":
        return False
    return None


def is_duplex(role, order=None):
    """True = print both sides. The customer's choice on the order wins; the Printers & Rules setting is only the default
    for orders that do not say. Only B&W / Color / A3 queues can duplex (4x6 photos never do)."""
    if role not in ("bw", "color", "a3", "id"):
        return False
    chosen = order_duplex(order)
    if chosen is not None:
        return chosen
    return (PRINT_OPTS.get("duplex_" + role) or "single") == "duplex"


def sumatra_side(role, order=None):
    """SumatraPDF print-setting for the print side. "simplex" is sent EXPLICITLY so a printer whose driver default is 2-sided still prints 1-sided."""
    if role not in ("bw", "color", "a3", "id"): return []
    return ["duplexlong" if is_duplex(role, order) else "simplex"]          # duplexlong = flip on the long edge (normal portrait pages)
PHOTO_FIT = "contain"   # "contain" = whole photo visible (same as the preview) | "cover" = fill the 4x6, crop edges

# Prints a JPG/PNG straight through Windows (GDI+) on the REAL 4x6 paper size of the printer queue.
# SumatraPDF can't select 4x6 and its forced landscape/portrait + "fit" is what distorted the photos.
PHOTO_PS = r'''
param([string]$Printer,[string]$ImgPath,[int]$Copies,[string]$Fit,[int]$Loop=1)
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Printing;
using System.Text.RegularExpressions;

public static class PhotoPrinter
{
    public static string Print(string printer, string file, int copies, string fit, bool loop)
    {
        string info = "";
        using (Image img = Image.FromFile(file))
        {
            try
            {
                int o = (int)img.GetPropertyItem(0x0112).Value[0];
                if (o == 3) img.RotateFlip(RotateFlipType.Rotate180FlipNone);
                else if (o == 6) img.RotateFlip(RotateFlipType.Rotate90FlipNone);
                else if (o == 8) img.RotateFlip(RotateFlipType.Rotate270FlipNone);
            }
            catch { }

            PrintDocument pd = new PrintDocument();
            pd.PrinterSettings.PrinterName = printer;
            if (!pd.PrinterSettings.IsValid) throw new Exception("Printer not found: " + printer);
            pd.PrinterSettings.Copies = (short)(loop ? 1 : copies);      // loop: every copy is its own job - drivers that ignore the copies setting still print N
            pd.PrintController = new StandardPrintController();
            pd.DefaultPageSettings.Margins = new Margins(0, 0, 0, 0);
            pd.DefaultPageSettings.Landscape = false;

            PaperSize found = null;
            foreach (PaperSize s in pd.PrinterSettings.PaperSizes)
            {
                bool bySize = Math.Abs(s.Width - 400) <= 10 && Math.Abs(s.Height - 600) <= 10;
                bool byName = Regex.IsMatch(s.PaperName, "4\\s*[xX\\\"]\\s*6|10\\s*[xX]\\s*15");
                if (bySize || byName) { found = s; break; }
            }
            if (found != null) { pd.DefaultPageSettings.PaperSize = found; pd.PrinterSettings.DefaultPageSettings.PaperSize = found; info = "paper=" + found.PaperName + " " + found.Width + "x" + found.Height; }
            else info = "paper=NOT FOUND (using queue default) - set Paper 4x6 in Photo quality settings";

            pd.PrintPage += delegate(object sender, PrintPageEventArgs e)
            {
                Graphics g = e.Graphics;
                g.PageUnit = GraphicsUnit.Display;                         // always 1/100 inch, whatever the driver default is
                g.ResetTransform();
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.SmoothingMode = SmoothingMode.HighQuality;
                // Real physical page the driver gives us (1/100 inch). Origin = top-left of the PAPER, not of the printable area.
                RectangleF pb = e.PageBounds;
                double pw = pb.Width, ph = pb.Height;
                bool pageLandscape = pw > ph;
                // turn the picture to match the page orientation, so a landscape driver page still gets a full-size, upright print
                Image work = img;
                bool imgLandscape = img.Width > img.Height;
                Bitmap tmp = null;
                if (imgLandscape != pageLandscape)
                {
                    tmp = new Bitmap(img);
                    tmp.SetResolution(img.HorizontalResolution, img.VerticalResolution);
                    tmp.RotateFlip(RotateFlipType.Rotate90FlipNone);
                    work = tmp;
                }
                g.TranslateTransform(-e.PageSettings.HardMarginX, -e.PageSettings.HardMarginY);
                // v2.84 passport cut-off fix: never draw into the printer's
                // unprintable hard margin. Fit inside the printable area
                // (page inset by the hard margins, min 0.08in safety), so
                // outer passport photos / sheet edges are never clipped.
                // v2.90 borderless: hard margin 0 = borderless printer, print
                // at exact full-page size with NO extra inset/shrink. Safe
                // inset applies only when a real hard margin exists.
                double safeX = (double)e.PageSettings.HardMarginX;
                double safeY = (double)e.PageSettings.HardMarginY;
                // v2.89: origin was already translated by -hardMargin, so dst must
                // add it back or the sheet starts at paper edge 0 and the
                // outer row is clipped / boxes print smaller than nominal.
                double bx = safeX + (double)e.PageSettings.HardMarginX, by = safeY + (double)e.PageSettings.HardMarginY, bw2 = pw - 2 * safeX, bh2 = ph - 2 * safeY;
                if (bw2 < 50 || bh2 < 50) { bx = (double)e.PageSettings.HardMarginX; by = (double)e.PageSettings.HardMarginY; bw2 = pw; bh2 = ph; }
                double iw = work.Width, ih = work.Height;
                double ir = iw / ih, pr = bw2 / bh2;
                RectangleF src, dst;
                if (fit == "cover")
                {
                    double sw, sh;
                    if (ir > pr) { sh = ih; sw = sh * pr; } else { sw = iw; sh = sw / pr; }
                    src = new RectangleF((float)((iw - sw) / 2), (float)((ih - sh) / 2), (float)sw, (float)sh);
                    dst = new RectangleF((float)bx, (float)by, (float)bw2, (float)bh2);
                }
                else
                {
                    double dw, dh;
                    if (ir > pr) { dw = bw2; dh = bw2 / ir; } else { dh = bh2; dw = bh2 * ir; }
                    src = new RectangleF(0f, 0f, (float)iw, (float)ih);
                    dst = new RectangleF((float)(bx + (bw2 - dw) / 2), (float)(by + (bh2 - dh) / 2), (float)dw, (float)dh);
                }
                using (ImageAttributes ia = new ImageAttributes())
                {
                    ia.SetWrapMode(WrapMode.TileFlipXY);                  // no edge halo
                    PointF[] pts = new PointF[] { new PointF(dst.Left, dst.Top), new PointF(dst.Right, dst.Top), new PointF(dst.Left, dst.Bottom) };
                    g.DrawImage(work, pts, src, GraphicsUnit.Pixel, ia);
                }
                if (tmp != null) tmp.Dispose();
                info += " | page=" + Math.Round(pw) + "x" + Math.Round(ph) + " (1/100in) hardMargin=" + Math.Round((double)e.PageSettings.HardMarginX) + "," + Math.Round((double)e.PageSettings.HardMarginY) + " safeInset=" + Math.Round(safeX) + "," + Math.Round(safeY) + " dpi=" + e.PageSettings.PrinterResolution.X;
                e.HasMorePages = false;
            };
            for (int k = 0; k < (loop ? copies : 1); k++) pd.Print();
        }
        return info;
    }
}
"@
Write-Output ([PhotoPrinter]::Print($Printer, $ImgPath, $Copies, $Fit, ($Loop -ne 0)))
'''


def print_photo_gdi(path, copies, printer, log):
    ps1 = os.path.join(os.path.dirname(path), "photo_print.ps1")
    with open(ps1, "w", encoding="utf-8-sig") as f:
        f.write(PHOTO_PS)
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
           "-Printer", printer, "-ImgPath", path, "-Copies", str(copies), "-Fit", PHOTO_FIT,
           "-Loop", "0" if (PRINT_OPTS.get("copies_mode") or "loop") == "driver" else "1"]
    if DRY_RUN:
        log("   [dry-run] " + " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd)); return
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, creationflags=CNW)
    if r.stdout.strip():
        log("   " + r.stdout.strip().replace("\n", " | "))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "photo print failed").strip()[:150])


def is_passport(o):
    try: kind = json.loads(o.get("opts") or "{}").get("kind")
    except Exception: kind = None
    if not (kind == "passport" and (o.get("paper") or "") == "4x6" and bool(o.get("files"))):
        return False
    # the website's passport maker already uploads a FINISHED sheet ("passport_sheet.jpg": photos placed, background handled)
    # -> print it as it is. Only raw photos (e.g. from WhatsApp) get background removal + sheet building here.
    return not str((o["files"][0] or {}).get("name") or "").lower().startswith(READY_SHEET)


PASSPORT_PER = {"35x45": 8, "2x2": 2, "25x35": 12, "30x35": 12, "4x6": 1}   # photos per 4x6 sheet (matches website)
def passport_counts(o):
    """(photos, sheets) for a passport order. Bot orders: copies = photo count.
    Web/manual orders: copies = sheets already. One sheet = one printed page."""
    try: opt = json.loads(o.get("opts") or "{}") or {}
    except Exception: opt = {}
    if not isinstance(opt, dict): opt = {}
    copies = max(1, int(o.get("copies") or 1))
    sheets = int(opt.get("sheets") or o.get("sheets") or 0)
    photos = int(opt.get("photos") or o.get("photos") or 0)
    if opt.get("size") in PASSPORT_PER:
        photos = photos or copies
        sheets = sheets or -(-photos // PASSPORT_PER[opt["size"]])
    return photos, max(1, sheets or copies)
READY_SHEET = "passport_sheet"


def passport_size(o):
    """Photo size the WhatsApp customer chose (order opts "size": 35x45 | 2x2 | 25x35 | 30x35 | 4x6). Empty = default 35x45 mm."""
    try: return str(json.loads(o.get("opts") or "{}").get("size") or "")
    except Exception: return ""


def passport_bg_remove(o):
    """V2.73: passport sizes always remove the background; the 4x6 full photo
    keeps the ORIGINAL background by default and removes only when the
    customer asked (preview reply remove/yes, recorded by the bot in
    pp-bg-overrides.json, or opts bg_remove from the website)."""
    size = passport_size(o)
    try:
        import passport_sheet as _ps
        size = _ps.normalize_size(size) if size else size
    except Exception:
        pass
    if size != "4x6":
        return True
    # Customer's latest explicit preview choice wins; otherwise the website
    # opts bg_remove (same name as Android/website); default original.
    try:
        with open(os.path.join(app_dir(), "pp-bg-overrides.json"), encoding="utf-8") as fh:
            ov = (json.load(fh) or {}).get(str(o.get("id")))
        if ov is not None:
            return bool(ov.get("remove"))
    except Exception:
        pass
    try: opt = json.loads(o.get("opts") or "{}") or {}
    except Exception: opt = {}
    for k in ("bg_remove", "remove_bg", "background_remove"):
        if k in opt:
            return opt[k] is True or str(opt[k]).lower() in ("1", "true", "yes", "remove")
    return False


def passport_sheets(src, copies, outdir, cfg, log, size="", remove_bg=None):
    """Photo -> turned upright -> background removed (4x6 full photo: original
    kept unless remove_bg) -> face inside the guide oval -> chosen size ->
    4x6 sheet PNG(s) at 300 DPI (see passport_sheet.py)."""
    import passport_sheet                              # bundled next to the app (also shipped as a data file for the external-python rembg call)
    return passport_sheet.build_passport_sheets(src, copies, outdir, cfg.get("passport_bg") or "white", log, cfg.get("removebg_key") or read_config_env("REMOVEBG_API_KEY"), size, remove_bg)


_PP_CACHE_LOCK = threading.Lock() if 'threading' in globals() else None

def _pp_order_opts(o):
    try:
        v = json.loads(o.get("opts") or "{}") or {}
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}

def pp_batch_sheets(o, cfg, log, src_paths=None, size_override=None, copies_override=None):
    """v2.89 batch + auto-crop cache.

    Every portrait file in the order gets its own sheet(s) (copies =
    photos per portrait), built together in one go. Sheets are cached
    under app_dir()/pp-cache keyed by order+files+size+copies+bg, so
    the pre-build on arrival (auto-crop as soon as the photo reaches
    the Agent), the sheet preview and the final print all reuse the
    exact same sheet image. Returns list of sheet paths, portrait by
    portrait. src_paths: local files already on this PC (P2P/print);
    otherwise files are downloaded from the website."""
    import hashlib
    files = o.get("files") or []
    if not files:
        raise RuntimeError("no file on order")
    size = size_override or passport_size(o) or "30x35"
    copies = copies_override or max(1, int(o.get("copies") or _pp_order_opts(o).get("photos") or 12))
    remove_bg = True if size_override else passport_bg_remove(o)
    sig_src = "|".join(str(f.get("id") or f.get("name") or "") for f in files)
    key = hashlib.sha1(f"{o.get('id')}|{sig_src}|{size}|{copies}|{remove_bg}|v289".encode()).hexdigest()[:20]
    # privacy: cached customer sheets never linger over 2 hours
    try:
        _root = os.path.join(app_dir(), "pp-cache")
        for _d in os.listdir(_root):
            _p = os.path.join(_root, _d)
            if os.path.isdir(_p) and time.time() - os.path.getmtime(_p) > 7200:
                shutil.rmtree(_p, ignore_errors=True)
    except Exception:
        pass
    base = os.path.join(app_dir(), "pp-cache", key)
    marker = os.path.join(base, "sheets.json")
    try:
        with open(marker, encoding="utf-8") as fh:
            cached = json.load(fh)
        if cached and all(os.path.exists(x) for x in cached):
            return cached
    except Exception:
        pass
    os.makedirs(base, exist_ok=True)
    sheets = []
    for idx, f in enumerate(files):
        sub = os.path.join(base, f"p{idx + 1}")
        os.makedirs(sub, exist_ok=True)
        if src_paths and idx < len(src_paths) and src_paths[idx]:
            src = src_paths[idx]
        else:
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(f.get("name") or "photo.jpg"))
            src = os.path.join(sub, "src_" + safe)
            if not os.path.exists(src):
                download(cfg, f["id"], src)
        log(f"   passport photo {idx + 1}/{len(files)}: auto-crop + background clear + sheet…")
        sheets.extend(passport_sheets(src, copies, sub, cfg, log, size, remove_bg))
    try:
        with open(marker, "w", encoding="utf-8") as fh:
            json.dump(sheets, fh)
    except Exception:
        pass
    return sheets



def sig_stamped_copy(path, log):
    """Signed PDF (e-Aadhaar etc.) -> temp copy with the website's signature
    badge stamped on it, via node sig-verify.js. Returns the temp path, or
    None to print the original exactly as before (unsigned, already
    stamped, encrypted, node missing, or any error - always fail-open)."""
    try:
        if os.path.getsize(path) > 64 * 1024 * 1024:
            return None                     # huge file: never slow the print queue for a badge
        with open(path, "rb") as fh:
            head = fh.read(8)
            if not head.startswith(b"%PDF"):
                return None
            data = head + fh.read()
        if b"/ByteRange" not in data or b"therajesh-sig-badge" in data:
            return None                     # unsigned, or badge already stamped (WA/Telegram intake)
        node = node_exe()
        script = os.path.join(app_dir(), "sig-verify.js")
        if not node or not os.path.exists(script):
            log("   signed PDF, but Node/sig-verify.js not found - printing without the signature badge")
            return None
        fd, out = tempfile.mkstemp(prefix="sigbadge_", suffix=".pdf")
        os.close(fd)
        try:
            r = subprocess.run([node, script, "stamp", path, out], capture_output=True,
                               text=True, timeout=40, creationflags=CNW, cwd=app_dir())
            if r.returncode == 0 and os.path.getsize(out) > 0:
                verdict = ""
                try:
                    j = json.loads((r.stdout or "").strip().splitlines()[-1])
                    verdict = j.get("kind", "") + (f" ({j['signer']})" if j.get("signer") else "")
                except Exception:
                    pass
                log(f"   signed PDF verified: {verdict or 'badge stamped'} - printing with signature badge")
                return out
            if r.returncode != 3:
                log(f"   signed-PDF badge failed ({(r.stderr or '').strip()[:120]}) - printing the original")
        except Exception as e:
            log(f"   signed-PDF badge failed ({e}) - printing the original")
        try:
            os.unlink(out)
        except OSError:
            pass
        return None
    except Exception:
        return None


def sniff_image(path):
    """True when the file bytes are an image, whatever the name says (WhatsApp
    documents can arrive as .bin). Magic bytes only - no decode yet."""
    try:
        with open(path, "rb") as fh:
            h = fh.read(16)
    except Exception:
        return False
    if h[:2] == b"\xff\xd8" or h[:8] == b"\x89PNG\r\n\x1a\n" or h[:6] in (b"GIF87a", b"GIF89a"):
        return True
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return True
    if h[:2] == b"BM" or h[:4] in (b"II*\x00", b"MM\x00*"):
        return True
    if h[4:8] == b"ftyp" and h[8:12] in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif", b"avis"):
        return True
    return False


def load_print_image(path):
    """Decode any customer photo into a clean upright RGB image on white.
    v2.39: raw WhatsApp JPG/PNG/WebP used to go straight to SumatraPDF / the
    printer, which could silently emit a BLANK page (progressive/CMYK JPEG,
    alpha PNG, WebP, EXIF rotation, .bin name). Decoding here means a bad
    file fails loudly with a clear error instead of blank paper."""
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as im0:
            im0.seek(0)                                   # first frame of GIF/multi-page TIFF
            im = ImageOps.exif_transpose(im0)
            im.load()
            if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")                    # CMYK / palette / grey -> plain RGB
            return im.copy()
    except Exception as e:
        raise RuntimeError(f"Photo could not be read ({e}) - ask the customer to resend it as JPG/PNG")


def image_to_print_pdf(path, paper="A4"):
    """Photo -> clean one-page PDF (whole photo visible, small margin,
    landscape photo on a landscape page). SumatraPDF then prints a normal
    PDF page, exactly like a document - no raw-image blank pages."""
    from PIL import Image
    im = load_print_image(path)
    dpi = 200
    pw, ph = (1654, 2339) if paper != "A3" else (2339, 3307)     # A4 / A3 at 200 dpi
    if im.width > im.height:
        pw, ph = ph, pw
    margin = 100
    box = (pw - 2 * margin, ph - 2 * margin)
    im.thumbnail(box, Image.LANCZOS)
    page = Image.new("RGB", (pw, ph), (255, 255, 255))
    page.paste(im, ((pw - im.width) // 2, (ph - im.height) // 2))
    fd, out = tempfile.mkstemp(prefix="photo_", suffix=".pdf")
    os.close(fd)
    page.save(out, "PDF", resolution=float(dpi))
    return out


def image_to_clean_jpg(path):
    """Photo -> clean baseline JPEG for the 4x6 GDI photo path."""
    im = load_print_image(path)
    fd, out = tempfile.mkstemp(prefix="photo_", suffix=".jpg")
    os.close(fd)
    im.save(out, "JPEG", quality=92)
    return out


def print_one(order, path, name, orient, role, printer, log):
    copies = max(1, int(order.get("copies") or 1))
    x = ext(name)
    if x == "pdf" and role in ("bw", "color", "a3") and not name.endswith("-sigbadge.pdf"):
        # web / P2P / manual document orders: stamp the signature badge on
        # signed PDFs (WA/Telegram files arrive already stamped and are
        # skipped by the marker check inside). Fail-open, cash/P2P rules
        # are decided before print_one is ever called.
        stamped = sig_stamped_copy(path, log)
        if stamped:
            try:
                return print_one(order, stamped, name[:-4] + "-sigbadge.pdf", orient, role, printer, log)
            finally:
                try:
                    os.unlink(stamped)
                except OSError:
                    pass
    if x in IMG or sniff_image(path):
        # v2.39 blank-photo fix: NEVER hand the raw customer image to
        # SumatraPDF/the printer. 4x6 keeps the GDI photo path but on a
        # clean re-encoded JPEG; every other size prints a clean PDF page.
        if IS_WIN and role in ("photo", "passport", "id") and (order.get("paper") or "") == "4x6":
            clean = image_to_clean_jpg(path)
            try:
                return print_photo_gdi(clean, copies, printer, log)
            finally:
                try: os.unlink(clean)
                except OSError: pass
        paper = "A3" if role == "a3" or (order.get("paper") or "") == "A3" else "A4"
        pdf = image_to_print_pdf(path, paper)
        try:
            return print_one(order, pdf, "photo-print.pdf", None, role, printer, log)
        finally:
            try: os.unlink(pdf)
            except OSError: pass
    if x in OFFICE:
        soffice = shutil.which("soffice") or next((p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                                                               r"C:\Program Files (x86)\LibreOffice\program\soffice.exe") if os.path.exists(p)), None)
        if soffice:
            out = tempfile.mkdtemp(prefix="conv_")
            try:
                run([soffice, "--headless", "--convert-to", "pdf", "--outdir", out, path], log)
                pdf = os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ".pdf")
                if DRY_RUN and not os.path.exists(pdf):
                    pdf = path
                return print_one(order, pdf, os.path.basename(pdf), orient, role, printer, log)
            finally:
                shutil.rmtree(out, ignore_errors=True)   # converted customer document never lingers in temp
        if IS_WIN:
            log("   (Office file without LibreOffice: printed by its own app, default settings)")
            for _ in range(copies):
                if DRY_RUN: log(f"   [dry-run] printto {path} -> {printer}")
                else: os.startfile(path, "printto", f'"{printer}"'); time.sleep(8)
            return
        raise RuntimeError("Install LibreOffice to print Word/Excel/PowerPoint")

    if IS_WIN:
        # SumatraPDF's copy syntax is "Nx" (e.g. "5x"). The old "copies=5" is not part of its grammar -> it was ignored and ONE copy came out.
        # copies_mode "loop" (default): N separate 1-copy jobs = exactly N prints on every driver (Canon G-series ignore dmCopies);
        # copies_mode "driver": one job with "Nx" (faster, only if the driver honours it).
        jobs, per_job = (1, copies) if (PRINT_OPTS.get("copies_mode") or "loop") == "driver" else (copies, 1)
        s = ([f"{per_job}x"] if per_job > 1 else []) + ["fit"]
        if role in ("bw", "color", "passport", "id"):
            paper = order.get("paper") if role in ("passport", "id") and order.get("paper") in ("A4", "A3") else (PRINT_OPTS.get("paper_" + role) or "A4")
            if paper == "4x6": paper = "A4"      # 4x6 images go through the photo (GDI) path above
            s += ["monochrome" if role == "bw" else "color", "paper=" + paper] + sumatra_side(role, order)
            b = re.sub(r"\D", "", PRINT_OPTS.get("bin_" + role) or "")
            if b: s.append("bin=" + b)
        elif role == "photo":
            s += ["color"]                       # paper size + HIGH quality come from the photo queue's saved preferences
        elif role == "a3":
            s += ["color" if order.get("color") else "monochrome", "paper=A3"] + sumatra_side(role, order)
        if x in IMG and role not in ("photo", "passport", "id") and orient in ("landscape", "portrait"):   # forced orientation distorted 4x6 prints
            s.append(orient)
        cmd = ["SumatraPDF.exe" if DRY_RUN else find_sumatra(), "-print-to", printer,
               "-print-settings", ",".join(s), "-silent", path]
        for k in range(jobs):
            run(cmd, log)
            if jobs > 1:
                log(f"   copy {k + 1}/{jobs} sent")
                if k < jobs - 1 and not DRY_RUN: time.sleep(0.4)
    else:                                         # macOS/Linux (CUPS) - for testing
        cmd = ["lp", "-d", printer, "-n", str(copies), "-o", "fit-to-page",
               "-o", "print-color-mode=" + ("monochrome" if role == "bw" else "color")]
        if role in ("bw", "color", "a3", "id"):
            cmd += ["-o", "sides=two-sided-long-edge" if is_duplex(role, order) else "sides=one-sided"]
        if role in ("photo", "passport", "id") and (order.get("paper") or "") == "4x6":
            cmd += ["-o", "media=4x6", "-o", "print-quality=5"]
        elif role in ("bw", "color", "passport", "id"):
            cmd += ["-o", "media=" + (PRINT_OPTS.get("paper_" + role) or "A4")]
        run(cmd + [path], log)


# ------------------------------------------------------------------ P2P first priority (v1.5)
def p2p_eligible(o):
    """A P2P order that may print without waiting for the owner: paid / cash already
    received / free, and still waiting. Cash-pending is NEVER eligible."""
    return bool(o.get("p2p")) and o.get("status") in ("pending", "approved") and \
        o.get("pay_status") in ("paid", "cash_received", "free")

def ist_day_start_ms(now_ms=None):
    IST, DAY = 19800000, 86400000
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    return (now_ms + IST) // DAY * DAY - IST

def queue_priority_key(o):
    """Live Queue order (owner rule): newest active order first, print-complete
    (finished) orders at the very bottom, newest finished first there."""
    fin = o.get("status") in ("printed", "rejected")
    return (1 if fin else 0, -(o.get("created_at") or 0))

# ------------------------------------------------------------------ the agent (background worker)
class Agent:
    def __init__(self, cfg, ui):
        self.cfg, self.ui = cfg, ui
        self.stop = threading.Event()
        self.paused = False
        self.force = queue.Queue()
        self.pending = {}
        self.printers = []
        self.warned = set()
        self.last_conn = None
        self.warned_net = False
        self.shop = ""
        self.last_ok = None
        self.wake = threading.Event()      # set() = poll the website right now
        self.live_ts = 0.0                 # last time the live-wake watcher got an answer from the website
        self.on_wake = None                # callback() – also wake the Mirror
        self.p2p_lock = threading.Lock()   # one P2P job at a time (SumatraPDF / spooler never get two overlapping jobs)
        self.print_lock = threading.Lock()  # ONE job prints at a time across P2P + server, so P2P priority is real
        self.autoprint = lambda: True       # website "Auto-print paid online orders" rule (set by run_webview_gui)

    # -- printers refresh thread
    pwake = threading.Event()        # set() = re-scan the printers right now
    idle = False                      # True while the window is hidden in the tray -> everything polls more slowly
    _rescan_ts = 0.0

    def printers_loop(self):
        """One printer scan at a time (single thread, nothing can pile up). Every 20 s (60 s while hidden) – and at once when asked."""
        while not self.stop.is_set():
            try:
                new = list_printers()
                if new or not self.printers:
                    if new != self.printers:
                        self.printers = new
                        self.ui.event("printers")
            except Exception:
                pass
            self.pwake.wait(60 if self.idle else 20); self.pwake.clear()

    def pstate(self, name):
        for p in self.printers:
            if p["name"] == name:
                return p["state"]
        return None

    # -- routing: which printer/profile does this order use?
    def route(self, o):
        """Job type -> its saved profile, automatically. No per-job selection."""
        paper = o.get("paper") or "A4"; kind = order_kind(o)
        if kind == "passport": role = "passport"
        elif kind == "id": role = "id"
        elif paper == "A3": role = "a3"
        elif paper == "4x6" or kind == "photo": role = "photo"
        else: role = "color" if o.get("color") else "bw"
        roles = self.cfg["roles"]
        chain = {"passport": ("passport", "photo", "color"), "id": ("id", "color", "photo"),
                 "photo": ("photo", "passport", "color"), "color": ("color", "bw"),
                 "bw": ("bw", "color"), "a3": ("a3",)}[role]
        printer = next((roles.get(r) for r in chain if roles.get(r)), "")
        return role, printer

    def summary(self, o, role):
        n = len(o.get("files", []))
        mode = {"passport": "Passport", "id": "ID Card", "photo": "Photo 4×6 HQ", "a3": "A3"}.get(role) or ("Colour" if o.get("color") else "B&W")
        side = " · 2-sided" if is_duplex(role, o) else " · 1-sided"
        return f"{n} file(s) · ×{o.get('copies')} · {mode} · {o.get('paper') or 'A4'}{side}"

    def conn(self, state):
        if state != self.last_conn:
            self.last_conn = state
            self.ui.event("conn", state)

    def fail(self, oid, reason):
        self.ui.log(f"FAILED {oid}: {reason}")
        try: api(self.cfg, "POST", f"/api/agent/fail/{oid}", {"reason": reason[:180]})
        except Exception: pass

    def process(self, o):
        oid = o["id"]; role, printer = self.route(o); summ = self.summary(o, role)
        if not o.get("files"):
            self.ui.job(oid, summ, "✖ No files"); return self.fail(oid, "Order has no files - nothing to print")
        if not printer:
            self.ui.job(oid, summ, "⚠ No printer chosen - waiting"); return
        if self.pstate(printer) == "Offline" and time.time() - self._rescan_ts > 10:
            self._rescan_ts = time.time()            # the cached state may be up to 20 s old: look again before holding the job
            try: self.printers = list_printers()
            except Exception: pass
        if self.pstate(printer) in ("Offline", None):
            if oid not in self.warned:
                self.warned.add(oid); self.ui.log(f"{printer} is OFFLINE or not found - order {oid} is waiting. Turn the printer on / check Printers & Rules.")
            self.ui.job(oid, summ, "⚠ Printer offline - waiting"); return
        try:
            if not api(self.cfg, "POST", f"/api/agent/claim/{oid}").get("claimed"):
                return
        except Exception as e:
            self.ui.log(f"Claim failed for {oid}: {e} (will retry)"); return
        self.warned.discard(oid); self.pending.pop(oid, None)
        self.ui.job(oid, summ, "🖨 Printing…")
        self.ui.log(f"PRINTING {oid} on '{printer}': {summ}")
        tmp = tempfile.mkdtemp(prefix=f"order_{oid}_")
        try:
            try: orient = json.loads(o.get("opts") or "{}").get("orient") or []
            except Exception: orient = []
            if is_passport(o):                                         # v2.89: batch - every portrait, one order/payment
                self.ui.log(f"   passport batch: {len(o['files'])} photo(s), auto-crop + background clear + sheet(s)…")
                sheets = pp_batch_sheets(o, self.cfg, self.ui.log)
                for n, sp in enumerate(sheets, 1):
                    print_one(dict(o, copies=1), sp, os.path.basename(sp), None, "passport", printer, self.ui.log)     # each sheet once; N photos are ON the sheet
                    self.ui.log(f"   sent: passport sheet {n}/{len(sheets)}")
            else:
              for i, f in enumerate(o["files"]):
                safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in f["name"]) or f"file{i}"
                p = os.path.join(tmp, f"{i}_{safe}")
                download(self.cfg, f["id"], p)
                print_one(o, p, f["name"], orient[i] if i < len(orient) else None, role, printer, self.ui.log)
                self.ui.log(f"   sent: {f['name']}")
            try: api(self.cfg, "POST", f"/api/agent/printed/{oid}")      # customer's tracker: Print done
            except Exception: pass
            self.ui.job(oid, summ, "✔ Printed")
            shutil.rmtree(tmp, ignore_errors=True)                       # 1) wipe the temporary copy from this PC
            pc_ok = not os.path.exists(tmp)
            self.ui.log(f"   temporary files wiped from this PC: {'yes' if pc_ok else 'NO - check folder ' + tmp}")
            try:
                api(self.cfg, "POST", f"/api/agent/done/{oid}", {"pc_deleted": pc_ok})   # 2) then the server deletes its copy
                self.ui.log(f"DONE {oid} (files deleted from this PC and from the server)")
            except Exception as e:
                self.ui.log(f"Printed {oid}, but the server acknowledgement failed ({e}). NOT marked failed - check the counter before reprinting.")
        except Exception as e:
            self.ui.job(oid, summ, "✖ Failed: " + str(e)[:60]); self.fail(oid, str(e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def print_p2p(self, oid):
        """Prints an order that arrived through P2P (files are already on this PC; nothing is downloaded, the website is not involved)."""
        o = P2P.get(oid)
        if not o: return
        if self.paused:
            self.ui.log(f"Printing is paused - P2P order {oid} was not printed.")
            return P2P.finish(oid, False, "Printing is paused - resume, then press Retry")
        with self.print_lock, self.p2p_lock:
            role, printer = self.route(o); summ = self.summary(o, role)
            if not printer:
                self.ui.job(oid, summ, "✖ No printer chosen"); self.ui.log(f"FAILED {oid}: No printer chosen for {ROLE_TITLE[role]}")
                return P2P.finish(oid, False, f"No printer chosen for {ROLE_TITLE[role]} - open Printers & Rules")
            if self.pstate(printer) == "Offline":
                try: self.printers = list_printers()
                except Exception: pass
            if self.pstate(printer) == "Offline":
                self.ui.job(oid, summ, "⚠ Printer offline"); self.ui.log(f"{printer} is OFFLINE - P2P order {oid} was not printed. Turn the printer on and press Retry.")
                return P2P.finish(oid, False, f"{printer} is offline - turn it on, then press Retry")
            self.ui.job(oid, summ, "🖨 Printing…"); self.ui.log(f"PRINTING {oid} (P2P) on '{printer}': {summ}")
            tmp = tempfile.mkdtemp(prefix=f"p2p_{oid}_")
            try:
                paths = P2P.paths(oid)
                if not paths or any(not p for p in paths): raise RuntimeError("the file is no longer on this PC")
                try: orient = json.loads(o.get("opts") or "{}").get("orient") or []
                except Exception: orient = []
                if is_passport(o):
                    self.ui.log(f"   passport batch (P2P): {len(paths)} photo(s), auto-crop + background clear + sheet(s)…")
                    sheets = pp_batch_sheets(o, self.cfg, self.ui.log, src_paths=paths)
                    for n, sp in enumerate(sheets, 1):
                        print_one(dict(o, copies=1), sp, os.path.basename(sp), None, "passport", printer, self.ui.log)
                        self.ui.log(f"   sent: passport sheet {n}/{len(sheets)}")
                else:
                    for i, (p, f) in enumerate(zip(paths, o["files"])):
                        print_one(o, p, f["name"], orient[i] if i < len(orient) else None, role, printer, self.ui.log)
                        self.ui.log(f"   sent: {f['name']}")
                self.ui.job(oid, summ, "✔ Printed"); self.ui.log(f"DONE {oid} (P2P)")
                P2P.finish(oid, True)
            except Exception as ex:
                self.ui.job(oid, summ, "✖ Failed: " + str(ex)[:60]); self.ui.log(f"FAILED {oid}: {ex}")
                P2P.finish(oid, False, str(ex))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

    def drain_p2p_priority(self):
        """Print every eligible P2P order (paid, waiting) BEFORE any server order.
        Cash-pending P2P is never touched here - it still needs Cash Received."""
        if self.paused or not self.autoprint():
            return 0
        done = 0
        while not self.paused:
            ready = sorted([o for o in P2P.list_public() if p2p_eligible(o)],
                           key=lambda o: o.get("created_at") or 0)
            if not ready:
                break
            ok, _msg = P2P.action("approve", ready[0]["id"])   # sets printing + prints on its thread, under print_lock
            if not ok:
                break
            done += 1
            # wait for this P2P job to leave "printing" so the next one / server job stays behind it
            for _ in range(600):
                cur = P2P.get(ready[0]["id"])
                if not cur or cur.get("status") != "printing":
                    break
                time.sleep(0.5)
        return done

    def poll_once(self):
        _resp = api(self.cfg, "GET", "/api/agent/jobs")
        orders = _resp.get("orders", [])
        self.fast = bool(_resp.get("fast"))      # a customer is paying right now -> poll quickly so the payment is confirmed in seconds
        self.conn("ok"); self.warned_net = False; self.last_ok = time.time()
        if not self.shop:
            try: self.shop = str(api(self.cfg, "GET", "/api/config").get("shop") or "")
            except Exception: pass
        ids = {o["id"] for o in orders}
        forced = set()
        while not self.force.empty():
            forced.add(self.force.get())
        self.drain_p2p_priority()        # P2P first: eligible direct orders print before Web/WhatsApp/Telegram
        for o in orders:
            if self.cfg["auto"] or o["id"] in forced:
                self.drain_p2p_priority()  # a P2P order that arrived mid-batch still jumps the next server job
                with self.print_lock:
                    self.process(o)
            else:
                role, _ = self.route(o)
                self.pending[o["id"]] = o
                self.ui.job(o["id"], self.summary(o, role), "⏸ Waiting - press Print")
        for gone in [i for i in self.pending if i not in ids]:
            self.pending.pop(gone, None); self.ui.job_remove(gone)

    def watch_loop(self):
        """Live wake: the website holds this request open (<= 20 s) and answers the moment a NEW approved / cash order exists."""
        known, cash = set(), set()
        while not self.stop.is_set():
            if self.paused or not self.cfg.get("key"):
                self.stop.wait(5); continue
            try:
                d = api(self.cfg, "GET", "/api/agent/wait?watch=jobs,cash&known=" + ",".join(sorted(known)) + "&cash=" + ",".join(sorted(cash)), timeout=35)
                self.live_ts = time.time()
                known, cash = set(d.get("ids") or []), set(d.get("cash") or [])
                if d.get("ready"):
                    self.wake.set()
                    if self.on_wake:
                        try: self.on_wake()
                        except Exception: pass
            except urllib.error.HTTPError as e:
                self.stop.wait(60 if e.code == 401 else 15)      # old website without /agent/wait (404) -> normal polling still works
            except Exception:
                self.stop.wait(5)

    def loop(self):
        fails = 0        # v1.9: one missed poll must NOT flip the badge to Offline
        while not self.stop.is_set():
            if self.paused:
                self.conn("paused"); fails = 0
            else:
                try:
                    self.poll_once(); fails = 0
                except urllib.error.HTTPError as e:
                    if e.code == 401:
                        self.conn("badkey"); fails = 0
                    else:
                        fails += 1
                        # Offline only after 3 misses in a row AND nothing heard
                        # from the website (jobs poll or live-wake) for 60 s.
                        if fails >= 3 and time.time() - max(self.last_ok or 0, self.live_ts) > 60:
                            self.conn("offline")
                except Exception as e:
                    fails += 1
                    if fails >= 3 and time.time() - max(self.last_ok or 0, self.live_ts) > 60:
                        self.conn("offline")
                    if not self.warned_net and fails >= 3:
                        self.warned_net = True; self.ui.log(f"Waiting for internet/server… ({e})")
            if fails:
                self.wake.wait(3.0)          # quick retry so a brief hiccup heals in seconds
            elif getattr(self, "fast", False): self.wake.wait(3.0)
            elif time.time() - self.live_ts < 45: self.wake.wait(15.0)      # live wake is working -> the poll is only a safety net
            else: self.wake.wait(max(5.0, float(self.cfg.get("poll", 5))))   # V2.61 minimize/idle must not slow live polling
            self.wake.clear()


# ------------------------------------------------------------------ counter (admin page) window
PROXY_PORT = None          # set when the local counter bridge is running
KEY_PLACEHOLDER = "__agent__"      # the page only ever sees this; the real agent key is added by the local bridge below


def counter_url(cfg):
    from urllib.parse import quote
    theme = "dark" if cfg.get("theme") == "dark" else "light"      # the Counter page switches to the same theme as the Agent (?theme=dark|light)
    if PROXY_PORT:                                       # embedded counter: served by the local bridge below (same origin, agent key added by the agent)
        return f"http://127.0.0.1:{PROXY_PORT}/counter.html?theme={theme}"
    u = cfg["site"].rstrip("/") + "/counter.html?theme=" + theme
    return u + ("#key=" + quote(cfg["key"], safe="") if cfg.get("key") else "")          # the page signs in from this and clears it


_PROXY_RETRY_AT = [0.0]


def ensure_counter_bridge(cfg, log=None):
    """Start the local counter bridge if it is not running (retry at most every 30 s). Returns the port or None."""
    global PROXY_PORT
    if PROXY_PORT: return PROXY_PORT
    if time.time() - _PROXY_RETRY_AT[0] < 30: return None
    _PROXY_RETRY_AT[0] = time.time()
    try:
        _srv, PROXY_PORT = start_counter_proxy(cfg, log)
        if log: log("Counter bridge started (Counter tab + P2P receiver).")
    except Exception as e:
        if log: log(f"Counter bridge could not start ({e}); will retry.")
    return PROXY_PORT


def p2p_receiver_url():
    return f"http://127.0.0.1:{PROXY_PORT}/__agent/p2p-receiver.html" if PROXY_PORT else ""


def check_admin(cfg):
    """Asks the website whether the saved agent key may open the counter -> none / ok / wrong / offline / error"""
    key = cfg.get("key") or ""
    if not key: return "none"
    try:
        req = urllib.request.Request(cfg["site"].rstrip("/") + "/api/admin/ping",
                                     headers={"x-agent-key": key, "user-agent": "WindowsAgent/" + APP_VERSION})
        urllib.request.urlopen(req, timeout=15).read(); return "ok"
    except urllib.error.HTTPError as e:
        return "wrong" if e.code in (401, 403) else "error"
    except urllib.error.URLError:
        return "offline"
    except Exception:
        return "error"


# ------------------------------------------------------------------ P2P inbox  (customer -> browser WebRTC -> hidden receiver page -> localhost -> here)
# Files that customers send through the website's "Direct P2P" never touch Cloudflare. The hidden receiver page (served by the bridge below)
# owns the PeerJS id, receives the file over WebRTC and posts it to 127.0.0.1; this inbox stores it on disk and shows it in Live Queue.
P2P_DIR = os.path.join(CONFIG_DIR, "p2p_inbox")
P2P_ID_RX = re.compile(r"^P2P-[A-Z0-9]{4,12}$")
P2P_KEEP_S = 24 * 3600            # an order nobody touched is dropped after 24 h (same as the browser counter)
P2P_REPRINT_S = 60 * 60           # "Keep files 1 hour for Reprint" ON -> files stay this long after printing (v1.5: was 30 min; a saved ON simply holds 60 min now)
P2P_MAX_FILES = 20                 # same as the website
P2P_MAX_FILE = 200 * 1024 * 1024   # direct P2P limit on the website (web upload stays 25 MB)
P2P_MAX_ORDER = 200 * 1024 * 1024  # whole-order P2P limit
P2P_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
             "doc": "application/msword", "xls": "application/vnd.ms-excel", "ppt": "application/vnd.ms-powerpoint",
             "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
             "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}


def safe_fname(name, fallback="file"):
    s = "".join(c if (c.isalnum() or c in "._-") else "_" for c in str(name or ""))[:100].strip("._")
    return s or fallback


class P2PInbox:
    def __init__(self):
        self.lock = threading.RLock()
        self.orders = {}                  # oid -> order (same shape as /api/admin/orders rows + p2p:True); keys starting with "_" are private
        self.enabled = True
        self.status = {"state": "connecting"}; self.status_ts = 0.0
        self.on_new = None                # callback(order) -> tray notification
        self.on_priority = None           # callback() -> drain eligible P2P orders first (v1.5)
        self.agent = None                 # set by run_webview_gui: Agent.print_p2p(oid)
        self.keep_files = lambda: False   # "Keep files 1 hour" rule of the website
        self.log = lambda m: None
        self._load()

    # ---- persistence (orders survive a restart; the files already live on disk)
    def _index(self): return os.path.join(P2P_DIR, "index.json")

    def _load(self):
        try:
            with open(self._index(), encoding="utf-8") as f: d = json.load(f)
            for oid, o in d.items():
                if P2P_ID_RX.match(oid) and isinstance(o, dict):
                    if o.get("status") == "printing": o["status"] = "error"; o["note"] = "The Agent was closed while printing - press Retry"
                    self.orders[oid] = o
        except Exception:
            pass

    def _save(self):
        try:
            os.makedirs(P2P_DIR, exist_ok=True)
            tmp = self._index() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f: json.dump(self.orders, f)
            os.replace(tmp, self._index())
        except Exception:
            pass

    def _dir(self, oid): return os.path.join(P2P_DIR, oid)

    # ---- receiver status (posted by the hidden receiver page every few seconds)
    def set_status(self, state):
        if state in ("online", "connecting", "reconnecting", "offline", "busy", "agent", "standby", "outdated"):
            self.status = {"state": state}; self.status_ts = time.time()

    def status_state(self):
        if not self.enabled: return "off"
        if self.status.get("state") == "outdated": return "outdated"
        if not self.status_ts: return "connecting"
        return "offline" if time.time() - self.status_ts > 25 else self.status.get("state", "connecting")

    # ---- files
    def put_file(self, oid, idx, name, data):
        import io as _io
        return self.put_file_stream(oid, idx, name, _io.BytesIO(data or b""), len(data or b""))

    def put_file_stream(self, oid, idx, name, stream, length):
        """Streams one received file to disk (a 200 MB P2P file is never held whole in RAM)."""
        if not P2P_ID_RX.match(oid or ""): raise ValueError("bad order id")
        if not (0 <= idx < P2P_MAX_FILES): raise ValueError("bad file index")
        if not length or length > P2P_MAX_FILE: raise ValueError("bad file size")
        d = self._dir(oid); os.makedirs(d, exist_ok=True)
        existing = 0
        for fn in os.listdir(d):
            if not fn.startswith(f"{idx}_") and not fn.endswith(".part"):
                try: existing += os.path.getsize(os.path.join(d, fn))
                except OSError: pass
        if existing + length > P2P_MAX_ORDER: raise ValueError("order is larger than 200 MB (P2P limit)")
        fn = f"{idx}_{safe_fname(name, 'file')}"
        tmp = os.path.join(d, fn + ".part")
        got = 0
        with open(tmp, "wb") as f:
            while got < length:
                chunk = stream.read(min(1024 * 1024, length - got))
                if not chunk: break
                f.write(chunk); got += len(chunk)
        if got != length:
            try: os.remove(tmp)
            except OSError: pass
            raise ValueError("file arrived incomplete")
        for old in os.listdir(d):                                    # a re-sent file replaces the old one
            if old.startswith(f"{idx}_") and not old.endswith(".part"):
                try: os.remove(os.path.join(d, old))
                except OSError: pass
        os.replace(tmp, os.path.join(d, fn))
        return fn

    def path_of(self, oid, idx):
        d = self._dir(oid)
        try:
            for fn in sorted(os.listdir(d)):
                if fn.startswith(f"{idx}_") and not fn.endswith(".part"): return os.path.join(d, fn)
        except OSError:
            pass
        return None

    def paths(self, oid):
        with self.lock:
            o = self.orders.get(oid)
            return [self.path_of(oid, i) for i in range(len((o or {}).get("files") or []))]

    def file_by_id(self, file_id):
        m = re.fullmatch(r"(P2P-[A-Z0-9]{4,12})-(\d{1,2})", str(file_id or ""))
        if not m: return None
        with self.lock:
            o = self.orders.get(m.group(1))
            if not o or int(m.group(2)) >= len(o.get("files") or []): return None
            p = self.path_of(m.group(1), int(m.group(2)))
            return (p, o["files"][int(m.group(2))]["name"]) if p else None

    # ---- orders
    def add_order(self, d):
        oid = str((d or {}).get("id") or "")
        if not P2P_ID_RX.match(oid): raise ValueError("bad order id")
        with self.lock:
            if oid in self.orders:
                # Same order sent again = a payment/status update from the receiver page (e.g. customer just paid online).
                cur = self.orders[oid]
                if cur.get("status") not in ("printing", "printed"):
                    if d.get("pay_status") == "paid":
                        cur["pay_status"] = "paid"; cur["pay_method"] = "pay_now"
                        cur["paid_at"] = int(d.get("paid_at") or 0) or cur.get("paid_at") or 0
                        if cur.get("status") == "cash_wait": cur["status"] = "pending"
                    if d.get("note"): cur["note"] = str(d["note"])[:240]
                    self._save(); self.log(f"P2P order {oid} updated (payment/status) from the customer page")
                    if p2p_eligible(cur) and self.on_priority:
                        threading.Thread(target=self.on_priority, daemon=True).start()
                return False
            files = []
            for i, f in enumerate((d.get("files") or [])[:P2P_MAX_FILES]):
                p = self.path_of(oid, i)
                if not p: raise ValueError(f"file {i} was not received")
                files.append({"id": f"{oid}-{i}", "name": safe_fname(f.get("name"), "file"), "pages": max(1, min(int(f.get("pages") or 1), 2000)), "size": os.path.getsize(p)})
            if not files: raise ValueError("no files")
            if sum(f["size"] for f in files) > P2P_MAX_ORDER: raise ValueError("order is larger than 200 MB (P2P limit)")
            paid = d.get("pay_status") == "paid"
            paper = d.get("paper") if d.get("paper") in ("A4", "A3", "4x6") else "A4"
            try: opts = json.loads(d.get("opts") or "{}"); opts = opts if isinstance(opts, dict) else {}
            except Exception: opts = {}
            kind = {"passport": "passport", "id": "id", "card": "id", "idcard": "id", "pvc": "id", "photo": "photo"}.get(str(opts.get("kind") or "").lower(), "doc")
            o = {"id": oid, "token": "", "name": str(d.get("name") or "")[:60], "phone": re.sub(r"[^\d+]", "", str(d.get("phone") or ""))[:15],
                 "color": 1 if (d.get("color") or paper == "4x6" or kind in ("passport", "id", "photo")) else 0, "copies": max(1, min(int(d.get("copies") or 1), 20 if kind == "passport" else 100)),
                 "amount": max(0.0, min(float(d.get("amount") or 0), 100000.0)), "status": "pending" if paid else "cash_wait",
                 "pay_status": "paid" if paid else "", "pay_method": "pay_now" if paid else "pay_at_counter", "pay_ref": re.sub(r"[^A-Za-z0-9]", "", str(d.get("pay_ref") or ""))[:24] if paid else "",
                 "paid_at": int(d.get("paid_at") or 0) if paid else 0, "created_at": int(time.time() * 1000), "paper": paper,
                 "opts": json.dumps({"kind": kind, "orient": [x if x in ("landscape", "portrait") else "portrait" for x in (opts.get("orient") or [])][:P2P_MAX_FILES], "info": str(opts.get("info") or "")[:160],
                                     "duplex": bool(opts.get("duplex") or d.get("duplex") or opts.get("sides") == "duplex" or d.get("sides") == "duplex"),
                                     "sides": "duplex" if (opts.get("duplex") or d.get("duplex") or opts.get("sides") == "duplex" or d.get("sides") == "duplex") else "single",
                                     "size": str(opts.get("size") or d.get("size") or "")[:12]}),
                 "source": "web", "p2p": True, "note": str(d.get("note") or "")[:240], "wa_number": "", "files": files}
            self.orders[oid] = o; self._save()
        self.log(f"⚡ P2P order {oid}: {len(files)} file(s) received directly from the customer (no server involved)")
        if p2p_eligible(o) and self.on_priority:
            threading.Thread(target=self.on_priority, daemon=True).start()
        if self.on_new:
            try: self.on_new(self.public(o))
            except Exception: pass
        return True

    @staticmethod
    def public(o): return {k: v for k, v in o.items() if not k.startswith("_")}

    def get(self, oid):
        with self.lock:
            o = self.orders.get(oid); return dict(o) if o else None

    def list_public(self):
        self.sweep()
        with self.lock: return [self.public(o) for o in self.orders.values()]

    def set_order(self, oid, **kw):
        with self.lock:
            o = self.orders.get(oid)
            if o: o.update(kw); self._save()

    def _wipe_files(self, oid):
        shutil.rmtree(self._dir(oid), ignore_errors=True)
        o = self.orders.get(oid)
        if o: o["files"] = []; o["_wipe_at"] = 0

    def remove(self, oid):
        with self.lock:
            self.orders.pop(oid, None); shutil.rmtree(self._dir(oid), ignore_errors=True); self._save()

    def clear(self):
        with self.lock:
            for oid in list(self.orders): shutil.rmtree(self._dir(oid), ignore_errors=True)
            self.orders.clear(); self._save()

    def sweep(self):
        now = time.time()
        with self.lock:
            changed = False
            for oid, o in list(self.orders.items()):
                if o.get("status") == "printing":
                    continue
                if now - (o.get("created_at") or 0) / 1000 > P2P_KEEP_S:
                    self.orders.pop(oid, None); shutil.rmtree(self._dir(oid), ignore_errors=True); changed = True
                elif o.get("_wipe_at") and now >= o["_wipe_at"]:
                    self._wipe_files(oid); changed = True
            if changed: self._save()
            try:                                                      # folders nobody owns any more (half-received orders)
                for fn in os.listdir(P2P_DIR):
                    p = os.path.join(P2P_DIR, fn)
                    if os.path.isdir(p) and fn not in self.orders and now - os.path.getmtime(p) > 3600: shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass

    def finish(self, oid, ok, note=""):
        """Called after a print attempt."""
        with self.lock:
            o = self.orders.get(oid)
            if not o: return
            if ok:
                o["status"] = "printed"; o["note"] = o.get("note") if o.get("pay_status") == "paid" else ""
                if self.keep_files(): o["_wipe_at"] = time.time() + P2P_REPRINT_S
                else: self._wipe_files(oid)
            else:
                o["status"] = "error"; o["note"] = note[:150]
            self._save()

    # ---- the buttons (Live Queue + Counter tab): approve / cash-approve / start / done / reject / reprint
    def action(self, a, oid):
        """-> (ok, message)"""
        with self.lock:
            o = self.orders.get(oid)
            if not o: return False, "Order not found (already deleted?)"
            st = o.get("status")
            if a in ("reject", "done") and st == "printing":
                return False, "This order is printing right now - wait for it to finish."
            if a == "reject":
                self.orders.pop(oid, None); shutil.rmtree(self._dir(oid), ignore_errors=True); self._save(); return True, "removed"
            if a == "done":
                self.finish(oid, True); return True, "ok"
            if a in ("approve", "start", "cash-approve", "reprint"):
                if a == "cash-approve" and st in ("cash_wait", "pending"): o["pay_status"] = "cash_received"
                if st == "printing": return True, "already printing"
                if a != "reprint" and st == "printed": return True, "already printed"
                if a in ("approve", "start") and st == "cash_wait": return False, "Collect the cash first, then press “Cash Received”."
                if a == "reprint" and st != "printed" and st != "error": return False, "Nothing to reprint yet."
                if not o.get("files"): return False, "The file is already deleted (privacy) – ask the customer to send it again."
                o["status"] = "printing"; o["note"] = ""; o["_wipe_at"] = 0; self._save()
        if self.agent is None: self.finish(oid, False, "Printing is not ready"); return False, "Printing is not ready"
        threading.Thread(target=self.agent.print_p2p, args=(oid,), daemon=True).start()
        return True, "printing"


P2P = P2PInbox()

RECEIVER_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>P2P receiver</title></head><body>
<script>
/* hidden P2P receiver page of the Windows Agent. It never polls the website: PeerJS signalling + WebRTC + localhost only. */
window.__AGENT_P2P__ = 'receiver';
(function () {
  function st(s) { try { fetch('/__agent/p2p/status', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ state: s }) }).catch(function () {}); } catch (e) {} }
  /* keeps this page 'busy' with a local WebRTC loopback so Chromium never freezes its timers while the Agent window is hidden in the tray */
  try {
    var a = new RTCPeerConnection(), b = new RTCPeerConnection(), dc = a.createDataChannel('ka');
    a.onicecandidate = function (e) { e.candidate && b.addIceCandidate(e.candidate); }; b.onicecandidate = function (e) { e.candidate && a.addIceCandidate(e.candidate); };
    b.ondatachannel = function (e) { e.channel.onmessage = function () {}; };
    a.createOffer().then(function (o) { return a.setLocalDescription(o).then(function () { return b.setRemoteDescription(o); }); })
      .then(function () { return b.createAnswer(); }).then(function (n) { return b.setLocalDescription(n).then(function () { return a.setRemoteDescription(n); }); }).catch(function () {});
    setInterval(function () { try { if (dc.readyState === 'open') dc.send('.'); } catch (e) {} }, 20000);
  } catch (e) {}
  fetch('/p2p-counter.js?v=139agent', { cache: 'no-store' }).then(function (r) { return r.ok ? r.text() : Promise.reject(); }).then(function (t) {
    if (t.indexOf('__AGENT_P2P__') < 0) { st('outdated'); return; }           /* the website still has the old p2p-counter.js */
    var s = document.createElement('script'); s.src = '/p2p.js?v=139agent';
    s.onload = function () { var c = document.createElement('script'); c.textContent = t; document.head.appendChild(c); };
    s.onerror = function () { st('offline'); }; document.head.appendChild(s);
  }).catch(function () { st('offline'); });
})();
</script></body></html>"""


# ------------------------------------------------------------------ counter bridge
SHIM = ("<script>(function(){try{sessionStorage.setItem('__t','1');sessionStorage.removeItem('__t')}catch(e){"
        "var m={};try{Object.defineProperty(window,'sessionStorage',{configurable:true,value:{getItem:function(k){return k in m?m[k]:null},"
        "setItem:function(k,v){m[k]=String(v)},removeItem:function(k){delete m[k]},clear:function(){m={}}}})}catch(e2){}}"
        "%s})();</script>")
STATIC_RX = re.compile(r"^/[A-Za-z0-9_\-./]+\.(?:css|js|png|ico|svg|webp|jpg|jpeg|mp3|webmanifest)$")
STATIC_TTL = 600                      # seconds the bridge reuses a static file (css / js / icons / sounds) before asking the website again
_STATIC = {}


def static_ok(base):
    """Static website files the counter page needs (counter.css, counter.js, p2p.js, p2p-counter.js, voice-alerts.js, site-ui.js, icons, sounds ...).
    The service worker is NOT served: the embedded counter must never register one."""
    return bool(STATIC_RX.match(base)) and ".." not in base and base != "/sw.js" and not base.startswith("/api/")


def start_counter_proxy(cfg, log=None):
    """Tiny local web server (127.0.0.1 only). The counter page + its /api calls go through it, so the page is
    same-origin inside the agent window and the saved AGENT KEY is added here - no Google login or browser storage needed.
    It also serves the P2P bridge (/__agent/p2p/...): files that customers send over WebRTC are handed to this PC through it."""
    holder = {}

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        def log_message(self, *a): pass

        def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
            self.send_response(code); self.send_header("content-type", ctype); self.send_header("cache-control", "no-store")
            self.send_header("content-length", str(len(body)))
            for k, v in (extra or {}).items(): self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD": self.wfile.write(body)

        def _json(self, code, obj): self._send(code, json.dumps(obj).encode(), "application/json")

        def _agent(self, base, path):
            """/__agent/...  (loopback only, same-origin subresource requests only)"""
            if base == "/__agent/p2p-receiver.html":                                   # page navigation from the Agent window: nothing secret in it
                if not P2P.enabled: return self._send(404, b"disabled")
                return self._send(200, RECEIVER_HTML.encode("utf-8"), "text/html; charset=utf-8")
            site = self.headers.get("sec-fetch-site")
            if site and site != "same-origin": return self._send(403, b"forbidden")    # other websites / tabs cannot read or feed the inbox
            n = int(self.headers.get("content-length") or 0)
            if n > P2P_MAX_FILE + 4096: return self._send(413, b"too large")
            if base == "/__agent/p2p/file" and self.command == "POST":
                if not P2P.enabled: return self._json(403, {"error": "P2P receiver is off"})
                q0 = {k: v[0] for k, v in parse_qs(urlparse(path).query).items()}
                try:
                    fn = P2P.put_file_stream(q0.get("oid", ""), int(q0.get("idx", "-1")), q0.get("name", ""), self.rfile, n)
                    return self._json(200, {"ok": True, "file": fn})
                except (ValueError, KeyError) as e:
                    return self._json(400, {"error": str(e)[:120]})
                except OSError as e:
                    return self._json(507, {"error": "Could not save the file on this PC: " + str(e)[:100]})
            if n > 1024 * 1024: return self._send(413, b"too large")
            data = self.rfile.read(n) if n else b""
            q = {k: v[0] for k, v in parse_qs(urlparse(path).query).items()}
            if not P2P.enabled: return self._json(200, {"enabled": False, "orders": [], "status": {"state": "off"}})
            try:
                if base == "/__agent/p2p/orders" and self.command == "GET":
                    return self._json(200, {"enabled": True, "orders": P2P.list_public(), "status": {"state": P2P.status_state()}})
                if base == "/__agent/p2p/status" and self.command == "POST":
                    P2P.set_status(str((json.loads(data or b"{}") or {}).get("state") or "")); return self._json(200, {"ok": True})
                if base == "/__agent/p2p/file" and self.command == "POST":
                    fn = P2P.put_file(q.get("oid", ""), int(q.get("idx", "-1")), q.get("name", ""), data); return self._json(200, {"ok": True, "file": fn})
                if base == "/__agent/p2p/order" and self.command == "POST":
                    new = P2P.add_order(json.loads(data or b"{}")); return self._json(200, {"ok": True, "new": new})
                if base.startswith("/__agent/p2p/file/") and self.command == "GET":
                    hit = P2P.file_by_id(base.rsplit("/", 1)[1])
                    if not hit: return self._json(404, {"error": "File unavailable"})
                    size = os.path.getsize(hit[0])
                    self.send_response(200); self.send_header("content-type", P2P_TYPES.get(ext(hit[1]), "application/octet-stream"))
                    self.send_header("cache-control", "no-store"); self.send_header("content-length", str(size))
                    self.send_header("content-disposition", 'inline; filename="%s"' % safe_fname(hit[1])); self.end_headers()
                    with open(hit[0], "rb") as f: shutil.copyfileobj(f, self.wfile, 1024 * 1024)   # stream, never whole file in RAM
                    return
                if base == "/__agent/p2p/action" and self.command == "POST":
                    ok, msg = P2P.action(q.get("a", ""), q.get("id", ""))
                    return self._json(200 if ok else 409, {"ok": True, "msg": msg} if ok else {"error": msg})
                if base == "/__agent/p2p/clear" and self.command == "POST":
                    P2P.clear(); return self._json(200, {"ok": True})
            except (ValueError, KeyError) as e:
                return self._json(400, {"error": str(e)[:120]})
            except Exception as e:
                return self._json(500, {"error": str(e)[:120]})
            return self._send(404, b"not found")

        def _go(self):
            me = f"127.0.0.1:{holder['port']}"
            org = self.headers.get("origin")
            if self.headers.get("host") != me or (org and org not in (f"http://{me}", "null")):
                return self._send(403, b"forbidden")                       # other websites can't drive the admin session
            path = self.path
            base = path.split("?")[0]
            if base in ("/", "/counter", "/index.html"):
                return self._send(302, b"", extra={"location": "/counter.html"})
            if base.startswith("/__agent/"):
                return self._agent(base, path)
            if base != "/counter.html" and not static_ok(base) and not base.startswith("/api/"):
                return self._send(404, b"not found")
            n = int(self.headers.get("content-length") or 0)
            data = self.rfile.read(n) if n else None
            if base != "/counter.html" and self.command == "GET" and static_ok(base):        # static files: reuse for a few minutes (saves requests + makes the counter open instantly)
                hit = _STATIC.get(path)
                if hit and time.time() - hit[0] < STATIC_TTL: return self._send(hit[1], hit[2], hit[3])
            hd = {"user-agent": "WindowsAgent/" + APP_VERSION, "accept": self.headers.get("accept", "*/*")}
            if self.headers.get("content-type"): hd["content-type"] = self.headers["content-type"]
            if base.startswith("/api/admin/"):
                if cfg.get("key"): hd["x-agent-key"] = cfg["key"]          # always the real key; whatever the page sent is ignored
            up = "/counter" + path[len("/counter.html"):] if base == "/counter.html" else path   # clean URL: /counter.html 308-redirects, avoid the hop
            req = urllib.request.Request(cfg["site"].rstrip("/") + up, data=data, method=self.command, headers=hd)
            try:
                r = urllib.request.urlopen(req, timeout=120); code = r.status
            except urllib.error.HTTPError as e:
                r = e; code = e.code
            except Exception as e:
                if log: log(f"Counter page could not load ({e}) - check internet, then Reload.")
                if base == "/counter.html":
                    err = ("<!doctype html><meta charset=utf-8><body style='font-family:sans-serif;background:#FAFAF8;color:#111110;padding:48px'>"
                           "<h2>Counter could not load</h2><p>Cannot reach " + cfg["site"] + " (" + str(e)[:120] + ").</p>"
                           "<p>Check the internet connection, then press <b>Reload</b> above - or <b>Open in browser</b>.</p>"
                           "<script>try{parent.postMessage({type:'agent-counter-error',msg:'Cannot reach " + cfg["site"] + ". Check the internet connection, then Retry.'},'*')}catch(e){}</script></body>")
                    return self._send(502, err.encode(), "text/html; charset=utf-8")
                return self._send(502, ("Cannot reach " + cfg["site"] + ": " + str(e)).encode())
            body = r.read(); ct = r.headers.get("content-type") or "application/octet-stream"
            extra = {"content-disposition": r.headers["content-disposition"]} if r.headers.get("content-disposition") else None
            if base == "/counter.html" and code == 200:
                # handshake: the Agent window is an opaque-origin (NavigateToString) page, so it can NEVER read this
                # iframe's document (contentDocument is null cross-origin) - v1.7 mistook that for a blank page and
                # covered a working counter. The page itself now tells the Agent "I loaded" via postMessage.
                hs = ("(function(){function r(){try{parent.postMessage({type:'agent-counter-ready'},'*')}catch(e){}}"
                      "addEventListener('DOMContentLoaded',r);addEventListener('load',r);r();"
                      "addEventListener('message',function(e){if(e.data&&e.data.type==='agent-counter-ping')r()})})();")
                pre = hs + ("window.__AGENT_P2P__='view';" if P2P.enabled else "") + ("try{sessionStorage.setItem('agentkey','%s')}catch(e){}" % KEY_PLACEHOLDER if cfg.get("key") else "")
                html = body.decode("utf-8", "replace")
                html = html.replace("<head>", "<head>" + SHIM % pre, 1) if "<head>" in html else SHIM % pre + html
                body = html.encode("utf-8")
            elif code == 200 and static_ok(base) and self.command == "GET" and len(body) < 4 * 1024 * 1024:
                if len(_STATIC) > 80: _STATIC.clear()
                _STATIC[path] = (time.time(), code, body, ct)
            self._send(code, body, ct, extra)

        do_GET = do_POST = do_HEAD = _go

    class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True

    srv = Srv(("127.0.0.1", 0), H)
    holder["port"] = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, holder["port"]


def find_edge():
    for p in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
        if p and os.path.exists(p):
            return p
    return None


def run_counter():
    """Runs in its own process (python printer_agent_gui.py --counter): the admin page in a plain app window."""
    cfg = load_cfg(); url = counter_url(cfg)
    try:
        import webview                                   # pip install pywebview  (uses Edge WebView2 on Windows)
        webview.create_window("Windows Agent  ·  Counter", url, width=1320, height=860, min_size=(900, 600))
        webview.start(private_mode=False, storage_path=os.path.join(CONFIG_DIR, "webview"))
        return
    except ImportError:
        pass
    edge = find_edge()
    if edge:                                              # Edge/Chrome "app mode" = a window with no tabs or address bar
        prof = os.path.join(CONFIG_DIR, "counter_profile"); os.makedirs(prof, exist_ok=True)
        subprocess.call([edge, f"--app={url}", f"--user-data-dir={prof}", "--window-size=1320,860"])
    else:
        import webbrowser; webbrowser.open(url)


# ------------------------------------------------------------------ GUI
BG, CARD, BORDER = "#FAFAF8", "#ffffff", "#E7E2DA"
NAVY, INK, MUTE = "#111110", "#111110", "#5F5B54"
GREEN, GREEN_BG, RED, RED_BG = "#16a34a", "#ecfdf3", "#dc2626", "#fef2f2"
BLUE, BLUE_BG, AMBER, AMBER_BG, GREY_BG = "#EA580C", "#FFF1E7", "#B45309", "#FFFBEB", "#F3EFE8"
FONT = "Figtree"   # website font; Windows falls back cleanly when it is not installed
CARDS = [  # role, number, icon, title, subtitle — one profile per job type
    ("bw", "1", "🖨", "Document B&W", "A4 black & white"),
    ("color", "2", "🎨", "Document Colour", "A4 colour prints"),
    ("photo", "3", "🖼", "Photo 4×6", "Photo prints, high quality"),
    ("passport", "4", "🪪", "Passport", "Passport photo sheets"),
    ("id", "5", "💳", "ID Card", "ID / PVC card sheets"),
    ("a3", "6", "📄", "A3", "Large A3 prints"),
]


def ago(ts):
    if not ts:
        return "—"
    d = int(time.time() - ts)
    return "Now" if d < 6 else f"{d}s ago" if d < 90 else f"{d // 60} min ago" if d < 7200 else f"{d // 3600} h ago"


def run_gui():
    global PHOTO_FIT
    counter_proc = [None]
    import tkinter as tk
    import webbrowser
    from tkinter import ttk, messagebox, scrolledtext

    class UI:  # thread-safe bridge: worker threads -> main thread
        def __init__(self): self.q = queue.Queue()
        def log(self, m): self.q.put(("log", m))
        def job(self, oid, summ, status): self.q.put(("job", oid, summ, status))
        def job_remove(self, oid): self.q.put(("jobdel", oid))
        def event(self, name, arg=None): self.q.put((name, arg))

    cfg = load_cfg()
    PHOTO_FIT = cfg.get("photo_fit") or PHOTO_FIT
    ui = UI()
    agent = Agent(cfg, ui)
    root = tk.Tk()
    root.title(APP_NAME + "  ·  rajeshshop.in")
    try:
        if icon_path(): root.iconbitmap(icon_path())
    except Exception:
        pass
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{min(1200, sw - 40)}x{min(880, sh - 80)}+{max(0, (sw - 1200) // 2)}+10")
    root.minsize(980, 640); root.configure(bg=BG)

    style = ttk.Style()
    try: style.theme_use("clam")
    except Exception: pass
    style.configure("TCombobox", fieldbackground="#ffffff", background="#ffffff", foreground=INK, padding=8, arrowsize=16)
    style.configure("Treeview", font=(FONT, 10), rowheight=26, background="#ffffff", fieldbackground="#ffffff")
    style.configure("Treeview.Heading", font=(FONT, 10, "bold"), background="#F3EFE8")
    style.configure("TNotebook", background=BG)
    style.configure("TNotebook.Tab", font=(FONT, 10, "bold"), padding=(14, 6))
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))

    # ---------- small widget helpers
    def card(parent, **kw):
        return tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1, **kw)

    def lab(parent, text, size=10, bold=False, fg=INK, bg=CARD, **kw):
        return tk.Label(parent, text=text, font=(FONT, size, "bold" if bold else "normal"), fg=fg, bg=bg, **kw)

    def clickable(frame, cmd, hover=None):
        base = frame.cget("bg")
        def paint_all(c):
            frame.configure(bg=c)
            for w in frame.winfo_children():
                try: w.configure(bg=c)
                except Exception: pass
        def inside(w):
            while w is not None:
                if w is frame: return True
                w = getattr(w, "master", None)
            return False
        def leave(_=None):
            def chk():
                try:
                    x, y = frame.winfo_pointerxy()
                    if not inside(frame.winfo_containing(x, y)): paint_all(base)
                except Exception: pass
            frame.after(15, chk)
        for w in [frame] + list(frame.winfo_children()):
            w.bind("<Button-1>", lambda e: cmd()); w.configure(cursor="hand2")
            if hover:
                w.bind("<Enter>", lambda e: paint_all(hover)); w.bind("<Leave>", leave)

    def big_button(parent, title, sub, cmd, bg, hover, fg="#ffffff", subfg=None):
        f = tk.Frame(parent, bg=bg, padx=18, pady=12)
        t = tk.Label(f, text=title, font=(FONT, 12, "bold"), fg=fg, bg=bg, anchor="w")
        t.pack(fill="x")
        s = tk.Label(f, text=sub, font=(FONT, 9), fg=subfg or fg, bg=bg, anchor="w") if sub else None
        if s: s.pack(fill="x")
        clickable(f, cmd, hover)
        f.title_label = t
        return f

    def pill(parent, text, fg, bg):
        return tk.Label(parent, text=text, font=(FONT, 9, "bold"), fg=fg, bg=bg, padx=10, pady=3)

    def toast(msg):
        ui.log(msg)

    # =====================================================  HEADER
    wrap = tk.Frame(root, bg=BG); wrap.pack(fill="both", expand=True, padx=14, pady=10)
    head = card(wrap); head.pack(fill="x")
    hl = tk.Frame(head, bg=CARD); hl.pack(side="left", padx=20, pady=14)
    logo = tk.Canvas(hl, width=62, height=62, bg=CARD, highlightthickness=0); logo.pack(side="left")
    logo.create_oval(2, 2, 60, 60, fill="#EA580C", outline="")
    logo.create_text(31, 31, text="🖨", font=(FONT, 24), fill="#ffffff")
    tt = tk.Frame(hl, bg=CARD); tt.pack(side="left", padx=14)
    lab(tt, "Windows Agent", 22, True, NAVY).pack(anchor="w")
    lab(tt, "rajeshshop.in  ·  Reliable  •  Secure  •  Instant", 9, False, MUTE).pack(anchor="w")

    hr = tk.Frame(head, bg=CARD); hr.pack(side="right", padx=18, pady=14)
    counter_b = tk.Button(hr, text="🖥  Open Counter", font=(FONT, 10, "bold"), bg=BLUE, fg="#ffffff", bd=0, padx=14, pady=8, cursor="hand2",
                          activebackground="#1d4ed8", activeforeground="#ffffff")
    counter_b.pack(side="right", padx=(14, 0))
    settings_b = tk.Button(hr, text="⚙  Settings", font=(FONT, 10, "bold"), bg="#e2e8f0", fg=INK, bd=0, padx=14, pady=8, cursor="hand2")
    settings_b.pack(side="right", padx=(14, 0))
    sync_box = tk.Frame(hr, bg=CARD); sync_box.pack(side="right", padx=14)
    lab(sync_box, "Last Sync", 9, False, MUTE).pack(anchor="w")
    sync_v = lab(sync_box, "—", 13, True, INK); sync_v.pack(anchor="w")
    status_box = tk.Frame(hr, bg=GREY_BG, padx=16, pady=8); status_box.pack(side="right", padx=10)
    status_t = tk.Label(status_box, text="●  Starting…", font=(FONT, 12, "bold"), fg=MUTE, bg=GREY_BG); status_t.pack(anchor="w")
    status_s = tk.Label(status_box, text="Please wait", font=(FONT, 9), fg=MUTE, bg=GREY_BG); status_s.pack(anchor="w")
    qr_box = tk.Frame(hr, bg=CARD); qr_box.pack(side="right", padx=16)
    lab(qr_box, "Your Shop QR Poster", 11, True, INK).pack(anchor="w")
    lab(qr_box, "Customers scan it to send files", 9, False, MUTE).pack(anchor="w")
    poster_b = tk.Button(qr_box, text="⬇  Open QR Poster", font=(FONT, 10, "bold"), bg="#e11d48", fg="#ffffff", bd=0, padx=14, pady=6, cursor="hand2",
                         activebackground="#be123c", activeforeground="#ffffff")
    poster_b.pack(anchor="w", pady=(4, 0))
    poster_b.config(command=lambda: webbrowser.open(cfg["site"].rstrip("/") + "/poster.html"))

    # =====================================================  INFO ROW
    info = card(wrap); info.pack(fill="x", pady=(10, 0))
    def info_cell(title):
        f = tk.Frame(info, bg=CARD); f.pack(side="left", padx=22, pady=10)
        lab(f, title, 9, False, MUTE).pack(anchor="w")
        return f
    c1 = info_cell("Shop"); shop_v = lab(c1, "—", 12, True); shop_v.pack(anchor="w")
    c2 = info_cell("Website"); site_v_l = lab(c2, cfg["site"].replace("https://", ""), 12, True); site_v_l.pack(anchor="w")
    c3 = info_cell("Connected to server"); conn_v = lab(c3, "● No", 12, True, RED); conn_v.pack(anchor="w")

    c4 = tk.Frame(info, bg=GREEN_BG, highlightbackground="#bbf7d0", highlightthickness=1, padx=14, pady=6); c4.pack(side="right", padx=14, pady=10)
    auto_txt = tk.Frame(c4, bg=GREEN_BG); auto_txt.pack(side="left", padx=(0, 12))
    lab(auto_txt, "Auto Print", 9, False, MUTE, GREEN_BG).pack(anchor="w")
    auto_state = lab(auto_txt, "ON", 12, True, GREEN, GREEN_BG); auto_state.pack(anchor="w")
    sw_cv = tk.Canvas(c4, width=56, height=28, bg=GREEN_BG, highlightthickness=0, cursor="hand2"); sw_cv.pack(side="left")
    def draw_switch():
        on = cfg["auto"]
        col = GREEN if on else "#94a3b8"
        c4.configure(bg=GREEN_BG if on else GREY_BG); auto_txt.configure(bg=GREEN_BG if on else GREY_BG)
        for w in auto_txt.winfo_children(): w.configure(bg=GREEN_BG if on else GREY_BG)
        sw_cv.configure(bg=GREEN_BG if on else GREY_BG); sw_cv.delete("all")
        sw_cv.create_oval(2, 2, 28, 26, fill=col, outline=col); sw_cv.create_oval(28, 2, 54, 26, fill=col, outline=col); sw_cv.create_rectangle(15, 2, 41, 26, fill=col, outline=col)
        x = 41 if on else 15
        sw_cv.create_oval(x - 11, 4, x + 11, 24, fill="#ffffff", outline="")
        auto_state.config(text="ON" if on else "OFF", fg=GREEN if on else MUTE)
    def toggle_auto(_=None):
        cfg["auto"] = not cfg["auto"]; save_cfg(cfg); draw_switch()
        toast("Auto Print ON – prints the moment an order is approved / paid." if cfg["auto"] else "Auto Print OFF – approved jobs wait; select them in Jobs and press Print.")
    sw_cv.bind("<Button-1>", toggle_auto)

    # =====================================================  PRINTER SETUP
    ps = card(wrap); ps.pack(fill="x", pady=(10, 0))
    ph_ = tk.Frame(ps, bg=CARD); ph_.pack(fill="x", padx=18, pady=(14, 6))
    lab(ph_, "🖨", 20).pack(side="left")
    pt_ = tk.Frame(ph_, bg=CARD); pt_.pack(side="left", padx=10)
    lab(pt_, "Printer Setup", 15, True, NAVY).pack(anchor="w")
    lab(pt_, "Choose which printer is used for each type of job", 9, False, MUTE).pack(anchor="w")

    grid = tk.Frame(ps, bg=CARD); grid.pack(fill="x", padx=12, pady=(4, 14))
    for i in range(3): grid.columnconfigure(i, weight=1, uniform="c")
    role_v, role_status, role_cb = {}, {}, {}
    fit_v = tk.StringVar(value=cfg.get("photo_fit") or PHOTO_FIT)

    def on_role(k):
        cfg["roles"][k] = role_v[k].get(); save_cfg(cfg); paint()

    def prefs(k):
        n = role_v[k].get()
        if not n: return messagebox.showinfo(APP_NAME, "Choose a printer first.")
        if IS_WIN: subprocess.Popen(["rundll32", "printui.dll,PrintUIEntry", "/e", "/n", n], creationflags=CNW)

    def make_queue():
        src = role_v["color"].get() or role_v["bw"].get()
        if not src or not IS_WIN: return messagebox.showinfo(APP_NAME, "Choose the A4 printer first (Windows only).")
        new = f"{src} (Photo 4x6)"
        script = ("$p=Get-Printer -Name '%s'; Add-Printer -Name '%s' -DriverName $p.DriverName -PortName $p.PortName" % (src.replace("'", "''"), new.replace("'", "''")))
        enc = base64.b64encode(script.encode("utf-16-le")).decode()
        subprocess.Popen(["powershell", "-NoProfile", "-Command",
                          f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-EncodedCommand','{enc}'"], creationflags=CNW)
        messagebox.showinfo(APP_NAME, f"Windows will ask for permission (Yes). It creates a second queue:\n{new}\n\n"
                                      "Then choose it for 4×6 Photos and click ‘Photo quality settings’.")

    def on_fit():
        global PHOTO_FIT
        PHOTO_FIT = fit_v.get(); cfg["photo_fit"] = PHOTO_FIT; save_cfg(cfg)

    for col, (k, num, icon, title, sub) in enumerate(CARDS):
        c = tk.Frame(grid, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        c.grid(row=col // 3, column=col % 3, sticky="nsew", padx=6, pady=4)
        top = tk.Frame(c, bg=CARD); top.pack(fill="x", padx=10, pady=(10, 0))
        badge = tk.Canvas(top, width=28, height=28, bg=CARD, highlightthickness=0); badge.pack(side="left")
        badge.create_oval(1, 1, 27, 27, fill=NAVY, outline=""); badge.create_text(14, 14, text=num, fill="#ffffff", font=(FONT, 10, "bold"))
        lab(c, icon, 26).pack(pady=(0, 2))
        lab(c, title, 13, True).pack()
        lab(c, sub, 9, False, MUTE).pack(pady=(0, 8))
        role_v[k] = tk.StringVar(value=cfg["roles"].get(k, ""))
        cb = ttk.Combobox(c, textvariable=role_v[k], state="readonly", font=(FONT, 10)); cb.pack(fill="x", padx=12, pady=(0, 8))
        cb.bind("<<ComboboxSelected>>", lambda e, k=k: on_role(k)); role_cb[k] = cb
        tk.Frame(c, bg=BORDER, height=1).pack(fill="x", padx=12, pady=4)
        body = tk.Frame(c, bg=CARD); body.pack(fill="both", expand=True, padx=12, pady=4)
        if k == "photo":
            lab(body, "Photo fit", 10, True).pack(anchor="w")
            for val, txt in (("contain", "Whole photo (no crop)"), ("cover", "Fill 4×6 (crop edges)")):
                tk.Radiobutton(body, text=txt, value=val, variable=fit_v, command=on_fit, font=(FONT, 10), bg=CARD, activebackground=CARD,
                               anchor="w", selectcolor="#ffffff").pack(fill="x")
            tk.Button(body, text="⚙  Photo quality settings…", font=(FONT, 9, "bold"), bg=GREY_BG, fg=INK, bd=0, pady=5, cursor="hand2",
                      command=lambda: prefs("photo")).pack(fill="x", pady=(6, 2))
            tk.Button(body, text="＋  Create photo queue (admin)", font=(FONT, 9, "bold"), bg=GREY_BG, fg=INK, bd=0, pady=5, cursor="hand2",
                      command=make_queue).pack(fill="x", pady=2)
        else:
            lab(body, "Paper & quality", 10, True).pack(anchor="w")
            lab(body, "Uses the settings saved in the Windows printer preferences.", 9, False, MUTE, wraplength=200, justify="left").pack(anchor="w", pady=(2, 6))
            tk.Button(body, text="⚙  Printer preferences…", font=(FONT, 9, "bold"), bg=GREY_BG, fg=INK, bd=0, pady=5, cursor="hand2",
                      command=lambda k=k: prefs(k)).pack(fill="x")
        role_status[k] = tk.Label(c, text="Select a printer", font=(FONT, 10, "bold"), fg=MUTE, bg=GREY_BG, pady=7)
        role_status[k].pack(fill="x", padx=12, pady=(6, 12))

    # =====================================================  ACTION BAR
    bar = tk.Frame(wrap, bg=BG); bar.pack(fill="x", pady=(10, 0))
    for i in range(3): bar.columnconfigure(i, weight=1, uniform="b")
    def save_all():
        save_cfg(cfg); toast("Settings saved.")
        save_btn.title_label.config(text="✔  Saved"); root.after(1500, lambda: save_btn.title_label.config(text="💾  Save Settings"))
    def sync_now():
        agent.wake.set(); toast("Checking for new print jobs…")
    def refresh_printers():
        threading.Thread(target=lambda: (setattr(agent, "printers", list_printers()), ui.event("printers")), daemon=True).start()
        toast("Printer list refreshed.")
    save_btn = big_button(bar, "💾  Save Settings", "Save all printer choices", save_all, NAVY, "#162c55")
    save_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
    sync_btn = big_button(bar, "🔄  Sync Now", "Check for new print jobs right now", sync_now, GREEN, "#15803d")
    sync_btn.grid(row=0, column=1, sticky="ew", padx=6)
    ref_btn = big_button(bar, "📋  Refresh Printer List", "Detect newly connected printers", refresh_printers, "#e2e8f0", "#cbd5e1", fg=INK, subfg=MUTE)
    ref_btn.grid(row=0, column=2, sticky="ew", padx=(6, 0))
    pause_btn = big_button(wrap, "⏸  Pause Printing", "", lambda: toggle_pause(), "#f59e0b", "#d97706")
    pause_btn.pack(fill="x", pady=(8, 0))
    def toggle_pause():
        agent.paused = not agent.paused
        pause_btn.title_label.config(text="▶  Resume Printing" if agent.paused else "⏸  Pause Printing")
        if not agent.paused: agent.wake.set()
        else: conn_event("paused")

    # =====================================================  JOBS + LOG
    nb = ttk.Notebook(wrap); nb.pack(fill="both", expand=True, pady=(10, 0))
    jf, lf = tk.Frame(nb, bg=CARD), tk.Frame(nb, bg=CARD); nb.add(jf, text="  Jobs  "); nb.add(lf, text="  Log  ")
    jtree = ttk.Treeview(jf, columns=("id", "what", "st"), show="headings", height=4)
    for cname, t, w in (("id", "Order", 90), ("what", "Details", 420), ("st", "Status", 300)):
        jtree.heading(cname, text=t); jtree.column(cname, width=w)
    jtree.pack(fill="both", expand=True, padx=6, pady=(6, 2))
    def print_sel():
        for it in jtree.selection():
            agent.force.put(str(it)); agent.wake.set()   # row id == order id
    tk.Button(jf, text="🖨  Print selected (when Auto Print is OFF)", font=(FONT, 10, "bold"), bg=BLUE, fg="#ffffff", bd=0, padx=14, pady=6,
              cursor="hand2", command=print_sel).pack(anchor="e", padx=6, pady=4)
    logbox = scrolledtext.ScrolledText(lf, height=4, state="disabled", font=("Consolas", 9)); logbox.pack(fill="both", expand=True, padx=6, pady=6)

    foot = tk.Frame(root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
    wrap.pack_forget(); foot.pack(fill="x", side="bottom"); wrap.pack(fill="both", expand=True, padx=14, pady=10)   # footer always visible
    lab(foot, "🔒  PRIVACY BY DESIGN", 9, True, GREEN).pack(side="left", padx=(16, 8), pady=6)
    lab(foot, "Files are deleted automatically right after printing", 9, False, MUTE).pack(side="left")
    lab(foot, "🌐  rajeshshop.in   ·   Made with ❤ by Rajesh Das", 9, True, NAVY).pack(side="right", padx=16)

    # =====================================================  SETTINGS DIALOG
    def open_settings(first=False):
        d = tk.Toplevel(root); d.title("Connection settings"); d.configure(bg=CARD); d.resizable(False, False)
        d.transient(root); d.geometry(f"520x360+{root.winfo_x() + 200}+{root.winfo_y() + 120}")
        lab(d, "Connection settings", 15, True, NAVY).pack(anchor="w", padx=22, pady=(18, 4))
        lab(d, "The agent key must match AGENT_KEY in Cloudflare.", 9, False, MUTE).pack(anchor="w", padx=22)
        sv, kv, stv = tk.StringVar(value=cfg["site"]), tk.StringVar(value=cfg["key"]), tk.BooleanVar(value=cfg["startup"])
        lab(d, "Website", 10, True).pack(anchor="w", padx=22, pady=(12, 2))
        tk.Entry(d, textvariable=sv, font=(FONT, 11), relief="solid", bd=1).pack(fill="x", padx=22, ipady=5)
        lab(d, "Agent key", 10, True).pack(anchor="w", padx=22, pady=(10, 2))
        ke = tk.Entry(d, textvariable=kv, font=(FONT, 11), show="•", relief="solid", bd=1); ke.pack(fill="x", padx=22, ipady=5)
        ocv = tk.BooleanVar(value=cfg.get("open_counter", False))
        tk.Checkbutton(d, text="Open the counter window when this agent starts", variable=ocv, font=(FONT, 10), bg=CARD, activebackground=CARD).pack(anchor="w", padx=20, pady=(8, 0))
        tk.Checkbutton(d, text="Start automatically with Windows", variable=stv, font=(FONT, 10), bg=CARD, activebackground=CARD).pack(anchor="w", padx=20, pady=(10, 0))
        def save():
            cfg["site"], cfg["key"] = migrate_site(sv.get()), kv.get().strip()
            cfg["open_counter"] = bool(ocv.get())
            if stv.get() != cfg["startup"]: cfg["startup"] = stv.get(); apply_startup()
            save_cfg(cfg); site_v_l.config(text=cfg["site"].replace("https://", "")); agent.shop = ""; agent.wake.set()
            toast("Connection saved."); d.destroy()
        tk.Button(d, text="Save", font=(FONT, 11, "bold"), bg=NAVY, fg="#ffffff", bd=0, padx=26, pady=8, cursor="hand2", command=save).pack(anchor="e", padx=22, pady=14)
        ke.focus_set()
    settings_b.config(command=open_settings)

    def open_counter():
        if counter_proc[0] is not None and counter_proc[0].poll() is None:
            return messagebox.showinfo(APP_NAME, "The counter window is already open (check your taskbar).")
        cmd = ([sys.executable, "--counter"] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__), "--counter"])
        counter_proc[0] = subprocess.Popen(cmd)
        ui.log("Counter opened." + ("" if cfg.get("key") else "  (Save your Agent key in Settings so the counter can sign in.)"))
    counter_b.config(command=open_counter)

    def apply_startup():
        lnk = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "RajeshPrintAgent.lnk")
        if not IS_WIN: return
        if cfg["startup"] and getattr(sys, "frozen", False):
            ps_ = ("$s=(New-Object -COM WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.Save()" % (lnk, sys.executable, app_dir()))
            subprocess.run(["powershell", "-NoProfile", "-Command", ps_], creationflags=CNW)
            ui.log("Will start automatically with Windows.")
        elif cfg["startup"]:
            ui.log("Start-with-Windows works from the .exe version only (or put START_PRINT_AGENT.bat in the Startup folder).")
        elif os.path.exists(lnk):
            os.remove(lnk); ui.log("Will NOT start with Windows.")

    # =====================================================  LIVE UPDATES
    def add_log(m):
        logbox.config(state="normal"); logbox.insert("end", time.strftime("%H:%M:%S ") + m + "\n"); logbox.see("end"); logbox.config(state="disabled")

    STATE_UI = {"Online": ("●  Printer Ready", GREEN, GREEN_BG), "Printing": ("●  Printing…", BLUE, BLUE_BG),
                "Offline": ("●  Printer Offline", RED, RED_BG), "Error": ("●  Printer Error", AMBER, AMBER_BG)}
    def paint():
        by = {p["name"]: p["state"] for p in agent.printers}
        for k in role_status:
            name = role_v[k].get(); st = by.get(name)
            if not name: txt, fg, bg = "Select a printer", MUTE, GREY_BG
            elif st is None: txt, fg, bg = "●  Printer not found", RED, RED_BG
            else: txt, fg, bg = STATE_UI.get(st, ("●  " + st, MUTE, GREY_BG))
            role_status[k].config(text=txt, fg=fg, bg=bg)

    def printers_event():
        names = [p["name"] for p in agent.printers]
        sug = suggest_profiles(agent.printers) if names else {}
        for k, *_ in CARDS:
            role_cb[k]["values"] = [""] + names
            if not role_v[k].get() and sug.get(k):   # auto-detected from Windows capabilities
                role_v[k].set(sug[k]); cfg["roles"][k] = sug[k]
                cfg.setdefault("profiles_auto", {})[k] = True; save_cfg(cfg)
        paint()

    def conn_event(s):
        chip = {"ok": ("●  Agent Online", "Connected & Ready", GREEN, GREEN_BG),
                "badkey": ("●  Wrong Agent Key", "Open Settings and fix the key", RED, RED_BG),
                "offline": ("●  Offline", "No internet / website unreachable", RED, RED_BG),
                "paused": ("●  Paused", "Printing is on hold", AMBER, AMBER_BG)}.get(s, ("●  …", "", MUTE, GREY_BG))
        status_box.config(bg=chip[3]); status_t.config(text=chip[0], fg=chip[2], bg=chip[3]); status_s.config(text=chip[1], fg=chip[2], bg=chip[3])
        conn_v.config(text="● Yes" if s == "ok" else "● No", fg=GREEN if s == "ok" else RED)

    def job_event(oid, summ, st):
        if jtree.exists(oid):
            jtree.item(oid, values=(oid, summ, st)); return
        jtree.insert("", 0, iid=oid, values=(oid, summ, st))
        for it in jtree.get_children()[60:]: jtree.delete(it)

    def drain():
        try:
            while True:
                m = ui.q.get_nowait()
                if m[0] == "log": add_log(m[1])
                elif m[0] == "job": job_event(m[1], m[2], m[3])
                elif m[0] == "jobdel":
                    if jtree.exists(m[1]) and "Waiting" in str(jtree.item(m[1])["values"][2]): jtree.delete(m[1])
                elif m[0] == "printers": printers_event()
                elif m[0] == "conn": conn_event(m[1])
        except queue.Empty:
            pass
        root.after(250, drain)

    def tick():
        sync_v.config(text=ago(agent.last_ok))
        shop_v.config(text=agent.shop or "—")
        root.after(1000, tick)

    def on_close():
        if messagebox.askyesno(APP_NAME, "Close the agent?\nPrinting will STOP until you open it again."):
            agent.stop.set(); agent.wake.set(); root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)

    draw_switch()
    threading.Thread(target=agent.printers_loop, daemon=True).start()
    threading.Thread(target=agent.loop, daemon=True).start()
    threading.Thread(target=agent.watch_loop, daemon=True).start()
    drain(); tick()
    if cfg.get("open_counter") and cfg["key"]: root.after(1500, open_counter)
    if not cfg["key"]:
        add_log("Enter your Agent key (same as AGENT_KEY in Cloudflare) in Settings.")
        root.after(400, lambda: open_settings(True))
    root.mainloop()



# ------------------------------------------------------------------ built-in web window (Agent + Counter tabs in ONE window)
from collections import deque


def apply_startup(cfg, log):
    lnk = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "RajeshPrintAgent.lnk")
    if not IS_WIN:
        return
    if cfg["startup"]:
        if getattr(sys, "frozen", False):
            target, args = sys.executable, "--background"
        else:
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            target, args = (pyw if os.path.exists(pyw) else sys.executable), f'"{os.path.abspath(__file__)}" --background'
        ps_ = ("$s=(New-Object -COM WScript.Shell).CreateShortcut('%s');$s.TargetPath='%s';$s.Arguments='%s';$s.WorkingDirectory='%s';$s.Save()"
               % (lnk, target, args.replace("'", "''"), app_dir()))
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_], creationflags=CNW)
        log("Will start automatically with Windows.")
    elif os.path.exists(lnk):
        os.remove(lnk); log("Will NOT start with Windows.")


def open_printer_prefs(name):
    if IS_WIN and name:
        subprocess.Popen(["rundll32", "printui.dll,PrintUIEntry", "/e", "/n", name], creationflags=CNW)


def create_photo_queue(src):
    new = f"{src} (Photo 4x6)"
    script = ("$p=Get-Printer -Name '%s'; Add-Printer -Name '%s' -DriverName $p.DriverName -PortName $p.PortName" % (src.replace("'", "''"), new.replace("'", "''")))
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    subprocess.Popen(["powershell", "-NoProfile", "-Command",
                      f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-EncodedCommand','{enc}'"], creationflags=CNW)
    return new




# ------------------------------------------------------------------ shop switch + custom customer messages (sent to the Node bot as "cfg {json}")
def _money(n):
    try: n = round(float(n), 2)
    except Exception: return ""
    return "₹" + (str(int(n)) if n == int(n) else str(n))


def wa_payload(cfg, prices, shop):
    """Shop open/closed + the shop's own messages. {shop} {bw} {color} {passport} {photo} are filled here; {token} {amount} are filled by the bot."""
    P = prices or {}
    vals = {"shop": shop or "Digital Seva Kendra"}
    for k, key in (("bw", "bw"), ("color", "color"), ("passport", "passport4x6"), ("photo", "photo4x6")):
        if key in P and _money(P[key]): vals[k] = _money(P[key])

    def fill(t): return re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1), m.group(0)), str(t or ""))
    price = fill(cfg.get("wa_msg_price") or DEFAULT_PRICE_MSG)
    if re.search(r"\{(bw|color|passport|photo)\}", price): price = ""      # prices not loaded yet -> the website answers instead
    return {"preview_on": bool(cfg.get("preview_on")), "closed": bool(cfg.get("wa_closed")), "msgClosed": fill(cfg.get("wa_msg_closed") or DEFAULT_CLOSED_MSG),
            "welcome": fill(cfg.get("wa_msg_welcome")), "price": price, "ready": fill(cfg.get("wa_msg_ready"))}


# ------------------------------------------------------------------ WhatsApp bridge (local-print-server.js --wa-only) run as a child process
CHROME_LOCKS = ("SingletonLock", "SingletonSocket", "SingletonCookie")     # the ONLY files the bot's cleanup ever deletes - and only inside <app>\\.wa-session

# The installed Google Chrome / Edge (program files AND the user's own profile) must NEVER be touched by this program.
_PROTECTED = ("google\\chrome", "\\chrome\\user data", "microsoft\\edge", "\\edge\\user data", "/google-chrome", "/.config/google-chrome", "/.config/chromium")


def is_protected_path(p):
    q = os.path.normcase(os.path.abspath(str(p))).replace("/", "\\").lower()
    return any(x.replace("/", "\\") in q for x in _PROTECTED)


def inside(path, root):
    try:
        a, b = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(root))
        return a == b or a.startswith(b + os.sep)
    except Exception:
        return False


def safe_remove_lock(path, session_root):
    """Deletes ONE lock file - refuses anything that is not a Chromium lock inside our own .wa-session folder."""
    if os.path.basename(path) not in CHROME_LOCKS or not inside(path, session_root) or is_protected_path(path):
        return False
    if os.path.lexists(path):
        os.remove(path); return True
    return False


def read_config_env(key):
    """Value of KEY in config.env (same file local-print-server.js reads), or ''."""
    try:
        for line in open(os.path.join(app_dir(), "config.env"), encoding="utf-8", errors="replace"):
            m = re.match(r"\s*" + re.escape(key) + r"\s*=\s*(.*?)\s*$", line)
            if m and not line.strip().startswith("#"): return m.group(1).strip("\"'")
    except Exception:
        pass
    return ""


def find_browser():
    """chrome.exe / msedge.exe: CHROME_PATH (config.env or environment) first, then the usual install folders and the Windows registry."""
    la, pf, pf86 = os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    cands = [os.environ.get("CHROME_PATH", "").strip(), read_config_env("CHROME_PATH"),
             os.path.join(pf, r"Google\Chrome\Application\chrome.exe"), os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"), os.path.join(la, r"Google\Chrome\Application\chrome.exe"),
             os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"), os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"), os.path.join(la, r"Microsoft\Edge\Application\msedge.exe")]
    if IS_WIN:
        try:
            import winreg
            for exe in ("chrome.exe", "msedge.exe"):
                for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe) as k: cands.append(winreg.QueryValue(k, None))
                    except OSError:
                        pass
        except Exception:
            pass
    else:
        cands += [shutil.which(x) or "" for x in ("google-chrome", "chromium", "chromium-browser")]
    return next((c for c in cands if c and os.path.isfile(c)), "")


def write_config_env(key, value):
    """Sets KEY=value in config.env (replaces the line, or appends it; creates the file if missing). Keeps the file's own line endings."""
    f = os.path.join(app_dir(), "config.env")
    try: raw = open(f, encoding="utf-8", errors="replace", newline="").read()
    except OSError: raw = ""
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines, done = raw.split(nl) if raw else [], False
    for i, line in enumerate(lines):
        if re.match(r"\s*" + re.escape(key) + r"\s*=", line) and not line.lstrip().startswith("#"):
            lines[i] = f"{key}={value}"; done = True; break
    while lines and lines[-1] == "": lines.pop()
    if not done:
        lines.append(f"{key}={value}")
    open(f, "w", encoding="utf-8", newline="").write(nl.join(lines) + nl)


def ensure_chrome_path(log=print):
    """Before the bot starts: if CHROME_PATH in config.env is empty / points to a missing file, find Chrome or Edge and write the real path into config.env."""
    cur = read_config_env("CHROME_PATH")
    if cur and os.path.isfile(cur):
        return cur
    found = find_browser()                      # Chrome (Program Files, Program Files x86, LocalAppData) then Edge; a missing configured path is skipped
    if not found:
        log("No Chrome / Edge found - install Google Chrome or Microsoft Edge, then restart the bot.")
        return ""
    try:
        write_config_env("CHROME_PATH", found)
        log(("CHROME_PATH in config.env was %s - " % ("wrong (" + cur + ")" if cur else "empty")) + "set to " + found)
    except Exception as e:
        log(f"Found {found} but could not write config.env ({e}); using it for this run only.")
    return found


def node_exe():
    p = shutil.which("node")
    if p:
        return p
    for c in (r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe", os.path.expandvars(r"%LOCALAPPDATA%\Programs\nodejs\node.exe")):
        if os.path.exists(c):
            return c
    return None


def kill_tree(proc):
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=CNW, timeout=15)
        else:
            proc.kill()
    except Exception:
        pass


class WaBridge:
    """Starts / stops the Node WhatsApp bot and keeps its live status (QR code, connected number) for the window."""
    SCRIPT = "local-print-server.js"

    def __init__(self, cfg, st):
        self.cfg, self.st = cfg, st
        self.proc = None
        self.want = False
        self.state = "stopped"          # stopped starting qr authenticated ready disconnected error | missing problems: no_script no_node no_modules no_key
        self.qr = ""; self.qr_img = ""; self.number = ""
        self.lines = deque(maxlen=300)
        self.tg_fn = None; self.on_tgcmd = None; self.on_tgowner = None
        self.tg_state = "off"; self.tg_user = ""; self.tg_err = ""       # Telegram runs inside the same bot process
        self.payload_fn = None          # set by Api: returns the shop switch + custom messages for the bot
        self.lock = threading.Lock()
        self.installing = False
        self.quick_crashes = 0
        self._env_cache = (0.0, None)   # (time, problem) - node/modules checks are cached so the 1-second UI poll never touches the disk/PATH
        self._start_lock = threading.Lock()

    def session_dir(self):
        return os.path.join(app_dir(), ".wa-session")

    def pid_file(self):
        return os.path.join(app_dir(), ".wa-bot.pid")

    def script(self):
        return os.path.join(app_dir(), self.SCRIPT)

    def problem(self):
        t, v = self._env_cache
        if time.time() - t > 5:                                  # cached 5 s
            v = ("no_script" if not os.path.exists(self.script()) else "no_node" if not node_exe()
                 else "no_modules" if not os.path.isdir(os.path.join(app_dir(), "node_modules", "@whiskeysockets", "baileys")) else None)
            self._env_cache = (time.time(), v)
        if v: return v
        return None if self.cfg.get("key") else "no_key"

    # ---- leftovers of an earlier run: orphan bot / Chrome that still hold .wa-session, and Chromium lock files
    def kill_orphans(self):
        """Ends every process of an earlier run: the bot (node ... --wa-only) and any Chrome/Edge using our .wa-session profile. Whole trees (taskkill /F /T)."""
        pids = set()          # found ONLY by command line (our .wa-session folder / our bot script) - never by a stored PID, which Windows may have given to another program
        if is_protected_path(self.session_dir()):
            self.log("Refusing to clean up: the WhatsApp profile folder points into a Chrome/Edge folder."); return
        if IS_WIN:
            sd, sc = self.session_dir().replace("'", "''"), self.script().replace("'", "''")
            ps_ = ("$sd='%s';$sc='%s';Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.ProcessId -ne %d -and $_.ProcessId -ne $PID -and "
                   "( $_.CommandLine.IndexOf($sd,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or "
                   "($_.CommandLine.IndexOf($sc,[StringComparison]::OrdinalIgnoreCase) -ge 0 -and $_.CommandLine.Contains('--wa-only')) ) } | ForEach-Object { $_.ProcessId }") % (sd, sc, os.getpid())
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_], capture_output=True, text=True, creationflags=CNW, timeout=25)
                pids.update(int(x) for x in r.stdout.split() if x.strip().isdigit())
            except Exception as e:
                self.log(f"Could not scan for leftover processes: {e}")
            for pid in pids:
                try: subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=CNW, timeout=15)
                except Exception: pass
        else:
            try: subprocess.run(["pkill", "-f", self.session_dir()], capture_output=True, timeout=10)
            except Exception: pass
        if pids: self.log(f"Closed {len(pids)} leftover process(es) from an earlier run.")

    def clear_locks(self):
        """Deletes Chromium's stale SingletonLock / SingletonSocket / SingletonCookie in .wa-session (our own folder only) so the bot's browser can open its profile."""
        root, n = self.session_dir(), 0
        if is_protected_path(root): return 0
        try: dirs = [root] + [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]
        except OSError: return 0
        for d in dirs:
            for name in CHROME_LOCKS:
                f = os.path.join(d, name)
                for attempt in range(3):                       # Windows may release the handle a moment after the process died
                    try:
                        if safe_remove_lock(f, root): n += 1
                        break
                    except OSError:
                        time.sleep(0.4)
        if n: self.log(f"Removed {n} stale browser lock file(s).")
        return n

    def running(self):
        return bool(self.proc and self.proc.poll() is None)

    def log(self, m):
        with self.lock: self.lines.append(time.strftime("%H:%M:%S ") + str(m))

    def send_cmd(self, name, obj):
        """One command line to the bot (stdin):  cfg {json}  |  send {json}"""
        p = self.proc
        if not (p and p.poll() is None and p.stdin): return False
        try:
            p.stdin.write(name + " " + json.dumps(obj, ensure_ascii=True) + "\n"); p.stdin.flush(); return True
        except Exception:
            return False

    def push_cfg(self):
        ok = False
        try:
            if self.payload_fn: ok = self.send_cmd("cfg", self.payload_fn())
            if self.tg_fn: self.send_cmd("tgcfg", self.tg_fn())
        except Exception: pass
        return ok

    def start(self):
        """Blocking (cleanup + launch): ALWAYS call from a worker thread - see start_async()."""
        if self.running(): return True
        pr = self.problem()
        if pr:
            self.state = pr; return False
        if not self._start_lock.acquire(blocking=False): return True        # another thread is already starting it
        try:
            self.state = "starting"; self.want = True
            self.kill_orphans(); self.clear_locks()                         # leftovers of a crashed/previous run would lock .wa-session
            return self._launch()
        finally:
            self._start_lock.release()

    def start_async(self):
        threading.Thread(target=self.start, daemon=True).start()

    def _launch(self):
        env = dict(os.environ, SITE_URL=self.cfg["site"], AGENT_KEY=self.cfg["key"], WHATSAPP="on", DUPLEX_BW=self.cfg.get("duplex_bw", "single"), DUPLEX_COLOR=self.cfg.get("duplex_color", "single"), DUPLEX_A3=self.cfg.get("duplex_a3", "single"), PUPPETEER_SKIP_DOWNLOAD="true", PYTHONIOENCODING="utf-8", NODE_OPTIONS="--max-old-space-size=192", GEMINI_API_KEY=read_config_env("GEMINI_API_KEY"), OCR_MODE=(read_config_env("OCR_MODE") or "auto"))
        try:
            self.proc = subprocess.Popen([node_exe(), self.script(), "--wa-only"], cwd=app_dir(), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, creationflags=CNW, text=True, encoding="utf-8", errors="replace", bufsize=1)   # V2.61 normal priority: BELOW_NORMAL + minimized EcoQoS starved the heartbeat -> offline
        except Exception as e:
            self.state = "error"; self.log(f"Could not start WhatsApp bot: {e}"); return False
        self.want = True; self.state = "starting"; self.qr = self.qr_img = ""
        self.tg_state = "off"; self.tg_user = ""; self.tg_err = ""
        self.t0 = time.time()
        self.push_cfg()                                 # shop open/closed + messages are known to the bot from its first second
        self.log("WhatsApp bot starting…")
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        return True

    def _read(self, proc):
        try:
            for raw in proc.stdout:
                line = raw.rstrip()
                if line.startswith("@@WA "):
                    try: self._event(json.loads(line[5:]))
                    except Exception: pass
                elif line.strip():
                    self.log(re.sub(r"^\d{2}:\d{2}:\d{2}\s+", "", line)[:200])     # the bot's own clock prefix would double the one we add
        except Exception:
            pass
        proc.wait()
        if self.want and proc is self.proc:            # it stopped by itself -> bring it back (a few times)
            self.state = "disconnected"
            self.quick_crashes = self.quick_crashes + 1 if time.time() - self.t0 < 30 else 0
            if self.quick_crashes >= 4:
                self.state = "error"; self.log("WhatsApp bot keeps stopping – check the log above (Chrome/Edge installed? run INSTALL_WHATSAPP.bat).")
                return
            self.log("WhatsApp bot stopped – restarting in 8 s…")
            time.sleep(8)
            if self.want and proc is self.proc:
                self.proc = None; self.start()

    def _tg_event(self, t):
        st = t.get("state")
        if st == "ready": self.tg_state, self.tg_user, self.tg_err = "ready", t.get("user") or "", ""
        elif st == "badtoken": self.tg_state, self.tg_err = "badtoken", "Wrong token"
        elif st == "error": self.tg_state, self.tg_err = "error", t.get("msg") or ""
        elif st == "off": self.tg_state, self.tg_user, self.tg_err = "off", "", ""
        if t.get("owner") and self.on_tgowner:
            try: self.on_tgowner(t["owner"], t.get("name") or "")
            except Exception: pass

    def _event(self, d):
        if "tg" in d: return self._tg_event(d["tg"])
        if "tgcmd" in d:                                  # the owner typed a command in Telegram
            if self.on_tgcmd: threading.Thread(target=self.on_tgcmd, args=(d["tgcmd"],), daemon=True).start()
            return
        s = d.get("state")
        if s == "qr":
            self.qr, self.qr_img, self.state = d.get("qr", ""), d.get("qrImg", ""), "qr"
        elif s in ("authenticated", "ready", "disconnected", "error", "starting", "link"):  # v2.66 link = not linked yet, waiting to show QR
            was = self.state
            self.state = s; self.qr = self.qr_img = ""
            if s == "ready":
                self.number = d.get("number") or self.number; self.quick_crashes = 0
                if was != "ready":                                    # the bot repeats "ready" every 30 s as a heartbeat - log / push only the real change
                    self.log("WhatsApp connected +" + self.number); self.push_cfg()
        elif s == "loggedout":
            self.state = "stopped"; self.number = ""

    def stop(self):
        self.want = False
        p = self.proc
        if p and p.poll() is None:
            try: p.stdin.write("quit\n"); p.stdin.flush()                 # polite: the bot closes its own browser
            except Exception: pass
            try: p.wait(2)
            except Exception: pass
        if p: kill_tree(p)                                                  # taskkill /F /T /PID: the whole tree, even if node already exited
        self.proc = None
        self.kill_orphans(); self.clear_locks()                             # nothing is left holding .wa-session
        if self.state not in ("no_node", "no_modules", "no_script", "no_key"): self.state = "stopped"
        self.qr = self.qr_img = ""

    def reconnect(self):
        self.stop(); time.sleep(1); return self.start()

    def logout(self):
        """Unlink the shop's WhatsApp (phone side too) and show a fresh QR."""
        p = self.proc
        if p and p.poll() is None:
            try: p.stdin.write("logout\n"); p.stdin.flush()
            except Exception: pass
            try: p.wait(12)
            except Exception: pass
        self.stop()
        sess = os.path.join(app_dir(), ".wa-session")
        if os.path.basename(sess) == ".wa-session" and not is_protected_path(sess):      # only our own isolated profile, never a browser folder
            shutil.rmtree(sess, ignore_errors=True)
        self.number = ""; self.log("WhatsApp unlinked. Starting again for a new QR code…")
        time.sleep(1); return self.start()

    def install(self):
        if self.installing: return False
        npm = shutil.which("npm")
        if not npm or not node_exe():
            self.state = "no_node"; return False
        self.installing = True; self.log("Installing WhatsApp parts (npm install) – this takes a few minutes…")

        def go():
            try:
                pr = subprocess.Popen([npm, "install", "--no-audit", "--no-fund"], cwd=app_dir(), env=dict(os.environ, PUPPETEER_SKIP_DOWNLOAD="true"),
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=CNW, text=True, encoding="utf-8", errors="replace")
                for line in pr.stdout:
                    if line.strip(): self.log("npm: " + line.strip()[:160])
                pr.wait()
                self.log("Install finished." if pr.returncode == 0 else f"Install FAILED (code {pr.returncode}) – see lines above.")
            except Exception as e:
                self.log(f"Install failed: {e}")
            self.installing = False
            if self.problem() is None and self.cfg.get("wa_auto", True): self.start()
        threading.Thread(target=go, daemon=True).start()
        return True

    def view(self):
        with self.lock: lines = list(self.lines)[-250:]
        return {"state": self.state, "qr": self.qr, "qr_img": self.qr_img, "number": self.number, "running": self.running(),
                "problem": self.problem(), "installing": self.installing, "log": lines}


# ------------------------------------------------------------------ mirror of the counter queue (Live Queue tab)
class Mirror:
    """Reads the same queue the counter shows (website + WhatsApp + cash) so this window can show / act on every job."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.orders = []; self.flags = {}; self.wa_site = {}; self.stats = {}
        self.prices = {}; self._pr_ts = 0; self.on_prices = None      # shop prices: used for the WhatsApp price message
        self.ok = False; self.err = ""; self.last_ok = None
        self.stop = threading.Event(); self.wake = threading.Event(); self._st_ts = 0
        self.idle = False                 # window hidden -> poll slowly, skip the revenue stats
        self.on_cash = None               # callback(list_of_new_cash_orders) – used for the tray notification
        self.on_approved = None           # callback() – a job became printable: wake the print agent at once
        self.live = lambda: False         # set by main(): True while the live-wake watcher is working
        self._cash_seen = None; self._appr_seen = None

    def _watch(self):
        cash = {o["id"]: o for o in self.orders if o.get("status") == "cash_wait"}
        appr = {o["id"] for o in self.orders if o.get("status") == "approved"}
        if self._cash_seen is not None:
            new = [o for i, o in cash.items() if i not in self._cash_seen]
            if new and self.on_cash:
                try: self.on_cash(new)
                except Exception: pass
            if (appr - self._appr_seen) and self.on_approved:
                try: self.on_approved()
                except Exception: pass
        self._cash_seen = set(cash); self._appr_seen = appr

    def loop(self):
        while not self.stop.is_set():
            try:
                if self.cfg.get("key"):
                    d = api(self.cfg, "GET", "/api/admin/orders", timeout=20)
                    self.orders, self.flags, self.wa_site = d.get("orders", []), d.get("flags", {}), d.get("wa", {})
                    self._watch()
                    if not self.idle and time.time() - self._st_ts > 15:
                        self.stats = api(self.cfg, "GET", "/api/admin/stats", timeout=20); self._st_ts = time.time(); self.stats["_day"] = ist_day_start_ms()
                    if time.time() - self._pr_ts > 300:                  # every 5 min
                        self._pr_ts = time.time()
                        try:
                            pr = api(self.cfg, "GET", "/api/admin/prices", timeout=20).get("prices") or {}
                            if pr != self.prices:
                                self.prices = pr
                                if self.on_prices: self.on_prices()
                        except Exception: pass
                    self.ok = True; self.err = ""; self.last_ok = time.time()
            except urllib.error.HTTPError as e:
                self.ok = False; self.err = "Wrong agent key" if e.code in (401, 403) else f"Server error {e.code}"
            except Exception as e:
                self.ok = False; self.err = "No internet / website unreachable"
            self.wake.wait(5 if self.live() else (8 if self.idle else 2)); self.wake.clear()   # v2.8: Live Queue feels instant (2s visible)


class WebState:
    """What the agent threads report; the web window polls it through Api.get_state()."""
    def __init__(self):
        self.lock = threading.Lock()
        self.lines = deque(maxlen=300)
        self.jobs = {}
        self.conn = ""
        self.on_printers = None

    def log(self, m):
        with self.lock: self.lines.append(time.strftime("%H:%M:%S ") + str(m))

    def job(self, oid, summ, status):
        with self.lock:
            self.jobs[oid] = (summ, status)
            while len(self.jobs) > 60: self.jobs.pop(next(iter(self.jobs)))

    def job_remove(self, oid):
        with self.lock:
            if oid in self.jobs and "Waiting" in self.jobs[oid][1]: del self.jobs[oid]

    def event(self, name, arg=None):
        if name == "conn": self.conn = arg
        elif name == "printers" and self.on_printers: self.on_printers()


ORDER_ACTIONS = {"approve": "approve", "cash": "cash-approve", "reject": "reject", "reprint": "reprint"}
PREFS = {"sound": bool, "theme": ("light", "dark"), "wa_auto": bool, "preview_on": bool,
         "paper_bw": ("A4", "A3", "A5", "letter", "legal"), "paper_color": ("A4", "A3", "A5", "letter", "legal"),
         "paper_passport": ("4x6", "A4"), "paper_id": ("A4", "4x6"),
         "bin_bw": str, "bin_color": str, "bin_passport": str, "bin_id": str,
         "duplex_bw": ("single", "duplex"), "duplex_color": ("single", "duplex"), "duplex_a3": ("single", "duplex"),
         "duplex_passport": ("single", "duplex"), "duplex_id": ("single", "duplex"),
         "p2p_receiver": bool}


# ------------------------------------------------------------------ Tools / Dependencies check (v2.1)
# Real detection only: every item below is something the agent code actually
# calls (see requirements.txt, package.json, BUILD_EXE.bat, local-print-server.js,
# passport_sheet.py). Checking runs on a background thread and never touches
# printing / P2P / WhatsApp. Install actions either open the official download
# page, run an existing bundled install script, or run pip/npm with fixed
# package names - always after an explicit in-app confirmation.
TOOL_URLS = {
    "node": "https://nodejs.org/en/download",
    "sumatra": "https://www.sumatrapdfreader.org/download-free-pdf-viewer",
    "qpdf": "https://github.com/qpdf/qpdf/releases",
    "python": "https://www.python.org/downloads/",
    "webview2": "https://developer.microsoft.com/en-us/microsoft-edge/webview2/",
    "libreoffice": "https://www.libreoffice.org/download/download-libreoffice/",
}
WA_PACKAGES = ["@whiskeysockets/baileys", "@napi-rs/canvas", "pdf-lib", "pdf-to-printer", "qrcode", "qrcode-terminal"]


def _tool(tid, name, purpose, level, ok, detail="", action="", action_label="", confirm=""):
    return {"id": tid, "name": name, "purpose": purpose, "level": level,
            "status": "installed" if ok else "missing", "detail": detail,
            "action": "" if ok else action, "action_label": "" if ok else action_label,
            "confirm": "" if ok else confirm}


def _ver_line(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=CNW)
        out = (r.stdout or r.stderr or "").strip().splitlines()
        return out[0].strip()[:80] if out else ""
    except Exception:
        return ""


def _find_qpdf():
    """Same places local-print-server.js looks: QPDF_PATH, bundled qpdf folder/file, Program Files, PATH."""
    cands = []
    p = read_config_env("QPDF_PATH") or os.environ.get("QPDF_PATH", "")
    if p: cands.append(p)
    qdir = os.path.join(app_dir(), "qpdf")
    for root, dirs, files in os.walk(qdir):
        if root[len(qdir):].count(os.sep) > 3: dirs[:] = []
        for f in files:
            if f.lower() in ("qpdf.exe", "qpdf"): cands.append(os.path.join(root, f))
    cands += [os.path.join(app_dir(), "qpdf.exe"), r"C:\Program Files\qpdf\bin\qpdf.exe",
              r"C:\Program Files (x86)\qpdf\bin\qpdf.exe", shutil.which("qpdf") or ""]
    for c in cands:
        if c and (os.path.exists(c) or os.sep not in c):
            v = _ver_line([c, "--version"], timeout=8)
            if v: return c, v
    return "", ""


def _webview2_version():
    if not IS_WIN: return "not-needed"
    try:
        import winreg
        for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
                          (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    pv = winreg.QueryValueEx(k, "pv")[0]
                    if pv and pv != "0.0.0.0": return str(pv)
            except OSError:
                pass
    except Exception:
        pass
    return ""


def _system_python_cmd():
    """[cmd...] for a real Python (for rembg/pip), or None. The frozen .exe is not one."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    try:
        import passport_sheet
        py = passport_sheet._system_python()
        return list(py) if isinstance(py, (list, tuple)) else ([py] if py else None)
    except Exception:
        return None


def _py_pkg_versions(py, names):
    """{package: version} from a Python's installed metadata (no heavy imports)."""
    if not py: return {}
    code = ("from importlib.metadata import version,PackageNotFoundError\n"
            "for n in %r:\n"
            "    try: print(n+'='+version(n))\n"
            "    except PackageNotFoundError: pass\n" % (names,))
    try:
        r = subprocess.run(py + ["-c", code], capture_output=True, text=True, timeout=30, creationflags=CNW)
        return dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
    except Exception:
        return {}


def check_tools(printers=None):
    """-> [tool dicts]. Pure detection; safe to run on a background thread."""
    import importlib.util
    items = []
    frozen = bool(getattr(sys, "frozen", False))

    # Agent window runtime (pywebview uses Edge WebView2 on Windows)
    wv = _webview2_version()
    items.append(_tool("webview2", "Microsoft Edge WebView2 Runtime",
                       "Shows this Agent window on Windows.", "Required",
                       bool(wv), ("Version " + wv) if wv and wv != "not-needed" else ("Not needed on this system" if wv else "Not found on this PC"),
                       "open_url", "Download / Install",
                       "This opens Microsoft's official WebView2 download page in your browser. Install the Evergreen Runtime there, then press Recheck here."))
    # Agent app parts (bundled in the .exe; pip packages when running from Python)
    parts = [n for n, m in (("pywebview", "webview"), ("Pillow", "PIL"), ("pystray", "pystray")) if importlib.util.find_spec(m)]
    items.append(_tool("app_parts", "Agent app parts (pywebview, Pillow, pystray)",
                       "The Agent window, images and tray icon.", "Required",
                       len(parts) == 3,
                       ("Bundled inside WindowsAgent.exe" if frozen else "Installed: " + ", ".join(parts)) if len(parts) == 3
                       else "Missing: " + ", ".join(n for n in ("pywebview", "Pillow", "pystray") if n not in parts),
                       "pip", "Install now",
                       "This runs pip install for pywebview, Pillow and pystray in your Python. Internet is needed. Printing is not interrupted."))
    # SumatraPDF - silent PDF/image printing
    try:
        sp = find_sumatra()
    except Exception:
        sp = ""
    bundled = bool(sp) and os.path.dirname(os.path.abspath(sp)) in (os.path.abspath(app_dir()), os.path.abspath(getattr(sys, "_MEIPASS", app_dir())))
    items.append(_tool("sumatra", "SumatraPDF",
                       "Silent printing of PDFs and documents.", "Required",
                       bool(sp), ("Bundled with the agent: " if bundled else "") + sp if sp else "SumatraPDF.exe not found",
                       "open_url", "Download / Install",
                       "This opens the official SumatraPDF download page. Download the portable version, rename it to SumatraPDF.exe, put it in the print-agent folder, then press Recheck here."))
    # Printers
    pr = printers if printers is not None else list_printers()
    names = [p.get("name", "") for p in pr if p.get("name")]
    items.append(_tool("printers", "Printer(s) on this PC",
                       "At least one printer must be installed in Windows.", "Required",
                       bool(names), (str(len(names)) + " found: " + ", ".join(names[:3]) + ("…" if len(names) > 3 else "")) if names else "No printer found in Windows",
                       "printer_settings", "Open printer settings",
                       "This opens Windows printer settings. Install your printer there (USB or Wi-Fi), then press Recheck here."))
    # Node.js - WhatsApp/Telegram bot process
    node = node_exe()
    nv = _ver_line([node, "--version"]) if node else ""
    items.append(_tool("node", "Node.js",
                       "Runs the WhatsApp + Telegram bot (local-print-server.js).", "Required",
                       bool(node), (nv + " · " + node) if node else "Node.js not found (version 18 or newer is needed)",
                       "open_url", "Download / Install",
                       "This opens the official Node.js download page. Install the LTS version, then press Recheck here."))
    # WhatsApp parts (Baileys + the other npm packages in package.json)
    missing_pkg, baileys_v = [], ""
    for pkg in WA_PACKAGES:
        pj = os.path.join(app_dir(), "node_modules", *pkg.split("/"), "package.json")
        if not os.path.exists(pj):
            missing_pkg.append(pkg)
        elif pkg.endswith("baileys"):
            try: baileys_v = json.load(open(pj, encoding="utf-8")).get("version", "")
            except Exception: pass
    items.append(_tool("wa_parts", "WhatsApp parts (Baileys + packages)",
                       "WhatsApp login and bot, QR codes, PDF making for the bot.", "Required",
                       not missing_pkg,
                       ("Baileys " + baileys_v + " · all packages in node_modules") if not missing_pkg
                       else "Missing in node_modules: " + ", ".join(missing_pkg),
                       "npm", "Install now",
                       "This runs npm install in the print-agent folder (the same as INSTALL_WHATSAPP.bat). It needs Node.js and internet, and takes a few minutes. Printing is not interrupted."))
    # QPDF - password-protected PDFs (optional feature)
    qp, qv = _find_qpdf()
    qbundled = bool(qp) and os.path.abspath(qp).startswith(os.path.abspath(app_dir()))
    items.append(_tool("qpdf", "QPDF",
                       "Opens customers' password-protected PDFs (bot asks for the password).", "Optional",
                       bool(qp), ((qv + " · ") if qv else "") + ("bundled in the agent folder" if qbundled else qp) if qp else "Not installed - password PDFs are refused",
                       "qpdf", "Download / Install",
                       "If INSTALL_QPDF.bat is in the print-agent folder it will open in a window - follow it there. Otherwise the official QPDF download page opens. Then press Recheck here."))
    # System Python (needed for rembg when the agent runs as .exe, and to rebuild the .exe)
    py = _system_python_cmd()
    pyv = _ver_line(py + ["--version"]) if py else ""
    items.append(_tool("python", "Python (system)",
                       "Needed for passport background removal (rembg) and to rebuild the .exe.", "Optional",
                       bool(py), (pyv + " · " + " ".join(py)) if py else "No system Python found",
                       "open_url", "Download / Install",
                       "This opens the official Python download page. Install Python 3.12 and tick \"Add python.exe to PATH\", then press Recheck here."))
    # rembg + onnxruntime - passport background removal (the owner's "background" tool)
    rv = {}
    if importlib.util.find_spec("rembg") and importlib.util.find_spec("onnxruntime"):
        rv = _py_pkg_versions([sys.executable], ["rembg", "onnxruntime"]) if not frozen else {"rembg": "installed", "onnxruntime": "installed"}
    if not rv:
        rv = _py_pkg_versions(py, ["rembg", "onnxruntime"])
    rembg_ok = "rembg" in rv and "onnxruntime" in rv
    items.append(_tool("rembg", "rembg + onnxruntime (background removal)",
                       "Removes the background from passport photos on this PC.", "Optional",
                       rembg_ok,
                       ("rembg " + rv.get("rembg", "") + " · onnxruntime " + rv.get("onnxruntime", "")) if rembg_ok
                       else "Not installed - passport photos keep their original background",
                       "pip", "Install now",
                       "This runs pip install rembg onnxruntime pillow in your Python (needs Python + internet, a few minutes; the ~170 MB model downloads on first use). Printing is not interrupted."))
    # LibreOffice - Word/Excel/PowerPoint printing (fallback: the file's own app)
    soffice = shutil.which("soffice") or next((p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                                                           r"C:\Program Files (x86)\LibreOffice\program\soffice.exe") if os.path.exists(p)), "")
    lv = _ver_line([soffice, "--version"], timeout=20) if soffice else ""
    items.append(_tool("libreoffice", "LibreOffice",
                       "Better printing of Word / Excel / PowerPoint files.", "Optional",
                       bool(soffice), (lv + " · " if lv else "") + soffice if soffice else "Not installed - Office files print through their own app",
                       "open_url", "Download / Install",
                       "This opens the official LibreOffice download page. Install it there, then press Recheck here."))
    # Optional Python extras used only when present
    for tid, name, purpose, mod, pkg in (
            ("pymupdf", "PyMuPDF", "PDF first-page previews in the Live Queue (built into the EXE).", "fitz", "PyMuPDF"),
            ("pikepdf", "pikepdf / qpdf PDF engine", "Fast lossless Merge, Split, Rotate, Lock/Unlock, Compress and Watermark in Cyber Tools (built into the EXE since v2.84).", "pikepdf", "pikepdf"),
            ("opencv", "OpenCV", "More accurate face-centred passport crop.", "cv2", "opencv-python-headless")):
        ok = bool(importlib.util.find_spec(mod)) or pkg in _py_pkg_versions(py, [pkg])
        items.append(_tool(tid, name, purpose, "Optional", ok,
                           "Installed" if ok else "Not installed - the agent works without it",
                           "pip", "Install now",
                           "This runs pip install " + pkg + " in your Python (internet needed). Note: the .exe only picks it up after the next BUILD_EXE.bat rebuild."))
    return items


# ------------------------------------------------------------------ Wi-Fi Share (v2.35)
# Same protocol as Android Agent: UDP discovery on 47831, TCP transfer on 47832.
# Resumable: the receiver keeps a .part file keyed by the file SHA-256 and
# replies "OK <offset>", so a dropped connection continues where it stopped.
# The sender retries up to 5 times with backoff; the receiver verifies the
# SHA-256 before renaming .part to the final name and only then replies DONE.
# v2.35: incoming files are AUTO-ACCEPTED (direct send, no Accept/Reject
# confirmation). Multiple files queue in both directions; every file ends in
# a clear green 100% Complete state (status + toast + tray notification).
WIFI_APP = "rajesh-wifi-share"
WIFI_UDP_PORT = 47831
WIFI_TCP_PORT = 47832
WIFI_CHUNK = 262144


def _wifi_device_name():
    return (platform.node() or socket.gethostname() or "Windows PC").strip() or "Windows PC"


def _wifi_save_dir():
    return os.path.join(os.path.expanduser("~"), "Downloads", "RajeshShare")


def _wifi_safe_name(name):
    name = os.path.basename(str(name or "file").replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "file"
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:160] + "." + ext[:16]) if dot and stem else name[:180]
    return name


def _wifi_dedupe_path(folder, name):
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    cand = os.path.join(folder, name)
    n = 1
    while os.path.exists(cand):
        cand = os.path.join(folder, f"{stem} ({n})" + ("." + ext if ext else ""))
        n += 1
    return cand


def _sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()



# ------------------------------------------------------------------ Customer Wi-Fi Send (v2.36)
# Local HTTP page for walk-in customers on the SAME shop Wi-Fi (no internet):
# the Wi-Fi Share tab shows a QR + URL http://<LAN-IP>:8765/?t=<random token>;
# the customer scans it, picks file(s), taps Send, and the files land in
# Downloads\RajeshShare\Customer\<name-date>\ with the usual 100% Complete
# status/toast/tray notification. Security: random per-start token in the URL
# (rotatable with "New QR"), private/LAN client IPs only, no size limit (v2.37),
# sanitised names, executable types refused, no directory listing - every
# other path is a plain 404.
CUST_PORT = 8765
# v2.37: NO size limit - unlimited file size, streamed chunk-by-chunk to disk
# (never held in RAM), so a huge file only needs free disk space on the PC.
CUST_MAX_FILES = 50
CUST_REQ_WAIT = 300            # v2.38: owner has 5 min to Accept/Reject a customer request
CUST_REQ_ACCEPT_WINDOW = 7200  # after Accept, uploads may start for 2 h (huge files, retries)
CUST_BLOCKED_EXT = {"exe", "bat", "cmd", "com", "scr", "msi", "ps1", "vbs", "vbe",
                    "js", "jse", "jar", "lnk", "hta", "reg", "dll", "sh", "apk"}


def _cust_customer_dir():
    return os.path.join(_wifi_save_dir(), "Customer")


def _cust_safe_person(name):
    """Customer name -> safe folder piece (Bengali names stay readable)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", str(name or "")).strip(" .")
    name = re.sub(r"\s+", " ", name)[:40].strip(" .")
    return name or "Customer"


def _is_rfc1918(ip):
    try:
        a = ipaddress.ip_address(ip)
    except Exception:
        return False
    return a in ipaddress.ip_network("192.168.0.0/16") or \
        a in ipaddress.ip_network("10.0.0.0/8") or \
        a in ipaddress.ip_network("172.16.0.0/12")


def _cust_lan_ip():
    """Best private IPv4 of this PC (the address a phone on the shop Wi-Fi can reach)."""
    cands = []
    try:
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.connect(("8.8.8.8", 80))
        cands.append(u.getsockname()[0])      # the interface with the default route first
        u.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            cands.append(info[4][0])
    except Exception:
        pass
    priv = []
    for ip in cands:
        try:
            a = ipaddress.ip_address(ip)
        except Exception:
            continue
        if _is_rfc1918(ip) and ip not in priv:
            priv.append(ip)
    if not priv:
        return ""
    def rank(ip):
        return (0 if ip.startswith("192.168.") else 1 if ip.startswith("10.") else 2,
                cands.index(ip))
    return sorted(priv, key=rank)[0]


CUSTOMER_PAGE = """<!DOCTYPE html><html lang="bn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#C2410C">
<title>Wi-Fi Send – দোকানের Wi-Fi দিয়ে ফাইল পাঠান | rajeshshop.in</title>
<style>
*{box-sizing:border-box;margin:0;-webkit-tap-highlight-color:transparent}
:root{--ink:#1c1917;--mut:#57534e;--line:#e7e0d8;--card:#fff;--bg:#faf6f1;--or:#ea580c;--ord:#c2410c;--soft:#fff1e6;--ok:#15803d;--okbg:#f0fdf4;--bad:#b91c1c;--badbg:#fef2f2}
@media(prefers-color-scheme:dark){:root{--ink:#f5f0ea;--mut:#b8aea2;--line:#3a332c;--card:#221d18;--bg:#171310;--soft:#33241a;--okbg:#12271a;--badbg:#2b1414}}
body{font-family:Figtree,'Hind Siliguri',system-ui,-apple-system,'Segoe UI',Roboto,'Noto Sans Bengali',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55}
.top{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:10px;padding:12px 16px;background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
.top .logo{width:34px;height:34px;border-radius:9px;background:linear-gradient(135deg,#f97316,#c2410c);display:grid;place-items:center;color:#fff;flex:none}
.top b{font-size:17px}.top small{display:block;color:var(--mut);font-weight:600;font-size:12px;line-height:1.2}
.top .sp{flex:1}
.lang{border:1.5px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:8px 14px;font:inherit;font-weight:700;cursor:pointer;min-height:40px}
.wrap{max-width:720px;margin:0 auto;padding:20px 16px 40px}
.hero{text-align:center;padding:14px 6px 6px}
.hero .ic{width:76px;height:76px;margin:0 auto 12px;border-radius:24px;background:linear-gradient(135deg,#f97316,#c2410c);display:grid;place-items:center;color:#fff;box-shadow:0 12px 28px rgba(234,88,12,.32)}
.hero h1{font-size:30px;line-height:1.2}
.hero p{color:var(--mut);margin-top:8px;font-size:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:18px;margin-top:16px;box-shadow:0 2px 10px rgba(28,25,23,.05)}
.status{display:flex;gap:13px;align-items:flex-start}
.dot{width:15px;height:15px;border-radius:50%;background:var(--ok);box-shadow:0 0 0 5px color-mix(in srgb,var(--ok) 18%,transparent);flex:none;margin-top:5px}
.status b{font-size:17px}.status p{color:var(--mut);margin-top:3px}
h2{font-size:19px;margin-bottom:4px}
label{display:block;font-weight:700;margin:15px 0 6px}
label .opt{color:var(--mut);font-weight:600;font-size:14px}
input[type=text]{width:100%;min-height:52px;border:1.5px solid var(--line);border-radius:13px;background:var(--bg);color:var(--ink);font:inherit;font-size:17px;padding:10px 13px}
input[type=text]:focus{outline:2px solid var(--or);outline-offset:1px;border-color:var(--or)}
.pick{display:flex;flex-direction:column;align-items:center;gap:7px;width:100%;padding:28px 16px;border:2px dashed color-mix(in srgb,var(--or) 45%,var(--line));background:var(--soft);border-radius:16px;text-align:center;cursor:pointer;margin:0;transition:border-color .15s,background .15s}
.pick:active{border-color:var(--or)}
.pick .pic{width:54px;height:54px;border-radius:17px;background:linear-gradient(135deg,#f97316,#c2410c);display:grid;place-items:center;color:#fff;box-shadow:0 8px 20px rgba(234,88,12,.3)}
.pick b{font-size:17.5px;color:var(--ord)}
.pick span{color:var(--mut);font-size:14px;line-height:1.5;font-weight:500}
input[type=file]{display:none}
.sum{display:none;margin-top:14px;color:var(--mut);font-size:14px;font-weight:700}
.row{display:flex;gap:12px;padding:13px 0;border-top:1px dashed var(--line);align-items:flex-start}
.row:first-child{border-top:0}
.fic{width:42px;height:42px;flex:none;border-radius:13px;background:var(--soft);color:var(--ord);display:grid;place-items:center}
.row .mid{flex:1;min-width:0}
.row .nm{font-weight:700;word-break:break-all;line-height:1.35}
.row .sz{color:var(--mut);font-size:13px;font-weight:600}
.barwrap{height:9px;background:color-mix(in srgb,var(--line) 55%,transparent);border-radius:999px;overflow:hidden;margin-top:8px}
.bar{height:100%;width:0;background:linear-gradient(90deg,#f97316,#ea580c);border-radius:999px;transition:width .25s}
.bar.done{background:var(--ok)}.bar.fail{background:var(--bad)}
.st{display:flex;align-items:center;gap:5px;font-size:13.5px;margin-top:6px;color:var(--mut);font-weight:600}
.st.ok{color:var(--ok);font-weight:800}.st.bad{color:var(--bad);font-weight:700}
.rm{flex:none;width:34px;height:34px;border:1.5px solid var(--line);background:var(--card);color:var(--mut);border-radius:11px;display:grid;place-items:center;cursor:pointer;padding:0}
.bigbtn{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;min-height:58px;margin-top:16px;border:0;border-radius:16px;background:linear-gradient(135deg,#f97316,#c2410c);color:#fff;font:inherit;font-size:18px;font-weight:800;cursor:pointer;box-shadow:0 10px 24px rgba(234,88,12,.3)}
.bigbtn:active{transform:scale(.99)}
.bigbtn:disabled{background:color-mix(in srgb,var(--line) 80%,var(--mut));box-shadow:none;cursor:default;transform:none}
.pendbox{display:none;margin-top:16px;background:var(--soft);border:1.5px solid var(--or);border-radius:16px;padding:22px 18px;text-align:center}
.pendbox .spin{width:52px;height:52px;margin:0 auto 12px;border-radius:50%;border:5px solid color-mix(in srgb,var(--or) 25%,transparent);border-top-color:var(--or);animation:sp 0.9s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.pendbox b{font-size:19px;display:block;line-height:1.4}
.pendbox span{color:var(--mut);font-size:15px;font-weight:600;display:block;margin-top:5px;line-height:1.55}
.pendsum{margin-top:12px;font-weight:800;color:var(--ord);font-size:15px;word-break:break-all}
.cancelbtn{margin-top:15px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);border-radius:13px;padding:11px 22px;font:inherit;font-weight:800;cursor:pointer;min-height:46px}
.rejbox{display:none;margin-top:16px;background:var(--badbg);border:1.5px solid var(--bad);border-radius:16px;padding:20px 18px;text-align:center}
.rejbox .rx{width:56px;height:56px;margin:0 auto 9px;border-radius:50%;background:var(--bad);color:#fff;display:grid;place-items:center}
.rejbox b{font-size:19px;display:block;line-height:1.4}
.rejbox span{color:var(--mut);font-size:15px;font-weight:600;display:block;margin-top:5px;line-height:1.55}
.donebox{display:none;margin-top:16px;background:var(--okbg);border:1.5px solid var(--ok);border-radius:16px;padding:20px 18px;text-align:center}
.donebox .ck{width:56px;height:56px;margin:0 auto 9px;border-radius:50%;background:var(--ok);color:#fff;display:grid;place-items:center}
.donebox b{font-size:19px;display:block;line-height:1.4}
.donebox span{color:var(--mut);font-size:15px;font-weight:600}
.step{display:flex;gap:13px;padding:11px 0;border-top:1px dashed var(--line)}
.step:first-of-type{border-top:0;padding-top:8px}
.num{width:34px;height:34px;flex:none;border-radius:12px;background:var(--soft);color:var(--ord);display:grid;place-items:center;font-weight:800}
.step b{display:block}.step p{color:var(--mut);font-size:15px}
.foot{text-align:center;color:var(--mut);font-size:14px;margin-top:24px;line-height:1.7}
@media(max-width:420px){.hero h1{font-size:26px}}

</style></head><body>
<header class="top"><span class="logo" aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M2.5 9a15 15 0 0 1 19 0M5.5 12.5a10.5 10.5 0 0 1 13 0M8.6 16a6 6 0 0 1 6.8 0"/><circle cx="12" cy="19.4" r="1.4" fill="currentColor" stroke="none"/></svg></span><span><b>rajeshshop.in</b><small>Digital Seva Kendra</small></span><span class="sp"></span><button class="lang" id="langBtn" type="button">English</button></header>
<main class="wrap">
<section class="hero">
<div class="ic" aria-hidden="true"><svg width="42" height="42" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2.5 9a15 15 0 0 1 19 0M5.5 12.5a10.5 10.5 0 0 1 13 0M8.6 16a6 6 0 0 1 6.8 0"/><circle cx="12" cy="19.4" r="1.3" fill="currentColor" stroke="none"/></svg></div>
<h1>Wi-Fi Send</h1>
<p data-bn="দোকানে আছেন? শপের Wi-Fi দিয়ে সরাসরি ফাইল পাঠান — ইন্টারনেট ছাড়াই, খুব তাড়াতাড়ি প্রিন্ট হবে।" data-en="At the shop? Send your file directly over the shop Wi-Fi — no internet needed, printing is much faster.">দোকানে আছেন? শপের Wi-Fi দিয়ে সরাসরি ফাইল পাঠান — ইন্টারনেট ছাড়াই, খুব তাড়াতাড়ি প্রিন্ট হবে।</p>
</section>

<section class="card" aria-live="polite">
<div class="status"><span class="dot"></span><div><b data-bn="শপের Wi-Fi-তে যুক্ত আছেন" data-en="Connected to the shop Wi-Fi">শপের Wi-Fi-তে যুক্ত আছেন</b><p data-bn="ফাইল সরাসরি কাউন্টারের কম্পিউটারে যাবে। পাঠানো শেষ না হওয়া পর্যন্ত এই Wi-Fi-তেই থাকুন।" data-en="Files go straight to the counter PC. Stay on this Wi-Fi until sending finishes.">ফাইল সরাসরি কাউন্টারের কম্পিউটারে যাবে। পাঠানো শেষ না হওয়া পর্যন্ত এই Wi-Fi-তেই থাকুন।</p></div></div>
</section>

<section class="card">
<h2 data-bn="ফাইল পাঠান" data-en="Send your files">ফাইল পাঠান</h2>
<label for="nm"><span data-bn="আপনার নাম" data-en="Your name">আপনার নাম</span> <span class="opt" data-bn="(ঐচ্ছিক)" data-en="(optional)">(ঐচ্ছিক)</span></label>
<input type="text" id="nm" autocomplete="name" placeholder="নাম লিখুন" data-ph-bn="নাম লিখুন" data-ph-en="Type your name">
<label data-bn="ফাইল বেছে নিন" data-en="Choose files">ফাইল বেছে নিন</label>
<label class="pick" for="fl">
<span class="pic" aria-hidden="true"><svg width="27" height="27" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4m0 0 4.5 4.5M12 4 7.5 8.5"/><path d="M4 16.5V19a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-2.5"/></svg></span>
<b data-bn="ফাইল বেছে নিন" data-en="Choose file(s)">ফাইল বেছে নিন</b>
<span data-bn="ছবি, PDF, ডকুমেন্ট — একসাথে অনেকগুলোও হবে। কোনো সাইজ সীমা নেই।" data-en="Photos, PDF, documents — many at once is fine. No size limit.">ছবি, PDF, ডকুমেন্ট — একসাথে অনেকগুলোও হবে। কোনো সাইজ সীমা নেই।</span>
</label>
<input type="file" id="fl" multiple>
<div class="sum" id="sum"></div>
<div id="list"></div>
<button class="bigbtn" id="send" disabled><svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 3 10.5 13.5M21 3l-6.8 18-3.7-7.5L3 9.8 21 3z"/></svg><span id="sendLbl">পাঠান</span></button>
<div class="donebox" id="donebox">
<div class="ck" aria-hidden="true"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12.5 9.5 17.5 19.5 6.5"/></svg></div>
<b data-bn="Complete — 100% · সব ফাইল পৌঁছে গেছে!" data-en="Complete — 100% · All files received!">Complete — 100% · সব ফাইল পৌঁছে গেছে!</b>
<span data-bn="কাউন্টারে আপনার নাম বললেই প্রিন্ট পেয়ে যাবেন।" data-en="Tell your name at the counter to collect the print.">কাউন্টারে আপনার নাম বললেই প্রিন্ট পেয়ে যাবেন।</span>
</div>
<div class="pendbox" id="pendbox">
<div class="spin" aria-hidden="true"></div>
<b data-bn="কাউন্টারের অনুমতির অপেক্ষা করুন" data-en="Waiting for counter permission">কাউন্টারের অনুমতির অপেক্ষা করুন</b>
<span data-bn="কাউন্টারে বলুন Accept করতে। অনুমতি পেলেই ফাইল পাঠানো শুরু হবে — এখনো কোনো ফাইল যায়নি।" data-en="Please ask the counter to press Accept. Files start only after permission — nothing has been sent yet.">কাউন্টারে বলুন Accept করতে। অনুমতি পেলেই ফাইল পাঠানো শুরু হবে — এখনো কোনো ফাইল যায়নি।</span>
<div class="pendsum" id="pendsum"></div>
<button class="cancelbtn" id="cancelReq" type="button" data-bn="বাতিল করুন" data-en="Cancel">বাতিল করুন</button>
</div>
<div class="rejbox" id="rejbox">
<div class="rx" aria-hidden="true"><svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M5 5l14 14M19 5 5 19"/></svg></div>
<b id="rejTitle"></b>
<span id="rejText"></span>
<button class="cancelbtn" id="rejRetry" type="button" data-bn="আবার চেষ্টা করুন" data-en="Try again">আবার চেষ্টা করুন</button>
</div>
</section>

<section class="card">
<h2 data-bn="কীভাবে পাঠাবেন" data-en="How to send">কীভাবে পাঠাবেন</h2>
<div class="step"><span class="num">১</span><div><b data-bn="ফাইল বেছে নিন" data-en="Choose your files">ফাইল বেছে নিন</b><p data-bn="উপরে চাপ দিয়ে PDF বা ছবি বেছে নিন — একসাথে অনেকগুলোও হবে।" data-en="Tap above and pick your PDF or photos — many at once is fine.">উপরে চাপ দিয়ে PDF বা ছবি বেছে নিন — একসাথে অনেকগুলোও হবে।</p></div></div>
<div class="step"><span class="num">২</span><div><b data-bn="পাঠান চাপুন — কাউন্টার Accept করবে" data-en="Tap Send — the counter accepts">পাঠান চাপুন — কাউন্টার Accept করবে</b><p data-bn="কাউন্টার Accept করলেই ফাইল যাওয়া শুরু হবে। প্রতিটি ফাইলের পাশে কত % পাঠানো হলো দেখতে পাবেন। শেষ না হওয়া পর্যন্ত Wi-Fi বদলাবেন না।" data-en="Files start only after the counter presses Accept. You will see the % sent beside each file. Do not switch Wi-Fi until it finishes.">কাউন্টার Accept করলেই ফাইল যাওয়া শুরু হবে। প্রতিটি ফাইলের পাশে কত % পাঠানো হলো দেখতে পাবেন। শেষ না হওয়া পর্যন্ত Wi-Fi বদলাবেন না।</p></div></div>
<div class="step"><span class="num">৩</span><div><b data-bn="কাউন্টার থেকে প্রিন্ট নিন" data-en="Collect your print">কাউন্টার থেকে প্রিন্ট নিন</b><p data-bn="Complete — 100% দেখালে কাউন্টারে নাম বললেই প্রিন্ট পেয়ে যাবেন।" data-en="When you see Complete — 100%, tell your name at the counter to collect the print.">Complete — 100% দেখালে কাউন্টারে নাম বললেই প্রিন্ট পেয়ে যাবেন।</p></div></div>
</section>

<p class="foot"><span data-bn="কার্তিক মন্দিরের বিপরীতে, মাদারগাছি, করণদিঘি, উত্তর দিনাজপুর, পশ্চিমবঙ্গ ৭৩৩২১৫" data-en="Opposite Kartik Mandir, Madargachi, Karandighi, Uttar Dinajpur, West Bengal 733215">কার্তিক মন্দিরের বিপরীতে, মাদারগাছি, করণদিঘি, উত্তর দিনাজপুর, পশ্চিমবঙ্গ ৭৩৩২১৫</span><br><span data-bn="প্রতিদিন সকাল ৭:৩০ – রাত ৮টা" data-en="Open daily 7:30 AM – 8 PM">প্রতিদিন সকাল ৭:৩০ – রাত ৮টা</span></p>
</main>
<script>
var TOKEN=%%TOKEN%%,items=[],busy=false,lang='bn',reqId=null,pollTimer=null;
var $=function(id){return document.getElementById(id)};
var L={
 bn:{send:'পাঠান',sending:'পাঠানো হচ্ছে…',again:'আবার পাঠান',wait:'অপেক্ষা করছে',done:'Complete — 100%',fail:'হয়নি',lost:'Wi-Fi সংযোগ ছিন্ন হয়েছে',files:'টি ফাইল',remove:'বাদ দিন',rejected:'কাউন্টার থেকে অনুমতি দেওয়া হয়নি',rejText:'কোনো ফাইল পাঠানো হয়নি। কাউন্টারে কথা বলে আবার চেষ্টা করুন।',expired:'সময় শেষ হয়ে গেছে',expText:'কাউন্টার থেকে সাড়া পাওয়া যায়নি। কোনো ফাইল পাঠানো হয়নি — আবার চেষ্টা করুন।',reqFail:'অনুরোধ পাঠানো যায়নি — Wi-Fi দেখে আবার চেষ্টা করুন।'},
 en:{send:'Send',sending:'Sending…',again:'Send again',wait:'Waiting',done:'Complete — 100%',fail:'Failed',lost:'Wi-Fi connection lost',files:' file(s)',remove:'Remove',rejected:'Not accepted at the counter',rejText:'No files were sent. Please talk to the counter and try again.',expired:'Request timed out',expText:'The counter did not respond. No files were sent — please try again.',reqFail:'Could not send the request — check Wi-Fi and try again.'}
};
var ICO_DOC='<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 2.5h8L19 7.5v14H6z"/><path d="M13.5 2.5v5.5H19"/></svg>';
var ICO_IMG='<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4.5" width="18" height="15" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m4 18 5-5 3.5 3.5L16 13l4 4"/></svg>';
var ICO_OK='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12.5 9.5 17.5 19.5 6.5"/></svg>';
var ICO_X='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><path d="M5 5l14 14M19 5 5 19"/></svg>';
function esc(s){return String(s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function fmt(n){if(n<1024)return n+' B';if(n<1048576)return (n/1024).toFixed(1)+' KB';if(n<1073741824)return (n/1048576).toFixed(1)+' MB';return (n/1073741824).toFixed(2)+' GB'}
function isImg(name){return /\\.(jpe?g|png|gif|webp|bmp|heic|heif|avif)$/i.test(name)}
function render(){
 var t=L[lang];
 $('list').innerHTML=items.map(function(it,i){
  var st=it.state==='done'?'<div class="st ok">'+ICO_OK+t.done+'</div>'
   :it.state==='fail'?'<div class="st bad">'+ICO_X+t.fail+(it.err?' — '+esc(it.err==='lost'?t.lost:it.err):'')+'</div>'
   :it.state==='sending'?'<div class="st">'+t.sending+' '+it.pct+'%</div>'
   :'<div class="st">'+t.wait+'</div>';
  var rm=(it.state==='wait'||it.state==='fail')&&!busy
   ?'<button class="rm" type="button" data-rm="'+i+'" aria-label="'+t.remove+'"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M5 5l14 14M19 5 5 19"/></svg></button>':'';
  return '<div class="row"><span class="fic">'+(isImg(it.file.name)?ICO_IMG:ICO_DOC)+'</span>'
   +'<div class="mid"><div class="nm">'+esc(it.file.name)+'</div><div class="sz">'+fmt(it.file.size)+'</div>'
   +'<div class="barwrap"><div class="bar'+(it.state==='done'?' done':it.state==='fail'?' fail':'')+'" style="width:'+it.pct+'%"></div></div>'+st+'</div>'+rm+'</div>'}).join('');
 var sum=$('sum');
 if(items.length){var tot=items.reduce(function(a,it){return a+it.file.size},0);
  sum.textContent=items.length+t.files+' · '+fmt(tot);sum.style.display='block';}
 else sum.style.display='none';
 var ps=$('pendsum');if(ps&&items.length){var tot2=items.reduce(function(a,it){return a+it.file.size},0);var nmv=$('nm').value.trim();ps.textContent=(nmv?nmv+' · ':'')+items.length+t.files+' · '+fmt(tot2)}
 var pending=items.some(function(it){return it.state==='wait'||it.state==='fail'});
 $('send').disabled=busy||!items.length||!pending;
 $('sendLbl').textContent=busy?t.sending:(items.some(function(it){return it.state==='fail'})?t.again:t.send);
}
$('list').addEventListener('click',function(e){
 var b=e.target.closest?e.target.closest('[data-rm]'):null;
 if(!b||busy)return;
 items.splice(parseInt(b.getAttribute('data-rm'),10),1);
 if(!items.length)$('fl').value='';
 render();
});
$('fl').addEventListener('change',function(){
 items=Array.prototype.slice.call(this.files).map(function(f){
  return {file:f,pct:0,state:'wait',err:''}});
 $('donebox').style.display='none';$('rejbox').style.display='none';reqId=null;render();
});
function sendOne(it){
 return new Promise(function(resolve){
  var fd=new FormData();
  fd.append('name',$('nm').value.trim());
  fd.append('file_size',String(it.file.size));
  fd.append('file',it.file,it.file.name);
  var x=new XMLHttpRequest();
  x.open('POST','/upload?t='+encodeURIComponent(TOKEN)+(reqId?'&r='+encodeURIComponent(reqId):''));
  x.upload.onprogress=function(e){if(e.lengthComputable){it.pct=Math.min(99,Math.round(e.loaded*100/e.total));render()}};
  x.onload=function(){
   var r=null;try{r=JSON.parse(x.responseText)}catch(e){}
   if(x.status===200&&r&&r.ok&&r.files&&r.files.length){it.state='done';it.pct=100;it.err=''}
   else{it.state='fail';it.err=(r&&r.errors&&r.errors[0])||('HTTP '+x.status)}
   render();resolve();
  };
  x.onerror=function(){it.state='fail';it.err='lost';render();resolve()};
  it.state='sending';it.pct=0;render();x.send(fd);
 });
}
async function startUploads(){
 $('pendbox').style.display='none';$('rejbox').style.display='none';
 for(var i=0;i<items.length;i++){var it=items[i];
  if(it.state==='done')continue;
  await sendOne(it);}
 busy=false;render();
 if(items.length&&items.every(function(it){return it.state==='done'}))$('donebox').style.display='block';
}
function stopPoll(){if(pollTimer){clearInterval(pollTimer);pollTimer=null}}
function showRej(kind){
 var t=L[lang];
 $('rejTitle').textContent=kind==='expired'?t.expired:t.rejected;
 $('rejText').textContent=kind==='expired'?t.expText:t.rejText;
 $('rejbox').style.display='block';
}
function pollStatus(){
 fetch('/request-status?t='+encodeURIComponent(TOKEN)+'&id='+encodeURIComponent(reqId),{cache:'no-store'})
 .then(function(r){return r.json()}).then(function(d){
  if(!d||!d.ok)return;
  if(d.status==='accepted'){stopPoll();startUploads()}
  else if(d.status==='rejected'||d.status==='expired'||d.status==='cancelled'){
   stopPoll();reqId=null;$('pendbox').style.display='none';busy=false;showRej(d.status);render()}
 }).catch(function(){});
}
async function askPermission(){
 busy=true;$('donebox').style.display='none';$('rejbox').style.display='none';render();
 var payload={name:$('nm').value.trim(),files:items.filter(function(it){return it.state!=='done'})
  .map(function(it){return{name:it.file.name,size:it.file.size}})};
 try{
  var r=await fetch('/request?t='+encodeURIComponent(TOKEN),{method:'POST',
   headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  var d=await r.json();
  if(!r.ok||!d.ok||!d.id)throw new Error('bad');
  reqId=d.id;
  $('pendbox').style.display='block';render();
  stopPoll();pollTimer=setInterval(pollStatus,2000);pollStatus();
 }catch(e){
  busy=false;reqId=null;showRej('rejected');
  $('rejTitle').textContent=L[lang].reqFail;$('rejText').textContent='';render();
 }
}
$('cancelReq').addEventListener('click',function(){
 stopPoll();
 if(reqId)fetch('/request-cancel?t='+encodeURIComponent(TOKEN),{method:'POST',
  headers:{'Content-Type':'application/json'},body:JSON.stringify({id:reqId})}).catch(function(){});
 reqId=null;$('pendbox').style.display='none';busy=false;render();
});
$('rejRetry').addEventListener('click',function(){$('rejbox').style.display='none';reqId=null;render()});
$('send').addEventListener('click',function(){
 if(busy)return;
 if(reqId){busy=true;$('donebox').style.display='none';render();startUploads()}
 else askPermission();
});
function applyLang(){
 document.documentElement.lang=lang;
 document.querySelectorAll('[data-bn]').forEach(function(el){var v=el.getAttribute('data-'+lang);if(v)el.textContent=v});
 document.querySelectorAll('[data-ph-bn]').forEach(function(el){el.placeholder=el.getAttribute('data-ph-'+lang)||''});
 $('langBtn').textContent=lang==='bn'?'English':'বাংলা';
 render();
}
$('langBtn').addEventListener('click',function(){lang=lang==='bn'?'en':'bn';applyLang()});
applyLang();
</script></body></html>"""

CUSTOMER_DENIED = """<!DOCTYPE html><html lang="bn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#C2410C">
<title>Wi-Fi Send | rajeshshop.in</title>
<style>
*{box-sizing:border-box;margin:0}
:root{--ink:#1c1917;--mut:#57534e;--line:#e7e0d8;--card:#fff;--bg:#faf6f1;--ord:#c2410c}
@media(prefers-color-scheme:dark){:root{--ink:#f5f0ea;--mut:#b8aea2;--line:#3a332c;--card:#221d18;--bg:#171310}}
body{font-family:Figtree,'Hind Siliguri',system-ui,-apple-system,'Segoe UI',Roboto,'Noto Sans Bengali',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55}
.wrap{max-width:520px;margin:0 auto;padding:36px 16px 40px;text-align:center}
.ic{width:76px;height:76px;margin:0 auto 14px;border-radius:24px;background:linear-gradient(135deg,#f97316,#c2410c);display:grid;place-items:center;color:#fff;box-shadow:0 12px 28px rgba(234,88,12,.32)}
h1{font-size:26px;line-height:1.25}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:22px 18px;margin-top:18px;box-shadow:0 2px 10px rgba(28,25,23,.05)}
.card b{font-size:18px;display:block}
.card p{color:var(--mut);margin-top:6px}
.foot{color:var(--mut);font-size:14px;margin-top:22px;line-height:1.7}
.foot b{color:var(--ord)}
</style></head><body><main class="wrap">
<div class="ic" aria-hidden="true"><svg width="42" height="42" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M2.5 9a15 15 0 0 1 19 0M5.5 12.5a10.5 10.5 0 0 1 13 0M8.6 16a6 6 0 0 1 6.8 0"/><circle cx="12" cy="19.4" r="1.3" fill="currentColor" stroke="none"/></svg></div>
<h1>Wi-Fi Send</h1>
<div class="card">
<b>কাউন্টারের QR কোডটি স্ক্যান করুন</b>
<p>Please scan the QR code shown at the counter.<br>দোকানের Wi-Fi-তে যুক্ত থাকতে হবে — Join the shop Wi-Fi first.</p>
</div>
<p class="foot"><b>rajeshshop.in</b> · Digital Seva Kendra<br>কার্তিক মন্দিরের বিপরীতে, মাদারগাছি, করণদিঘি</p>
</main></body></html>"""


class _MultipartStream:
    """Streaming multipart reader: even a huge file never sits in memory."""

    def __init__(self, rfile, remaining):
        self.rfile, self.remaining, self.buf = rfile, remaining, b""

    def _fill(self):
        if self.remaining <= 0:
            return False
        chunk = self.rfile.read1(min(262144, self.remaining)) \
            if hasattr(self.rfile, "read1") else self.rfile.read(min(262144, self.remaining))
        if not chunk:
            self.remaining = 0
            return False
        self.remaining -= len(chunk)
        self.buf += chunk
        return True

    def read_exact(self, n):
        while len(self.buf) < n:
            if not self._fill():
                break
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def read_until(self, marker, sink=None, limit=None):
        """Bytes (or count, when sink is given) up to marker; marker is consumed."""
        acc, total, keep = bytearray(), 0, len(marker) - 1
        while True:
            i = self.buf.find(marker)
            if i >= 0:
                piece, self.buf = self.buf[:i], self.buf[i + len(marker):]
                if limit is not None and total + len(piece) > limit:
                    raise ValueError("part too large")
                if sink is not None:
                    if piece:
                        sink(piece)
                    return total + len(piece)
                acc += piece
                return bytes(acc)
            if len(self.buf) > keep:
                piece, self.buf = self.buf[:-keep] if keep else self.buf, \
                    self.buf[-keep:] if keep else b""
                total += len(piece)
                if limit is not None and total > limit:
                    raise ValueError("part too large")
                if sink is not None:
                    sink(piece)
                else:
                    acc += piece
            if not self._fill():
                raise ValueError("unexpected end of upload")


class WifiShare:
    """Wi-Fi file share: auto-discovery + resumable, checksum-verified transfer."""

    def __init__(self, log):
        self._log = log
        self.name = _wifi_device_name()
        self.my_id = uuid.uuid4().hex
        self.lock = threading.RLock()   # v2.38: state() -> customer_info() -> request prune re-enters
        self.devices = {}            # key -> {id,name,platform,ip,port,seen}
        self.picked = []             # local paths chosen for sending
        self.send_queue = []         # [{file,size,sent,percent,status}] - multiple files, in order
        self.recv_queue = []         # [{key,file,from,size,received,percent,status,saved}] - multiple incoming
        self._recv_locks = {}        # key -> lock (same file never written twice at once; retries queue)
        self.send_state = {"active": False, "file": "", "index": 0, "total_files": 0,
                           "sent": 0, "size": 0, "percent": 0, "code": "", "msg": "", "attempt": 0,
                           "done": False, "status": ""}
        self.recv_state = {"active": False, "file": "", "from": "", "received": 0,
                           "size": 0, "percent": 0, "msg": "", "done": False,
                           "status": "", "saved": ""}
        self.last_msg = ""
        self.msg_seq = 0
        self.error = ""
        self.listening = False
        self.on_incoming = None      # set by the GUI: pop the window up so progress/Complete is seen
        self.on_complete = None      # set by the GUI: tray notification when a transfer completes
        self.on_url_change = None    # v2.36: set by Api - push wifi_send URL to the bot (presence)
        self.cust_token = secrets.token_urlsafe(18)   # v2.36 customer QR token (new every start)
        self.cust_port = 0
        self.cust_error = ""
        self.cust_qr_img = ""
        self.cust_last_folder = ""
        self.cust_reqs = {}          # v2.38: id -> customer send request (owner Accept/Reject first)
        self._cust_ip = ""
        self._cust_ip_at = 0.0
        self._cust_qr_url = ""
        self._started = False
        self._udp = None
        self._local_ips = set()

    # ---------- helpers ----------
    def _say(self, msg):
        with self.lock:
            self.last_msg = msg
            self.msg_seq += 1
        self._log("Wi-Fi Share: " + msg)

    def _complete(self, msg):
        """Final 100% Complete: green status in the page (via msg) + toast + tray."""
        self._say(msg)
        if self.on_complete:
            try:
                self.on_complete(msg)
            except Exception:
                pass

    def _refresh_local_ips(self):
        ips = {"127.0.0.1"}
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ips.add(info[4][0])
        except Exception:
            pass
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.connect(("8.8.8.8", 80))
            ips.add(u.getsockname()[0])
            u.close()
        except Exception:
            pass
        self._local_ips = ips
        return ips

    def start(self):
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._udp_loop, daemon=True).start()
        threading.Thread(target=self._tcp_loop, daemon=True).start()
        threading.Thread(target=self._announce_loop, daemon=True).start()
        threading.Thread(target=self._customer_loop, daemon=True).start()   # v2.36 customer QR page
        threading.Thread(target=self._cust_watcher, daemon=True).start()

    # ---------- discovery ----------
    def _discover_packet(self):
        return json.dumps({"app": WIFI_APP, "type": "discover", "name": self.name,
                           "platform": "windows", "id": self.my_id}).encode()

    def _send_discover(self):
        try:
            sock = self._udp
            if sock is None:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                close = True
            else:
                close = False
            pkt = self._discover_packet()
            targets = {"255.255.255.255"}
            for ip in self._refresh_local_ips():
                parts = ip.split(".")
                if len(parts) == 4 and not ip.startswith("127."):
                    targets.add(".".join(parts[:3] + ["255"]))   # subnet broadcast too (multi-NIC PCs)
            for t in targets:
                try:
                    sock.sendto(pkt, (t, WIFI_UDP_PORT))
                except Exception:
                    pass
            if close:
                sock.close()
        except Exception:
            pass

    def _note_device(self, ip, name, platform_name, port, dev_id):
        if not ip or ip in self._local_ips:
            return
        key = dev_id or ip
        with self.lock:
            self.devices[key] = {"id": key, "name": str(name or "Device")[:60],
                                 "platform": str(platform_name or "")[:20], "ip": ip,
                                 "port": int(port or WIFI_TCP_PORT), "seen": time.time()}

    def _udp_loop(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", WIFI_UDP_PORT))
            self._udp = sock
        except Exception as e:
            self.error = f"Wi-Fi discovery could not start (UDP {WIFI_UDP_PORT}): {e}"
            self._log(self.error)
            return
        while True:
            try:
                data, addr = sock.recvfrom(65535)
            except Exception:
                time.sleep(1)
                continue
            try:
                d = json.loads(data.decode("utf-8", "replace"))
            except Exception:
                continue
            if not isinstance(d, dict) or d.get("app") != WIFI_APP:
                continue
            if d.get("id") and d.get("id") == self.my_id:
                continue
            ip = addr[0]
            if d.get("type") == "discover":
                self._note_device(ip, d.get("name"), d.get("platform"), WIFI_TCP_PORT, d.get("id"))
                reply = json.dumps({"app": WIFI_APP, "type": "here", "name": self.name,
                                    "platform": "windows", "port": WIFI_TCP_PORT,
                                    "id": self.my_id}).encode()
                try:
                    sock.sendto(reply, addr)
                except Exception:
                    pass
            elif d.get("type") == "here":
                self._note_device(ip, d.get("name"), d.get("platform"), d.get("port"), d.get("id"))

    def _announce_loop(self):
        # Both agents open = auto-connect: broadcast discover every 5 s, no clicks.
        while True:
            self._send_discover()
            cutoff = time.time() - 16
            with self.lock:
                for k in [k for k, v in self.devices.items() if v["seen"] < cutoff]:
                    del self.devices[k]
            time.sleep(5)

    def discover(self):
        self._send_discover()
        time.sleep(0.6)
        self._send_discover()
        time.sleep(0.9)
        return self.state()

    # ---------- state / UI ----------
    def state(self):
        with self.lock:
            devices = sorted((dict(v) for v in self.devices.values()),
                               key=lambda d: (d["name"].lower(), d["ip"]))
            files = []
            for path in self.picked:
                try:
                    files.append({"name": os.path.basename(path), "size": os.path.getsize(path)})
                except OSError:
                    pass
            return {"name": self.name, "devices": devices, "files": files,
                    "send": dict(self.send_state), "recv": dict(self.recv_state),
                    "send_queue": [dict(x) for x in self.send_queue],
                    "recv_queue": [dict(x) for x in self.recv_queue],
                    "incoming": None, "last_msg": self.last_msg, "msg_seq": self.msg_seq,
                    "error": self.error, "listening": self.listening,
                    "customer": self.customer_info(),
                    "save_dir": _wifi_save_dir()}

    def pick_files(self, window):
        paths = None
        if window is not None:
            try:
                import webview
                dlg = getattr(webview, "OPEN_DIALOG", None)
                if dlg is None:
                    dlg = webview.FileDialog.OPEN
                paths = window.create_file_dialog(dlg, allow_multiple=True)
            except Exception as e:
                self._log(f"Wi-Fi Share: file dialog failed ({e})")
                paths = None
        if not paths:
            try:
                import tkinter
                from tkinter import filedialog
                root = tkinter.Tk()
                root.withdraw()
                root.attributes("-topmost", True)
                paths = filedialog.askopenfilenames(title="Choose files to send")
                root.destroy()
            except Exception:
                paths = None
        if paths:
            with self.lock:
                self.picked = [str(x) for x in paths if os.path.isfile(str(x))]
        return self.state()

    def respond(self, pid, accept):
        return True                  # v2.35: auto-accept - kept only so old pages never error

    def open_folder(self):
        """Open the received-files folder (Downloads\\RajeshShare) in Explorer."""
        folder = _wifi_save_dir()
        try:
            os.makedirs(folder, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(folder)                     # Windows Explorer
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
            return {"ok": True, "msg": "Opened " + folder, "folder": folder}
        except Exception as e:
            return {"ok": False, "msg": f"Could not open folder: {e}", "folder": folder}

    # ---------- customer Wi-Fi Send (v2.36): local QR page, no internet ----------
    def customer_url(self):
        ip = self._cust_ip_cached()
        if not ip or not self.cust_port:
            return ""
        return f"http://{ip}:{self.cust_port}/?t={self.cust_token}"

    def _cust_ip_cached(self, force=False):
        now = time.time()
        if force or now - self._cust_ip_at > 15:
            ip = _cust_lan_ip()
            changed = ip != self._cust_ip and bool(ip or self._cust_ip)
            self._cust_ip, self._cust_ip_at = ip, now
            if changed and self.cust_port:
                self._cust_url_changed()
        return self._cust_ip

    def _cust_url_changed(self):
        url = self.customer_url()
        if not url:
            self._cust_qr_url = ""; self.cust_qr_img = ""
        if url and url != self._cust_qr_url:
            self._cust_qr_url = url
            self.cust_qr_img = ""
            threading.Thread(target=self._cust_make_qr, args=(url,), daemon=True).start()
            self._log(f"Customer Wi-Fi Send ready: {url}")
        if self.on_url_change:
            try:
                self.on_url_change()       # push wifi_send to the bot -> presence heartbeat
            except Exception:
                pass

    def _cust_make_qr(self, url):
        """QR PNG via the shop PC's existing Node 'qrcode' package (no new dep,
        works offline). If Node/modules are missing the tab falls back to the
        qrcodejs library the Agent page already loads, then to the plain URL."""
        try:
            node = node_exe()
            if not node:
                return
            js = ("require('qrcode').toDataURL(process.argv[1],{margin:1,width:320},"
                  "(e,u)=>{if(e)process.exit(1);console.log(u)})")
            r = subprocess.run([node, "-e", js, url], cwd=app_dir(), capture_output=True,
                               text=True, timeout=15, creationflags=CNW)
            out = (r.stdout or "").strip()
            if out.startswith("data:image/png;base64,") and self._cust_qr_url == url:
                self.cust_qr_img = out
        except Exception:
            pass

    def customer_info(self):
        url = self.customer_url()
        return {"url": url, "ip": self._cust_ip, "port": self.cust_port,
                "qr_img": self.cust_qr_img, "error": self.cust_error,
                "last_folder": self.cust_last_folder,
                "requests": self._cust_pending(),
                "save_dir": _cust_customer_dir()}

    def rotate_customer_token(self):
        with self.lock:
            self.cust_reqs.clear()       # new QR cancels every pending request
        self.cust_token = secrets.token_urlsafe(18)
        self._cust_url_changed()
        self._say("Customer Wi-Fi Send: new QR made - the old QR/link no longer works.")
        return self.state()

    def open_customer_folder(self):
        folder = self.cust_last_folder or _cust_customer_dir()
        try:
            os.makedirs(folder, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(folder)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
            return {"ok": True, "msg": "Opened " + folder, "folder": folder}
        except Exception as e:
            return {"ok": False, "msg": f"Could not open folder: {e}", "folder": folder}


    # ---------- customer send requests (v2.38): owner Accept/Reject BEFORE transfer ----------
    def _cust_fmt_size(self, n):
        n = float(n or 0)
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024

    def _cust_reqs_prune(self):
        now = time.time()
        with self.lock:
            for rid in list(self.cust_reqs):
                r = self.cust_reqs[rid]
                if r["status"] == "pending" and now - r["created"] > CUST_REQ_WAIT:
                    r["status"] = "expired"; r["decided"] = now
                gone = (r["status"] in ("rejected", "expired", "cancelled")
                        and now - (r.get("decided") or r["created"]) > 1800)
                stale = (r["status"] == "accepted"
                         and now - (r.get("decided") or now) > CUST_REQ_ACCEPT_WINDOW)
                if gone or stale:
                    del self.cust_reqs[rid]

    def cust_request(self, name, files, ip):
        """Customer asks permission; NO file data moves until the owner Accepts."""
        clean = []
        for f in (files or [])[:CUST_MAX_FILES]:
            if not isinstance(f, dict):
                continue
            fname = _wifi_safe_name(f.get("name") or "file")
            try:
                size = max(0, int(f.get("size") or 0))
            except Exception:
                size = 0
            clean.append({"name": fname, "size": size})
        if not clean:
            return None
        who = _cust_safe_person(name) if str(name or "").strip() else "Customer (Wi-Fi)"
        rid = uuid.uuid4().hex[:16]
        req = {"id": rid, "name": who, "files": clean,
               "total": sum(f["size"] for f in clean), "ip": ip,
               "status": "pending", "created": time.time(), "decided": 0}
        self._cust_reqs_prune()
        with self.lock:
            self.cust_reqs[rid] = req
        msg = (f"Customer Wi-Fi Send: {who} wants to send {len(clean)} file(s) "
               f"({self._cust_fmt_size(req['total'])}) - press Accept/Reject in the Wi-Fi Share tab")
        self._say(msg)
        self._log("Customer Wi-Fi Send request: " + msg)
        if self.on_incoming:
            try:
                self.on_incoming()       # pop the Agent up so Accept/Reject is seen at once
            except Exception:
                pass
        if self.on_complete:
            try:
                self.on_complete(msg)    # tray notification too
            except Exception:
                pass
        return {"id": rid, "status": "pending"}

    def cust_request_status(self, rid, ip):
        self._cust_reqs_prune()
        with self.lock:
            r = self.cust_reqs.get(str(rid or ""))
        if not r or r["ip"] != ip:
            return "unknown"
        return r["status"]

    def cust_request_cancel(self, rid, ip):
        self._cust_reqs_prune()
        with self.lock:
            r = self.cust_reqs.get(str(rid or ""))
            if r and r["ip"] == ip and r["status"] == "pending":
                r["status"] = "cancelled"; r["decided"] = time.time()
                who = r["name"]
            else:
                who = ""
        if who:
            self._say(f"Customer Wi-Fi Send: {who} cancelled the request - no files sent.")
        return r["status"] if r else "unknown"

    def cust_decide(self, rid, accept):
        """Owner pressed Accept/Reject in the Wi-Fi Share tab."""
        self._cust_reqs_prune()
        with self.lock:
            r = self.cust_reqs.get(str(rid or ""))
            if r and r["status"] == "pending":
                r["status"] = "accepted" if accept else "rejected"
                r["decided"] = time.time()
                who, status = r["name"], r["status"]
            else:
                who, status = "", ""
        if who:
            self._say(f"Customer Wi-Fi Send: {who} "
                      + ("accepted - files are coming now." if status == "accepted"
                         else "rejected - no files will be sent."))
        return self.state()

    def cust_upload_allowed(self, rid, ip):
        self._cust_reqs_prune()
        with self.lock:
            r = self.cust_reqs.get(str(rid or ""))
        return bool(r and r["status"] == "accepted" and r["ip"] == ip)

    def _cust_pending(self):
        self._cust_reqs_prune()
        now = time.time()
        with self.lock:
            reqs = [dict(r) for r in self.cust_reqs.values() if r["status"] == "pending"]
        reqs.sort(key=lambda r: r["created"])
        return [{"id": r["id"], "name": r["name"], "files": r["files"],
                 "total": r["total"], "ip": r["ip"],
                 "wait_s": int(now - r["created"])} for r in reqs]

    def _cust_watcher(self):
        while True:
            time.sleep(30)
            try:
                self._cust_ip_cached(force=True)   # IP change -> new QR + presence update
            except Exception:
                pass

    def _customer_loop(self):
        wifi = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "DigitalSevaKendra"
            sys_version = ""

            def log_message(self, *a):
                pass

            def _lan_only(self):
                try:
                    a = ipaddress.ip_address(self.client_address[0])
                except Exception:
                    return False
                return a.is_loopback or _is_rfc1918(self.client_address[0])

            def _token_ok(self, qs):
                given = (qs.get("t") or [""])[0]
                return bool(given) and hmac.compare_digest(given, wifi.cust_token)

            def _reply(self, code, body, ctype="text/html; charset=utf-8"):
                data = body.encode("utf-8") if isinstance(body, str) else body
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Content-Security-Policy",
                                     "default-src 'none'; style-src 'unsafe-inline'; "
                                     "script-src 'unsafe-inline'; connect-src 'self'; "
                                     "img-src data:; base-uri 'none'; form-action 'self'")
                    self.end_headers()
                    self.wfile.write(data)
                except Exception:
                    pass
                self.close_connection = True

            def do_GET(self):
                u = urlparse(self.path)
                qs = parse_qs(u.query)
                if not self._lan_only():
                    return self._reply(403, CUSTOMER_DENIED)
                if u.path == "/health":
                    if not self._token_ok(qs):
                        return self._reply(403, '{"ok":false}', "application/json")
                    return self._reply(200, '{"ok":true,"shop":"Digital Seva Kendra"}',
                                       "application/json")
                if u.path == "/request-status":
                    if not self._token_ok(qs):
                        return self._reply(403, '{"ok":false}', "application/json")
                    st = wifi.cust_request_status((qs.get("id") or [""])[0],
                                                  self.client_address[0])
                    return self._reply(200, json.dumps({"ok": True, "status": st}),
                                       "application/json")
                if u.path not in ("/", "/index.html"):
                    return self._reply(404, CUSTOMER_DENIED)   # no directory listing, ever
                if not self._token_ok(qs):
                    return self._reply(403, CUSTOMER_DENIED)
                page = CUSTOMER_PAGE.replace("%%TOKEN%%", json.dumps(wifi.cust_token))
                self._reply(200, page)

            def _read_json(self):
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    length = 0
                if length <= 0 or length > 65536:
                    return None
                try:
                    return json.loads(self.rfile.read(length).decode("utf-8", "replace"))
                except Exception:
                    return None

            def do_POST(self):
                u = urlparse(self.path)
                qs = parse_qs(u.query)
                if u.path not in ("/upload", "/request", "/request-cancel"):
                    return self._reply(404, '{"ok":false}', "application/json")
                if not self._lan_only() or not self._token_ok(qs):
                    return self._reply(403, '{"ok":false,"errors":["QR scan korun / scan the counter QR"]}',
                                       "application/json")
                if u.path == "/request":
                    d = self._read_json() or {}
                    r = wifi.cust_request(d.get("name"), d.get("files"),
                                          self.client_address[0])
                    if not r:
                        return self._reply(400, '{"ok":false,"errors":["no files"]}',
                                           "application/json")
                    return self._reply(200, json.dumps({"ok": True, **r}),
                                       "application/json")
                if u.path == "/request-cancel":
                    d = self._read_json() or {}
                    st = wifi.cust_request_cancel(d.get("id"), self.client_address[0])
                    return self._reply(200, json.dumps({"ok": True, "status": st}),
                                       "application/json")
                # /upload: files move ONLY after the owner pressed Accept (v2.38)
                if not wifi.cust_upload_allowed((qs.get("r") or [""])[0],
                                                self.client_address[0]):
                    return self._reply(403, json.dumps(
                        {"ok": False, "errors": ["counter permission needed - tap Send "
                         "and wait for Accept / counter-e Accept korte bolun"]}),
                        "application/json")
                ctype = self.headers.get("Content-Type") or ""
                m = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", ctype)
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    length = 0
                if "multipart/form-data" not in ctype or not m or length <= 0:
                    return self._reply(400, '{"ok":false,"errors":["bad upload"]}',
                                       "application/json")
                boundary = (m.group(1) or m.group(2)).strip().encode()
                try:
                    result = wifi._cust_receive(self.rfile, boundary, length,
                                                self.client_address[0])
                except Exception as e:
                    wifi._log(f"Customer Wi-Fi Send: upload error from "
                              f"{self.client_address[0]}: {e}")
                    return self._reply(400, json.dumps(
                        {"ok": False, "errors": ["upload failed - abar chesta korun / try again"]}),
                        "application/json")
                code = 200 if result["files"] else 400
                self._reply(code, json.dumps(result, ensure_ascii=False),
                            "application/json; charset=utf-8")

            # everything else: plain 404, nothing is listed or served
            def _no(self):
                self._reply(404, CUSTOMER_DENIED)
            do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _no

        srv = None
        for port in range(CUST_PORT, CUST_PORT + 10):
            try:
                srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
                self.cust_port = port
                break
            except OSError:
                continue
        if srv is None:
            self.cust_error = (f"Customer Wi-Fi Send could not start "
                               f"(ports {CUST_PORT}-{CUST_PORT + 9} busy)")
            self._log(self.cust_error)
            return
        srv.daemon_threads = True
        # clear stale half-uploads from an earlier crash (only our own .incoming-*)
        try:
            base = _cust_customer_dir()
            if os.path.isdir(base):
                for n in os.listdir(base):
                    p = os.path.join(base, n)
                    if n.startswith(".incoming-") and os.path.isdir(p) \
                            and time.time() - os.path.getmtime(p) > 86400:
                        shutil.rmtree(p, ignore_errors=True)
        except Exception:
            pass
        self._cust_ip_cached(force=True)
        self._cust_url_changed()
        srv.serve_forever()

    def _cust_receive(self, rfile, boundary, length, client_ip):
        """One multipart request -> files in Customer\\<name-date>\\. Streamed,
        no size limit (streamed), sanitised names, executables refused."""
        fields, saved, errors = {}, [], []
        incoming = os.path.join(_cust_customer_dir(),
                                ".incoming-" + uuid.uuid4().hex[:12])
        os.makedirs(incoming, exist_ok=True)
        stream = _MultipartStream(rfile, length)
        marker = b"\r\n--" + boundary
        shown = False
        try:
            stream.read_until(b"--" + boundary, limit=65536)   # preamble
            tail = stream.read_exact(2)
            n_files = 0
            while tail == b"\r\n":
                head = stream.read_until(b"\r\n\r\n", limit=65536).decode("utf-8", "replace")
                disp = ""
                for line in head.split("\r\n"):
                    if line.lower().startswith("content-disposition:"):
                        disp = line.split(":", 1)[1]
                params = {}
                for k, v in re.findall(r';\s*([A-Za-z0-9_-]+)(?:\*)?="([^"]*)"', disp):
                    params[k.lower()] = v
                star = re.search(r";\s*filename\*=UTF-8''([^;]+)", disp, re.I)
                if star:
                    params["filename"] = unquote(star.group(1).strip())
                fname_raw = params.get("filename")
                if fname_raw is None:                            # plain form field
                    val = stream.read_until(marker, limit=8192)
                    fields[params.get("name", "")] = val.decode("utf-8", "replace").strip()
                    tail = stream.read_exact(2)
                    continue
                # ---- one file part ----
                n_files += 1
                fname = _wifi_safe_name(fname_raw)
                ext = fname.rpartition(".")[2].lower() if "." in fname else ""
                who = _cust_safe_person(fields.get("name")) if fields.get("name") \
                    else "Customer (Wi-Fi)"
                expected = 0
                try:
                    expected = int(fields.pop("file_size", 0) or 0)
                except Exception:
                    expected = 0
                if expected < 0:
                    expected = 0          # progress display only - no size limit
                refuse = ""
                if not fname_raw.strip():
                    refuse = "empty"
                elif n_files > CUST_MAX_FILES:
                    refuse = f"{fname}: too many files (max {CUST_MAX_FILES})"
                elif ext in CUST_BLOCKED_EXT:
                    refuse = f"{fname}: ei dhoroner file neoya hoy na / this file type is not accepted"
                key = "cust-" + uuid.uuid4().hex[:12]
                if not refuse:
                    if not shown:
                        shown = True
                        if self.on_incoming:
                            try:
                                self.on_incoming()   # pop the Agent up: progress/Complete seen
                            except Exception:
                                pass
                    self._set_recv_item(key, file=fname, size=expected, received=0,
                                        percent=0, status="receiving", **{"from": who})
                    self._set_recv(active=True, file=fname, received=0, size=expected,
                                   percent=0, done=False, status="receiving", saved="",
                                   msg=f"Receiving {fname} from {who} (customer Wi-Fi)…",
                                   **{"from": who})
                    self._log(f"Customer Wi-Fi Send: receiving {fname} from {who} ({client_ip})")
                tmp = os.path.join(incoming, uuid.uuid4().hex[:10] + ".part")
                got = [0]
                out = None if refuse else open(tmp, "wb")
                last_push = [0.0]

                def sink(chunk, out=out, got=got, key=key, fname=fname,
                         expected=expected, who=who, last_push=last_push):
                    got[0] += len(chunk)
                    if out is not None:
                        out.write(chunk)   # streamed to disk - unlimited size
                    now = time.time()
                    if out is not None and now - last_push[0] > 0.4:
                        last_push[0] = now
                        self._set_recv_item(key, received=got[0], size=expected)
                        self._set_recv(received=got[0], size=expected)

                try:
                    stream.read_until(marker, sink=sink)
                finally:
                    if out is not None:
                        out.flush()
                        try:
                            os.fsync(out.fileno())
                        except Exception:
                            pass
                        out.close()
                tail = stream.read_exact(2)
                if refuse:
                    if refuse != "empty":
                        errors.append(refuse)
                    continue
                if got[0] == 0:
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    self._set_recv_item(key, status="failed", percent=0)
                    errors.append(f"{fname}: khali file / empty file")
                    continue
                saved.append({"tmp": tmp, "name": fname, "size": got[0], "key": key})
                self._set_recv_item(key, file=fname, received=got[0], size=got[0],
                                    percent=100, status="complete")
            # ---- move the batch into Customer\<name-date>\ ----
            who = _cust_safe_person(fields.get("name"))
            folder_name = ""
            out_files = []
            if saved:
                stamp = time.strftime("%Y-%m-%d_%H%M%S")
                folder_name = f"{who}-{stamp}"
                folder = os.path.join(_cust_customer_dir(), folder_name)
                n = 1
                while os.path.exists(folder):
                    n += 1
                    folder_name = f"{who}-{stamp} ({n})"
                    folder = os.path.join(_cust_customer_dir(), folder_name)
                os.makedirs(folder)
                for it in saved:
                    final = _wifi_dedupe_path(folder, it["name"])
                    os.replace(it["tmp"], final)
                    it["saved"] = final
                    out_files.append({"name": os.path.basename(final), "size": it["size"]})
                    self._set_recv_item(it["key"], file=os.path.basename(final),
                                        received=it["size"], size=it["size"], percent=100,
                                        status="complete", saved=final, **{"from": who})
                self.cust_last_folder = folder
                last = saved[-1]
                self._set_recv(active=False, file=os.path.basename(last["saved"]),
                               received=last["size"], size=last["size"], percent=100,
                               done=True, status="complete", saved=last["saved"],
                               msg=f"✅ Complete — Received {len(saved)} file(s) from {who} (100%)",
                               **{"from": who})
                self._complete(f"✅ Complete — Customer {who} sent {len(saved)} file(s) "
                               f"by Wi-Fi (100%) - saved in Downloads\\RajeshShare\\Customer\\{folder_name}")
            else:
                self._set_recv(active=False)
            return {"ok": bool(out_files), "files": out_files, "errors": errors,
                    "folder": folder_name}
        finally:
            shutil.rmtree(incoming, ignore_errors=True)

    # ---------- sender ----------
    def send(self, ip, port=WIFI_TCP_PORT):
        ip = str(ip or "").strip()
        try:
            port = int(port or WIFI_TCP_PORT)
        except Exception:
            port = WIFI_TCP_PORT
        with self.lock:
            if self.send_state["active"]:
                return {"ok": False, "msg": "A send is already running."}
            files = [x for x in self.picked if os.path.isfile(x)]
            if not ip:
                return {"ok": False, "msg": "Choose a device first."}
            if not files:
                return {"ok": False, "msg": "Choose file(s) first."}
            self.send_state.update({"active": True, "msg": "Starting…", "percent": 0, "done": False, "status": "sending"})
        threading.Thread(target=self._send_batch, args=(ip, port, files), daemon=True).start()
        return {"ok": True}

    def _set_send(self, **kw):
        with self.lock:
            self.send_state.update(kw)
            st = self.send_state
            if st.get("size"):
                st["percent"] = max(0, min(100, int(st.get("sent", 0) * 100 / st["size"])))

    def _set_send_item(self, idx, **kw):
        with self.lock:
            if 0 <= idx < len(self.send_queue):
                it = self.send_queue[idx]
                it.update(kw)
                if it.get("size"):
                    it["percent"] = max(0, min(100, int(it.get("sent", 0) * 100 / it["size"])))
                if it.get("status") == "complete":
                    it["percent"] = 100
                    it["sent"] = it.get("size", it.get("sent", 0))

    def _set_recv_item(self, key, **kw):
        with self.lock:
            it = next((x for x in self.recv_queue if x["key"] == key), None)
            if it is None:
                it = {"key": key, "file": "", "from": "", "size": 0, "received": 0,
                      "percent": 0, "status": "queued", "saved": ""}
                self.recv_queue.append(it)
                # keep the queue readable: drop oldest finished rows beyond 30
                while len(self.recv_queue) > 30:
                    old = next((x for x in self.recv_queue
                                if x["status"] in ("complete", "failed", "paused")), None)
                    if old is None:
                        break
                    self.recv_queue.remove(old)
            it.update(kw)
            if it.get("size"):
                it["percent"] = max(0, min(100, int(it.get("received", 0) * 100 / it["size"])))
            if it.get("status") == "complete":
                it["percent"] = 100
                it["received"] = it.get("size", it.get("received", 0))

    def _send_batch(self, ip, port, files):
        total = sum(os.path.getsize(f) for f in files)
        done_bytes = 0
        ok_count = 0
        with self.lock:              # multiple files: whole queue visible from the start
            self.send_queue = [{"file": os.path.basename(f), "size": os.path.getsize(f),
                                "sent": 0, "percent": 0, "status": "queued"} for f in files]
        try:
            for idx, path in enumerate(files):
                size = os.path.getsize(path)
                name = os.path.basename(path)
                code = f"{random.randint(0, 9999):04d}"
                self._set_send(file=name, index=idx + 1, total_files=len(files), code=code,
                               size=size, sent=0, percent=0, attempt=0, done=False, status="sending",
                               msg=f"Sending {idx + 1} of {len(files)}: {name}…")
                self._set_send_item(idx, status="sending", sent=0, percent=0)
                try:
                    sha = _sha256_of(path)
                except Exception as e:
                    self._set_send_item(idx, status="failed")
                    self._say(f"Could not read {name}: {e}")
                    continue
                result = "retry"
                for attempt in range(6):          # first try + up to 5 auto-retries
                    self._set_send(attempt=attempt,
                                   msg=(f"Sending {name}…" if attempt == 0
                                        else f"Connection dropped - retry {attempt}/5, resuming {name}…"))
                    result, detail = self._send_once(ip, port, path, name, size, code, sha, done_bytes, total, idx)
                    if result in ("done", "rejected"):
                        break
                    if attempt < 5:
                        wait = min(2 ** attempt, 15)
                        self._log(f"Wi-Fi Share: {name} attempt {attempt + 1} failed ({detail}); retrying in {wait}s")
                        time.sleep(wait)
                if result == "done":
                    ok_count += 1
                    done_bytes += size
                    self._set_send_item(idx, status="complete", sent=size, percent=100)
                    self._set_send(sent=size, size=size, percent=100,
                                   msg=f"✅ Complete — {name} sent (100%)")
                    self._say(f"✅ Complete — Sent {name} to {ip} (100%)")
                elif result == "rejected":
                    self._set_send_item(idx, status="rejected")
                    self._set_send(done=False, status="rejected", msg=f"{ip} rejected {name}.")
                    self._say(f"{ip} rejected {name}.")
                    break
                else:
                    self._set_send_item(idx, status="paused")
                    self._set_send(done=False, status="paused",
                                   msg=f"{name} paused - it will resume from where it stopped next time.")
                    self._say(f"Could not send {name} after 5 retries - it will resume from where it stopped next time.")
                    break
            if ok_count == len(files):
                self._set_send(file="", sent=total, size=total, percent=100, done=True, status="complete",
                               msg=f"✅ Complete — All {len(files)} file(s) sent (100%)")
                self._complete(f"✅ Complete — All {len(files)} file(s) sent to {ip} (100%)")
            with self.lock:
                if ok_count:
                    self.picked = []
        finally:
            self._set_send(active=False)

    def _send_once(self, ip, port, path, name, size, code, sha, done_bytes, total, idx=0):
        try:
            sock = socket.create_connection((ip, port), timeout=10)
        except Exception as e:
            return "retry", f"connect: {e}"
        try:
            sock.settimeout(120)                  # auto-accept receiver replies at once; old receivers may ask first
            header = {"app": WIFI_APP, "name": self.name, "file": name, "size": size,
                      "code": code, "sha256": sha}
            sock.sendall((json.dumps(header) + "\n").encode("utf-8"))
            f = sock.makefile("rb")
            line = f.readline(4096).decode("utf-8", "replace").strip()
            if line == "NO":
                return "rejected", "rejected"
            m = re.match(r"OK(?:\s+(\d+))?$", line)
            if not m:
                return "retry", f"unexpected reply {line!r}"
            offset = int(m.group(1) or 0)
            if offset < 0 or offset > size:
                return "retry", f"bad offset {offset}"
            if offset:
                self._log(f"Wi-Fi Share: resuming {name} from {offset} of {size} bytes")
            sock.settimeout(30)
            sent = offset
            self._set_send(sent=sent, size=size)
            self._set_send_item(idx, sent=sent, size=size, status="sending")
            with open(path, "rb") as src:
                src.seek(offset)
                while sent < size:
                    chunk = src.read(min(WIFI_CHUNK, size - sent))
                    if not chunk:
                        return "retry", "file shrank while sending"
                    sock.sendall(chunk)
                    sent += len(chunk)
                    self._set_send(sent=sent, size=size)
                    self._set_send_item(idx, sent=sent, size=size)
            sock.settimeout(180)                  # receiver hashes the whole file before DONE
            line = f.readline(4096).decode("utf-8", "replace").strip()
            if line == "DONE":
                return "done", ""
            return "retry", f"no DONE (got {line!r})"   # BAD / dropped: resume/retry, never silent success
        except Exception as e:
            return "retry", str(e)
        finally:
            try:
                sock.close()
            except Exception:
                pass

    # ---------- receiver ----------
    def _tcp_loop(self):
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("", WIFI_TCP_PORT))
            srv.listen(8)
            self.listening = True
            self._log(f"Wi-Fi Share: ready as '{self.name}' - received files go to {_wifi_save_dir()}")
        except Exception as e:
            self.error = f"Wi-Fi Share could not listen on TCP {WIFI_TCP_PORT}: {e}"
            self._log(self.error)
            return
        while True:
            try:
                conn, addr = srv.accept()
            except Exception:
                time.sleep(1)
                continue
            threading.Thread(target=self._handle_conn, args=(conn, addr), daemon=True).start()

    def _set_recv(self, **kw):
        with self.lock:
            self.recv_state.update(kw)
            st = self.recv_state
            if st.get("size"):
                st["percent"] = max(0, min(100, int(st.get("received", 0) * 100 / st["size"])))

    def _handle_conn(self, conn, addr):
        ip = addr[0]
        key = ""
        fname = ""
        held = None                  # per-file lock, released in finally
        try:
            conn.settimeout(30)
            f = conn.makefile("rb")
            line = f.readline(65536)
            if not line:
                return
            try:
                h = json.loads(line.decode("utf-8", "replace"))
            except Exception:
                return
            if not isinstance(h, dict) or h.get("app") != WIFI_APP:
                return
            sender = str(h.get("name") or "Device")[:60]
            fname = _wifi_safe_name(h.get("file"))
            try:
                size = int(h.get("size"))
            except Exception:
                return
            if size < 0:
                return
            code = str(h.get("code") or "")[:8]
            sha = str(h.get("sha256") or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                sha = ""
            key = sha or hashlib.sha256(f"{ip}|{fname}|{size}".encode()).hexdigest()
            # v2.35 AUTO-ACCEPT (direct send): no Accept/Reject confirmation -
            # the file starts arriving at once and queues with any others.
            self._set_recv_item(key, file=fname, size=size, status="queued",
                                **{"from": sender})
            self._log(f"Wi-Fi Share: auto-accepting {fname} ({size} bytes) from {sender} ({ip})")
            if self.on_incoming:
                try:
                    self.on_incoming()   # show the window so progress / Complete is seen
                except Exception:
                    pass
            with self.lock:
                held = self._recv_locks.setdefault(key, threading.Lock())
            held.acquire()               # same file twice = queued, never written at once
            self._set_recv_item(key, file=fname, size=size, status="receiving",
                                **{"from": sender})
            save_dir = _wifi_save_dir()
            part_dir = os.path.join(save_dir, ".parts")
            os.makedirs(part_dir, exist_ok=True)
            part = os.path.join(part_dir, key + ".part")
            meta = part + ".json"
            try:
                with open(meta, "w", encoding="utf-8") as mf:
                    json.dump({"file": fname, "size": size, "sha256": sha, "from": sender}, mf)
            except Exception:
                pass
            offset = os.path.getsize(part) if os.path.exists(part) else 0
            if offset > size:
                offset = 0
                with open(part, "wb"):
                    pass
            if offset:
                self._log(f"Wi-Fi Share: resuming {fname} from {offset} of {size} bytes")
            conn.sendall(f"OK {offset}\n".encode())
            self._set_recv(active=True, file=fname, **{"from": sender}, received=offset,
                           size=size, percent=(int(offset * 100 / size) if size else 100),
                           done=False, status="receiving", saved="",
                           msg=f"Receiving {fname} from {sender}…")
            self._set_recv_item(key, received=offset, size=size, status="receiving")
            received = offset
            conn.settimeout(60)
            with open(part, "ab") as out:
                while received < size:
                    chunk = f.read(min(WIFI_CHUNK, size - received))
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
                    self._set_recv(received=received, size=size)
                    self._set_recv_item(key, received=received, size=size)
                out.flush()
                try:
                    os.fsync(out.fileno())
                except Exception:
                    pass
            if received < size:
                self._set_recv_item(key, received=received, size=size, status="paused")
                self._set_recv(active=False, done=False, status="paused",
                               msg=f"{fname} paused at {received} of {size} bytes - will resume automatically.")
                self._log(f"Wi-Fi Share: {fname} interrupted at {received}/{size} bytes - .part kept for resume")
                return
            if sha and _sha256_of(part) != sha:
                with open(part, "wb"):
                    pass                     # corrupt copy: start clean, sender retries - never silent success
                self._set_recv_item(key, received=0, percent=0, status="failed")
                self._set_recv(active=False, received=0, percent=0, done=False, status="failed",
                               msg=f"{fname} failed checksum - asking sender to retry.")
                self._log(f"Wi-Fi Share: checksum mismatch for {fname} - cleared .part, sender will retry")
                try:
                    conn.sendall(b"BAD\n")
                except Exception:
                    pass
                return
            final = _wifi_dedupe_path(save_dir, fname)
            os.replace(part, final)
            try:
                os.remove(meta)
            except Exception:
                pass
            self._set_recv_item(key, file=os.path.basename(final), received=size, size=size,
                                percent=100, status="complete", saved=final)
            self._set_recv(active=False, received=size, size=size, percent=100,
                           done=True, status="complete", saved=final,
                           msg=f"✅ Complete — Received {os.path.basename(final)} (100%)")
            self._complete(f"✅ Complete — Received {os.path.basename(final)} from {sender} (100%) - saved in Downloads\\RajeshShare")
            try:
                conn.sendall(b"DONE\n")
            except Exception:
                pass
        except Exception as e:
            self._log(f"Wi-Fi Share: receive error from {ip}: {e}")
            if key:
                self._set_recv_item(key, status="paused")
            self._set_recv(active=False)
        finally:
            if held is not None:
                try:
                    held.release()
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass



# ------------------------------------------------------------------ Cyber Tools (v2.42)
# The offline counter tools (20 + v2.63 additions) inside the Windows Agent (owner order
# 2026-12-22, modelled on a competitor's offline toolkit; rajeshshop.in
# branding and code, nothing of theirs copied). Everything lives in this one
# file on purpose: the in-app updater replaces WindowsAgent.exe + the known
# JS files only, so a separate module would never reach the shop PC.
# FAST / NO PC LAG rules: nothing here runs at startup or in the background;
# heavy libraries (PyMuPDF, Pillow, rembg) import lazily inside the tool that
# needs them; every job runs on its own thread so the live queue, WhatsApp
# bot and printing never wait for a tool; previews are downscaled; closing
# the Cyber Tools tab stops its polling. Customer files are read from where
# the owner picked them and results are written only to the output folder.
import gc as _gc

CYBER_TOOLS = [
    ("print", "Print", "B&W / Colour / Duplex"),
    ("scan", "Scan", "Any scanner, multi-page PDF"),
    ("pvc", "PVC Tool", "Auto-crop ID cards for PVC"),
    ("autoid", "Auto ID Card", "Front + back on A4"),
    ("esign", "E Sign", "Verify signed PDFs"),
    ("autocrop", "Auto Crop", "Photos to clean PDF"),
    ("portalpdf", "Portal PDF — Under 500 KB", "One PDF under the limit"),
    ("pdfeditor", "PDF Editor", "Click text & change it"),
    ("screenshot", "Edit Screenshot", "Change words in a picture"),
    ("photoprint", "Photo Print", "Passport sheets, AI background"),
    ("photosign", "Photo & Sign", "Exact pixel & KB"),
    ("pan", "PAN Tool", "Photo, sign & form"),
    ("merge", "Merge Tool", "Anything to one PDF"),
    ("compress", "Compress", "PDF & image to a size"),
    ("convert", "Convert", "JPG · PNG · PDF · Word · Excel"),
    ("miniprint", "Mini Print", "2–16 pages per sheet"),
    ("qr", "QR Generator", "PNG · JPG · SVG"),
    ("resume", "Resume Maker", "Templates, PDF + Word"),
    ("bill", "Bill Maker", "Invoices with UPI QR"),
    ("record", "Screen Recording", "Hide private areas"),
    ("pdfsplit", "Split PDF", "Extract pages / one PDF per page"),
    ("pdfrotate", "Rotate PDF", "Fix sideways pages"),
    ("pdflock", "Lock / Unlock PDF", "Password protect or remove"),
    ("watermark", "Watermark", "Name / COPY text on PDF"),
    ("joiner", "Photo + Sign Joiner", "Photo and signature in one image"),
    ("visiting", "Visiting Card", "10 cards on one A4 sheet"),
]
CYBER_TOOL_IDS = {t[0] for t in CYBER_TOOLS}
CARD_W_MM, CARD_H_MM = 85.6, 53.98          # CR80 card, same as the website cards tool
A4_PT = (595.28, 841.89)


def _cy_fitz():
    try:
        import pymupdf
        return pymupdf
    except Exception:
        import fitz
        return fitz


# ---- v2.84 fast/light PDF engine: pikepdf (MPL-2.0, wraps qpdf) ----
# Lossless merge/split/rotate/lock/unlock/repair + stream recompression
# for the EXISTING Cyber Tools only (tool list unchanged). Lazy import;
# every caller falls back to the proven PyMuPDF path if pikepdf is
# missing or fails, so a build without it still works exactly as before.
_PIKE = {"mod": None, "tried": False}


def _cy_pike():
    if not _PIKE["tried"]:
        _PIKE["tried"] = True
        try:
            import pikepdf
            _PIKE["mod"] = pikepdf
        except Exception:
            _PIKE["mod"] = None
    return _PIKE["mod"]


def _pike_open(path, password=""):
    """pikepdf.Pdf or raise RuntimeError with the same friendly wording
    as _cy_open_pdf. qpdf repairs many damaged PDFs PyMuPDF refuses."""
    pikepdf = _cy_pike()
    if pikepdf is None:
        raise RuntimeError("pikepdf not available")
    try:
        pdf = pikepdf.open(path, password=password or "")
    except Exception as e:
        if "password" in str(e).lower() or "encrypt" in str(e).lower():
            raise RuntimeError("This PDF is password protected — type its password in the tool and try again.")
        raise
    if len(pdf.pages) == 0:
        pdf.close()
        raise RuntimeError("This PDF has no pages.")
    return pdf


def _pike_save(pdf, out, encryption=None):
    """Lossless save: object streams + stream recompression (text,
    fonts, links and bookmarks stay exactly as they were)."""
    kw = {"compress_streams": True, "recompress_flate": True}
    try:
        kw["object_stream_mode"] = _cy_pike().ObjectStreamMode.generate
    except Exception:
        pass
    if encryption is not None:
        kw["encryption"] = encryption
    pdf.save(out, **kw)
    return os.path.getsize(out)


def _pike_squeeze(data):
    """bytes -> smallest lossless rewrite of the same PDF, or None.
    Never used on signed PDFs (rewriting would break the signature)."""
    pikepdf = _cy_pike()
    if pikepdf is None or not data:
        return None
    try:
        import io as _io
        with pikepdf.open(_io.BytesIO(data)) as pdf:
            buf = _io.BytesIO()
            kw = {"compress_streams": True, "recompress_flate": True}
            try:
                kw["object_stream_mode"] = pikepdf.ObjectStreamMode.generate
            except Exception:
                pass
            pdf.save(buf, **kw)
            out = buf.getvalue()
        return out if 0 < len(out) < len(data) else None
    except Exception:
        return None


def _cy_outdir():
    base = os.path.join(os.path.expanduser("~"), "Downloads", "RajeshCyberTools",
                        time.strftime("%Y-%m-%d"))
    try:
        os.makedirs(base, exist_ok=True)
        return base
    except OSError:
        base = os.path.join(CONFIG_DIR, "CyberTools", time.strftime("%Y-%m-%d"))
        os.makedirs(base, exist_ok=True)
        return base


def _cy_unique(folder, name):
    stem, dot, extn = name.rpartition(".")
    if not dot:
        stem, extn = name, ""
    cand, n = os.path.join(folder, name), 2
    while os.path.exists(cand):
        cand = os.path.join(folder, f"{stem} ({n}).{extn}" if extn else f"{stem} ({n})")
        n += 1
    return cand


def _cy_settings_path():
    return os.path.join(CONFIG_DIR, "cyber-tools.json")


_CY_SET_LOCK = threading.Lock()


def _cy_settings():
    try:
        with open(_cy_settings_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _cy_settings_save(d):
    with _CY_SET_LOCK:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = _cy_settings_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _cy_settings_path())


def _cy_preview_uri(img, max_px=920):
    """PIL image -> small JPEG data URI for the tool preview (never full size)."""
    from PIL import Image
    im = img.convert("RGB")
    if max(im.size) > max_px:
        im.thumbnail((max_px, max_px), Image.LANCZOS)
    import io as _io
    buf = _io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _cy_pdf_preview(doc, page=0, max_px=920):
    from PIL import Image
    pg = doc[max(0, min(page, len(doc) - 1))]
    zoom = max_px / max(pg.rect.width, pg.rect.height)
    pix = pg.get_pixmap(matrix=_cy_fitz().Matrix(zoom, zoom), alpha=False)
    return _cy_preview_uri(Image.frombytes("RGB", (pix.width, pix.height), pix.samples), max_px)


def _cy_is_pdf(path):
    try:
        with open(path, "rb") as f:
            return f.read(5).startswith(b"%PDF")
    except OSError:
        return False


def _cy_open_pdf(path, password=""):
    fitz = _cy_fitz()
    doc = fitz.open(path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise RuntimeError("This PDF is password protected — type its password in the tool and try again.")
    if len(doc) == 0:
        doc.close()
        raise RuntimeError("This PDF has no pages.")
    return doc


def _cy_image_page(doc, img, fit="a4"):
    """Add one PIL image as a page. fit='a4' whole image on A4 (landscape if
    wide); fit='exact' page exactly the image size at 200 dpi."""
    import io as _io
    fitz = _cy_fitz()
    buf = _io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    if fit == "exact":
        w, h = img.width * 72 / 200, img.height * 72 / 200
        page = doc.new_page(width=w, height=h)
        page.insert_image(page.rect, stream=buf.getvalue())
        return page
    pw, ph = A4_PT
    if img.width > img.height:
        pw, ph = ph, pw
    page = doc.new_page(width=pw, height=ph)
    margin = 28
    box = fitz.Rect(margin, margin, pw - margin, ph - margin)
    scale = min(box.width / img.width, box.height / img.height)
    w, h = img.width * scale, img.height * scale
    x, y = (pw - w) / 2, (ph - h) / 2
    page.insert_image(fitz.Rect(x, y, x + w, y + h), stream=buf.getvalue())
    return page


# ---- Office files without Office: docx/xlsx are zip+XML, read/write directly
def _cy_docx_paragraphs(path):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras = []
    for p in root.iter("{%s}p" % ns["w"]):
        text = "".join(t.text or "" for t in p.iter("{%s}t" % ns["w"]))
        paras.append(text)
    return paras


def _cy_xlsx_rows(path):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.iter("{%s}si" % ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns)))
        sheet = next((n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)), None)
        if not sheet:
            raise RuntimeError("No sheet found in this Excel file.")
        root = ET.fromstring(z.read(sheet))
    rows = []
    for r in root.iter("{%s}row" % ns):
        cells = []
        for c in r.iter("{%s}c" % ns):
            v = c.find("{%s}v" % ns)
            isv = c.find("{%s}is/{%s}t" % (ns, ns))
            val = "" if v is None else (v.text or "")
            if c.get("t") == "s" and val.isdigit() and int(val) < len(shared):
                val = shared[int(val)]
            elif isv is not None:
                val = isv.text or ""
            cells.append(val)
        rows.append(cells)
    return rows


def _cy_write_docx(path, blocks):
    """blocks: list of (text, style) style in title|head|normal|small. Minimal
    valid .docx Word/LibreOffice open cleanly."""
    import zipfile
    from xml.sax.saxutils import escape
    sizes = {"title": 40, "head": 26, "normal": 22, "small": 19}
    paras = []
    for text, style in blocks:
        bold = "<w:b/>" if style in ("title", "head") else ""
        color = '<w:color w:val="C2410C"/>' if style == "head" else ""
        runs = []
        for i, line in enumerate(str(text).split("\n")):
            if i:
                runs.append("<w:r><w:br/></w:r>")
            runs.append(f'<w:r><w:rPr>{bold}{color}<w:sz w:val="{sizes.get(style, 22)}"/></w:rPr>'
                        f'<w:t xml:space="preserve">{escape(line)}</w:t></w:r>')
        paras.append("<w:p>" + "".join(runs) + "</w:p>")
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body>" + "".join(paras) +
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
                "</w:body></w:document>")
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)


def _cy_write_xlsx(path, rows):
    import zipfile
    from xml.sax.saxutils import escape

    def col(n):
        s = ""
        n += 1
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s

    sheet_rows = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, val in enumerate(row):
            ref = f"{col(ci)}{ri}"
            try:
                num = float(str(val).replace(",", ""))
                cells.append(f'<c r="{ref}"><v>{num:g}</v></c>')
            except (TypeError, ValueError):
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(val))}</t></is></c>')
        sheet_rows.append(f'<row r="{ri}">' + "".join(cells) + "</row>")
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             "<sheetData>" + "".join(sheet_rows) + "</sheetData></worksheet>")
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


_CY_FONT_CANDS = [r"C:\Windows\Fonts\Nirmala.ttf", r"C:\Windows\Fonts\nirmala.ttf",
                  r"C:\Windows\Fonts\Nirmala.ttc", r"C:\Windows\Fonts\NirmalaUI.ttf",
                  r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                  "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
                  "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"]


def _cy_font_covers(path, chars):
    """True only if the font really has glyphs for every char (no tofu boxes).
    A Bengali-only font must never be picked for English text, and vice versa."""
    try:
        f = _cy_fitz().Font(fontfile=path)
        return all(f.has_glyph(ord(c)) for c in chars)
    except Exception:
        return False


def _cy_font():
    """Best Unicode TTF on this PC: Latin + Bengali + rupee first (Nirmala on
    Windows), else any font covering Latin, else None -> built-in Helvetica.
    Glyph-checked, cached; searched once per process. (v2.43)"""
    if getattr(_cy_font, "_v", "x") != "x":
        return _cy_font._v
    found = [c for c in _CY_FONT_CANDS if os.path.exists(c)]
    pick = next((c for c in found if _cy_font_covers(c, "Aa09\u0985\u20b9")), None)
    if pick is None:
        pick = next((c for c in found if _cy_font_covers(c, "Aa09")), None)
    _cy_font._v = pick
    return pick


def _cy_font_for(text):
    """Font file covering every character of text, else the main font/None."""
    main = _cy_font()
    chars = {c for c in str(text) if not c.isspace()}
    if not chars:
        return main
    if main and _cy_font_covers(main, chars):
        return main
    for c in _CY_FONT_CANDS:
        if os.path.exists(c) and _cy_font_covers(c, chars):
            return c
    return main


def _cy_insert_text(page, x, y, text, size, color, bold=False):
    """Insert one line, switching fonts per script run so mixed English /
    Bengali / Hindi / rupee text never renders as boxes. (v2.43)"""
    fitz = _cy_fitz()
    runs, cur, cur_key = [], "", None
    for ch in str(text):
        key = "indic" if "\u0900" <= ch <= "\u09ff" else "main"
        if cur and key != cur_key:
            runs.append((cur_key, cur)); cur = ""
        cur_key, cur = key, cur + ch
    if cur:
        runs.append((cur_key, cur))
    cx = x
    for _key, run in runs:
        fontfile = _cy_font_for(run)
        # unique alias per font file: reusing one alias makes PyMuPDF render
        # later runs with the first embedded font (tofu for the other script)
        alias = "cy" + hashlib.md5((fontfile or "").encode()).hexdigest()[:8]
        kw = {"fontfile": fontfile, "fontname": alias} if fontfile else \
             {"fontname": "hebo" if bold else "helv"}
        page.insert_text((cx, y), run, fontsize=size, color=color, **kw)
        try:
            cx += fitz.Font(fontfile=fontfile).text_length(run, size) if fontfile else \
                fitz.get_text_length(run, fontname="hebo" if bold else "helv", fontsize=size)
        except Exception:
            cx += fitz.get_text_length(run, fontname="helv", fontsize=size)


def _cy_text_pdf(blocks, title=""):
    """blocks (text, style) -> fitz doc, A4, wrapped, paginated."""
    fitz = _cy_fitz()
    doc = fitz.open()
    styles = {"title": (20, (0.09, 0.08, 0.07)), "head": (13, (0.76, 0.25, 0.05)),
              "normal": (11, (0.12, 0.11, 0.10)), "small": (9.5, (0.35, 0.32, 0.29))}
    page = doc.new_page(width=A4_PT[0], height=A4_PT[1])
    y = 56
    for text, style in blocks:
        size, color = styles.get(style, styles["normal"])
        for para in str(text).split("\n"):
            if not para.strip():
                y += size * 0.7
                continue
            # wrap by measuring with the real font metrics
            words, line = para.split(), ""
            lines = []
            for w in words:
                trial = (line + " " + w).strip()
                width = fitz.get_text_length(trial, fontname="helv", fontsize=size)
                if width > A4_PT[0] - 112 and line:
                    lines.append(line)
                    line = w
                else:
                    line = trial
            if line:
                lines.append(line)
            for ln in lines:
                if y > A4_PT[1] - 56:
                    page = doc.new_page(width=A4_PT[0], height=A4_PT[1])
                    y = 56
                _cy_insert_text(page, 56, y, ln, size, color, style in ("title", "head"))
                y += size * 1.45
        y += 4 if style != "head" else 2
    if title:
        doc.set_metadata({"title": title})
    return doc


def _cy_office_to_pdf(path, log):
    """Old .doc/.xls/.ppt (and anything LibreOffice handles) -> temp PDF path.
    Clear error when neither LibreOffice nor a converter is present."""
    soffice = shutil.which("soffice") or next(
        (p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe") if os.path.exists(p)), None)
    if not soffice:
        raise RuntimeError("This old Office file needs LibreOffice (free) on this PC to convert. "
                           "Install LibreOffice once, or save the file as .docx/.xlsx/.pdf and try again.")
    out = tempfile.mkdtemp(prefix="cyconv_")
    r = subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", out, path],
                       capture_output=True, text=True, timeout=180, creationflags=CNW)
    pdf = os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ".pdf")
    if r.returncode != 0 or not os.path.exists(pdf):
        shutil.rmtree(out, ignore_errors=True)
        raise RuntimeError("LibreOffice could not convert this file: " + (r.stderr or r.stdout or "")[:140])
    log(f"Cyber Tools: converted {os.path.basename(path)} with LibreOffice")
    return pdf


def _cy_any_to_doc(paths, password, log, progress=None):
    """Any mix of PDF / photo / Word / Excel / text -> one fitz doc (A4 pages
    for photos and text). The one proven path Merge, Portal PDF, Mini Print
    and Convert all share."""
    fitz = _cy_fitz()
    doc = fitz.open()
    for i, path in enumerate(paths):
        if progress:
            progress(i, len(paths), os.path.basename(path))
        x = ext(path)
        if _cy_is_pdf(path):
            src = _cy_open_pdf(path, password)
            doc.insert_pdf(src)
            src.close()
        elif x in IMG or sniff_image(path):
            _cy_image_page(doc, load_print_image(path))
        elif x == "docx":
            blocks = [(p, "normal") for p in _cy_docx_paragraphs(path)]
            tmp = _cy_text_pdf(blocks or [("", "normal")])
            doc.insert_pdf(tmp)
            tmp.close()
        elif x == "xlsx":
            rows = _cy_xlsx_rows(path)
            blocks = [("    ".join(str(c) for c in r), "small") for r in rows]
            tmp = _cy_text_pdf(blocks or [("", "normal")])
            doc.insert_pdf(tmp)
            tmp.close()
        elif x in ("txt", "md", "csv", "log"):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read(2_000_000)
            tmp = _cy_text_pdf([(text, "small")])
            doc.insert_pdf(tmp)
            tmp.close()
        elif x in OFFICE:
            pdf = _cy_office_to_pdf(path, log)
            try:
                src = _cy_open_pdf(pdf)
                doc.insert_pdf(src)
                src.close()
            finally:
                shutil.rmtree(os.path.dirname(pdf), ignore_errors=True)
        else:
            raise RuntimeError(f"Cannot use {os.path.basename(path)} — supported: PDF, JPG/PNG photo, Word, Excel, text.")
    if len(doc) == 0:
        doc.close()
        raise RuntimeError("Nothing to make — choose at least one file.")
    return doc


def _cy_save_doc(doc, path):
    """Save a fitz doc; v2.84 then tries a pikepdf/qpdf lossless
    recompression and keeps it only when smaller with the same page
    count (signed PDFs never pass through here)."""
    data = doc.tobytes(garbage=3, deflate=True)
    squeezed = _pike_squeeze(data)
    if squeezed:
        try:
            chk = _cy_fitz().open(stream=squeezed, filetype="pdf")
            ok = len(chk) == len(doc)
            chk.close()
            if ok:
                data = squeezed
        except Exception:
            pass
    with open(path, "wb") as f:
        f.write(data)
    return len(data)


def _cy_compress_doc(doc, target_bytes, log, progress=None):
    """-> (bytes, note). Text stays text while that fits; only then pages are
    rasterised, best quality that fits the target (never a blind crush)."""
    fitz = _cy_fitz()
    raw = doc.tobytes(garbage=3, deflate=True)
    squeezed = _pike_squeeze(raw)          # v2.84 qpdf lossless first pass
    if squeezed:
        raw = squeezed
    if len(raw) <= target_bytes:
        return raw, "kept original quality (text stays sharp)"
    best = None
    steps = [(200, 85), (170, 82), (150, 80), (130, 76), (110, 72), (95, 68),
             (80, 62), (70, 56), (60, 50), (50, 42), (42, 36)]
    for si, (dpi, quality) in enumerate(steps):
        if progress:
            progress(si, len(steps), f"Trying {dpi} dpi")
        out = fitz.open()
        zoom = dpi / 72
        for page in doc:
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            from PIL import Image
            import io as _io
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            buf = _io.BytesIO()
            im.save(buf, "JPEG", quality=quality, optimize=True)
            np_ = out.new_page(width=page.rect.width, height=page.rect.height)
            np_.insert_image(np_.rect, stream=buf.getvalue())
        data = out.tobytes(garbage=3, deflate=True)
        out.close()
        if best is None or len(data) < len(best[0]):
            best = (data, dpi)
        if len(data) <= target_bytes:
            log(f"Cyber Tools: compressed to {len(data)//1024} KB at {dpi} dpi")
            return data, f"best quality that fits ({dpi} dpi)"
    log(f"Cyber Tools: smallest possible is {len(best[0])//1024} KB (target {target_bytes//1024} KB)")
    return best[0], f"smallest possible {len(best[0])//1024} KB — target could not be reached, split the file or raise the limit"


def _cy_jpeg_exact(img, target_bytes, exact=True):
    """JPEG bytes at/under target; exact=True pads with a JPEG comment segment
    so the file is EXACTLY target_bytes (portal KB checks pass first try)."""
    import io as _io
    im = img.convert("RGB")
    lo_q, hi_q, best = 8, 96, None
    work = im
    for _round in range(6):
        lo_q, hi_q, best = 8, 96, None
        while lo_q <= hi_q:
            q = (lo_q + hi_q) // 2
            buf = _io.BytesIO()
            work.save(buf, "JPEG", quality=q, optimize=True)
            data = buf.getvalue()
            if len(data) <= target_bytes:
                best = data
                lo_q = q + 1
            else:
                hi_q = q - 1
        if best is not None:
            break
        work = work.resize((max(8, int(work.width * 0.8)), max(8, int(work.height * 0.8))))
    if best is None:
        buf = _io.BytesIO()
        work.save(buf, "JPEG", quality=8)
        best = buf.getvalue()
    if exact and len(best) < target_bytes:
        pad = target_bytes - len(best)
        # COM segment(s) right after SOI: FF FE + 2-byte length (incl. length bytes)
        seg = b""
        while pad > 0:
            chunk = min(pad, 65535)
            if chunk < 4:
                seg += b"\xff" * chunk
                pad = 0
                break
            seg += b"\xff\xfe" + (chunk - 2).to_bytes(2, "big") + b" " * (chunk - 4)
            pad -= chunk
        best = best[:2] + seg + best[2:]
    return best


def _cy_white_bg(img, log, cfg=None):
    """AI background -> white (existing passport engine); fail-open with log."""
    try:
        import passport_sheet
        rgba, method = passport_sheet.remove_background(
            img.convert("RGB"), log, (cfg or {}).get("removebg_key") or read_config_env("REMOVEBG_API_KEY"))
        if method == "none":
            log("Cyber Tools: background removal not available on this PC — original background kept")
            return img.convert("RGB"), False
        from PIL import Image
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg, True
    except Exception as e:
        log(f"Cyber Tools: background removal failed ({e}) — original background kept")
        return img.convert("RGB"), False


def _cy_sign_clean(img):
    """Signature scan -> clean white background, dark ink (threshold)."""
    from PIL import Image, ImageOps
    g = ImageOps.autocontrast(img.convert("L"))
    g = g.point(lambda v: 255 if v > 185 else max(0, int(v * 0.55)))
    return g.convert("RGB")


# ---- card / document auto-crop (pure Pillow; no OpenCV in the EXE) ----
# Same card types + front/back regions as the website PVC tool (cards.js T):
# F/B = [x, y, w, h] fractions of the page. PVC size 85.60 x 53.98 mm.
CY_CARD_TYPES = {
    "ration":   {"F": (.04, .50, .45, .46), "B": (.51, .50, .45, .46), "inset": .004},
    "aadhaar":  {"F": (.03, .55, .46, .40), "B": (.51, .55, .46, .40), "inset": .003, "tight": 1},
    "pan":      {"F": (0, 0, 1, .5), "B": (0, .5, 1, .5), "inset": 0, "blue": 1},
    "ayushman": {"F": (0, 0, 1, 1), "B": (0, 0, 1, 1), "inset": 0, "pages": 2},
    "voter":    {"F": (.03, .03, .47, .30), "B": (.50, .03, .47, .30), "inset": .004},
    "abc":      {"F": (.04, .03, .92, .40), "inset": .002, "one": 1},
    "abha":     {"F": (.03, .03, .94, .45), "B": (.03, .50, .94, .45), "inset": .004},
    "eshram":   {"F": (.03, .03, .94, .45), "B": (.03, .50, .94, .45), "inset": .004},
}
CY_CARD_RATIO = 85.6 / 53.98


def _cy_fit_card(img, region, spec):
    """Website fit(): ink-detect inside the region, then fit exact PVC ratio
    (tight types shrink inside the ink box, others expand around it)."""
    W, H = img.size
    x, y, w, h = region
    rx, ry, rw, rh = x * W, y * H, w * W, h * H
    crop = img.crop((int(rx), int(ry), int(rx + rw), int(ry + rh)))
    small = crop.copy()
    small.thumbnail((600, 600))
    px = small.load(); sw, sh = small.size
    rows = [0] * sh; cols = [0] * sw
    for yy in range(sh):
        for xx in range(sw):
            r, g, b = px[xx, yy][:3]
            ink = (b > 90 and b > r + 25 and b > g + 10) if spec.get("blue") else (r + g + b < 690)
            if ink:
                rows[yy] += 1; cols[xx] += 1
    ys = [i for i, v in enumerate(rows) if v > sw * .04]
    xs = [i for i, v in enumerate(cols) if v > sh * .04]
    if xs and ys and (max(xs) - min(xs)) * (max(ys) - min(ys)) > sw * sh * .08:
        bx = rx + rw * min(xs) / sw; by = ry + rh * min(ys) / sh
        bw = rw * (max(xs) - min(xs) + 1) / sw; bh = rh * (max(ys) - min(ys) + 1) / sh
    else:
        bx, by, bw, bh = rx, ry, rw, rh
    cx, cy = bx + bw / 2, by + bh / 2
    inset = spec.get("inset", 0) * W
    bw -= 2 * inset; bh -= 2 * inset
    if spec.get("tight"):
        if bw / bh > CY_CARD_RATIO: bw = bh * CY_CARD_RATIO
        else: bh = bw / CY_CARD_RATIO
    else:
        if bw / bh > CY_CARD_RATIO: bh = bw / CY_CARD_RATIO
        else: bw = bh * CY_CARD_RATIO
    bw = min(bw, W); bh = bw / CY_CARD_RATIO
    if bh > H: bh = H; bw = bh * CY_CARD_RATIO
    x0 = max(0, min(W - bw, cx - bw / 2)); y0 = max(0, min(H - bh, cy - bh / 2))
    return img.crop((int(x0), int(y0), int(x0 + bw), int(y0 + bh)))


def _cy_website_cards(img, card_type, page_index=0):
    """Front/back exactly like the website: type regions + ink fit."""
    spec = CY_CARD_TYPES.get(card_type)
    if not spec:
        return []
    img = img.convert("RGB")
    if spec.get("pages"):
        side = "F" if page_index == 0 else "B"
        return [_cy_fit_card(img, spec[side], spec)] if page_index < 2 else []
    out = [_cy_fit_card(img, spec["F"], spec)]
    if not spec.get("one") and spec.get("B"):
        out.append(_cy_fit_card(img, spec["B"], spec))
    return out

def _cy_doc_mask(img):
    """Downscaled binary mask of 'document' vs background. Background colour is
    sampled from the corners; anything clearly different counts as document."""
    from PIL import Image
    small = img.convert("RGB")
    scale = 480 / max(small.size)
    if scale < 1:
        small = small.resize((max(1, int(small.width * scale)), max(1, int(small.height * scale))))
    px = small.load()
    w, h = small.size
    corners = [px[2, 2], px[w - 3, 2], px[2, h - 3], px[w - 3, h - 3]]
    bg = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
    mask = Image.new("L", (w, h), 0)
    mp = mask.load()
    for yy in range(h):
        for xx in range(w):
            r, g, b = px[xx, yy]
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 70 or (bg[0] + bg[1] + bg[2] > 660 and r + g + b < 660):
                mp[xx, yy] = 255
    return mask, scale


def _cy_bbox(mask, frac=0.004):
    """Bounding box ignoring stray specks: rows/cols need frac of the width."""
    w, h = mask.size
    px = mask.load()
    rows = [sum(1 for x in range(w) if px[x, y]) for y in range(h)]
    cols = [sum(1 for y in range(h) if px[x, y]) for x in range(w)]
    ys = [y for y in range(h) if rows[y] > w * frac]
    xs = [x for x in range(w) if cols[x] > h * frac]
    if not xs or not ys:
        return None
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def _cy_split_bands(mask, axis):
    """Split a mask into 1 or 2 document bands along axis ('y' stacked cards,
    'x' side-by-side) when a clear empty gap separates them."""
    w, h = mask.size
    px = mask.load()
    if axis == "y":
        prof = [sum(1 for x in range(w) if px[x, y]) for y in range(h)]
        total, span = w, h
    else:
        prof = [sum(1 for y in range(h) if px[x, y]) for x in range(w)]
        total, span = h, w
    on = [v > total * 0.008 for v in prof]
    bands, start = [], None
    for i, v in enumerate(on + [False]):
        if v and start is None:
            start = i
        if not v and start is not None:
            if i - start > span * 0.08:
                bands.append((start, i))
            start = None
    return bands if len(bands) == 2 else None


def _cy_deskew(img, mask):
    """Small-angle straighten by projection profile (search -6..6 degrees on
    the downscaled mask, rotate the full image once)."""
    from PIL import Image
    best_angle, best_score = 0.0, -1
    for tenth in range(-60, 61, 5):
        ang = tenth / 10
        rot = mask.rotate(ang, resample=Image.BILINEAR, fillcolor=0)
        w, h = rot.size
        px = rot.load()
        score = 0
        for y in range(h):
            run = 0
            for x in range(w):
                if px[x, y]:
                    run += 1
                elif run:
                    score += run * run
                    run = 0
            score += run * run
        if score > best_score:
            best_score, best_angle = score, ang
    if abs(best_angle) < 0.75:
        return img, 0.0
    bg = img.getpixel((2, 2)) if img.mode == "RGB" else (255, 255, 255)
    return img.rotate(best_angle, resample=Image.BICUBIC, expand=True, fillcolor=bg), best_angle


def _cy_crop_cards(img, log, want=2):
    """Photo/scan -> [card images] front/back. Handles: two files handled by
    caller; here one image holding 1 card, or front+back stacked/side-by-side.
    Falls back to the whole image (logged) rather than cropping wrong."""
    from PIL import Image
    img = img.convert("RGB")
    mask, scale = _cy_doc_mask(img)
    img, ang = _cy_deskew(img, mask)
    if ang:
        log(f"Cyber Tools: straightened by {ang:.1f} degrees")
        mask, scale = _cy_doc_mask(img)
    bands = _cy_split_bands(mask, "y") or _cy_split_bands(mask, "x")
    axis = "y" if _cy_split_bands(mask, "y") else "x"
    boxes = []
    if bands and want >= 2:
        for a, b in bands:
            sub = mask.crop((0, a, mask.width, b)) if axis == "y" else mask.crop((a, 0, b, mask.height))
            bb = _cy_bbox(sub)
            if bb:
                if axis == "y":
                    bb = (bb[0], bb[1] + a, bb[2], bb[3] + a)
                else:
                    bb = (bb[0] + a, bb[1], bb[2] + a, bb[3])
                boxes.append(bb)
    if len(boxes) != 2:
        bb = _cy_bbox(mask)
        boxes = [bb] if bb else []
    if not boxes:
        log("Cyber Tools: card edge not found — using the whole image, check the preview")
        return [img]
    out = []
    pad = 6
    for (x0, y0, x1, y1) in boxes:
        X0 = max(0, int(x0 / scale) - pad)
        Y0 = max(0, int(y0 / scale) - pad)
        X1 = min(img.width, int(x1 / scale) + pad)
        Y1 = min(img.height, int(y1 / scale) + pad)
        card = img.crop((X0, Y0, X1, Y1))
        if card.height > card.width * 1.05:
            card = card.rotate(-90, expand=True)   # cards are landscape
        out.append(card)
    return out


def _cy_card_pdf(cards, mode):
    """Website-identical sheets. 'pvc': one exact CR80 page per side.
    'a4': front left + back right (x 10mm, gap 4mm, top 8mm, row gap 3.5mm,
    up to 5 pairs per sheet) — same as cards.js makeA4. '46': 4x6 inch,
    front above back centred — same as make46. 'a4small' adds 70% copies."""
    fitz = _cy_fitz()
    doc = fitz.open()
    mm = 72 / 25.4
    cw, ch = CARD_W_MM * mm, CARD_H_MM * mm
    import io as _io

    def place(page, card, rect, border=True):
        buf = _io.BytesIO()
        card.convert("RGB").save(buf, "JPEG", quality=94)
        page.insert_image(rect, stream=buf.getvalue())
        if border:
            page.draw_rect(rect, color=(0.8, 0.8, 0.8), width=0.4)

    if mode == "pvc":
        for card in cards:
            page = doc.new_page(width=cw, height=ch)
            place(page, card, page.rect, border=False)
        return doc
    pairs = [(cards[i], cards[i + 1] if i + 1 < len(cards) else None)
             for i in range(0, len(cards), 2)]
    if mode == "46":
        pw, ph = 4 * 72, 6 * 72
        for front, back in pairs:
            page = doc.new_page(width=pw, height=ph)
            x = (pw - cw) / 2
            if back is not None:
                y = (ph - 2 * ch - 8 * mm) / 2
                place(page, front, fitz.Rect(x, y, x + cw, y + ch))
                place(page, back, fitz.Rect(x, y + ch + 8 * mm, x + cw, y + 2 * ch + 8 * mm))
            else:
                y = (ph - ch) / 2
                place(page, front, fitz.Rect(x, y, x + cw, y + ch))
        return doc
    pw, ph = A4_PT
    for start in range(0, len(pairs), 5):
        page = doc.new_page(width=pw, height=ph)
        y = 8 * mm
        for front, back in pairs[start:start + 5]:
            place(page, front, fitz.Rect(10 * mm, y, 10 * mm + cw, y + ch))
            if back is not None:
                bx = 10 * mm + cw + 4 * mm
                place(page, back, fitz.Rect(bx, y, bx + cw, y + ch))
            y += ch + 3.5 * mm
        if mode == "a4small" and cards:
            sw, sh = cw * 0.7, ch * 0.7
            sx = (pw - 2 * sw - 6 * mm) / 2
            for i, card in enumerate((cards * 2)[:4]):
                cx = sx + (i % 2) * (sw + 6 * mm)
                cy = y + 4 * mm + (i // 2) * (sh + 6 * mm)
                if cy + sh < ph - 8 * mm:
                    place(page, card, fitz.Rect(cx, cy, cx + sw, cy + sh))
    return doc


# ---- Resume / Bill templates (10 designs each: 5 accents x 2 layouts) ----
CYBER_ACCENTS = [(0.92, 0.36, 0.05), (0.05, 0.45, 0.55), (0.10, 0.42, 0.25),
                 (0.35, 0.20, 0.65), (0.12, 0.12, 0.14)]


def _cy_draw_text(page, x, y, text, size=11, color=(0.12, 0.11, 0.10), bold=False, max_w=None):
    """Draw (possibly multi-line, wrapped) text; returns new y."""
    fitz = _cy_fitz()
    for para in str(text or "").split("\n"):
        if not para.strip():
            y += size * 0.8
            continue
        lines, line = [], ""
        for w in para.split():
            trial = (line + " " + w).strip()
            if max_w and fitz.get_text_length(trial, fontname="helv", fontsize=size) > max_w and line:
                lines.append(line)
                line = w
            else:
                line = trial
        if line:
            lines.append(line)
        for ln in lines:
            _cy_insert_text(page, x, y, ln, size, color, bold)
            y += size * 1.42
    return y


def _cy_resume_doc(d, template=1):
    fitz = _cy_fitz()
    accent = CYBER_ACCENTS[(template - 1) % 5]
    side = template > 5
    doc = fitz.open()
    page = doc.new_page(width=A4_PT[0], height=A4_PT[1])
    pw, ph = A4_PT
    name = (d.get("name") or "Your Name").strip()
    contact = "  ·  ".join(x for x in [d.get("mobile"), d.get("email"), d.get("address")] if str(x or "").strip())
    if side:
        page.draw_rect(fitz.Rect(0, 0, 168, ph), color=accent, fill=accent)
        y = _cy_draw_text(page, 24, 64, name, 19, (1, 1, 1), True, 124)
        y = _cy_draw_text(page, 24, y + 6, d.get("title") or "", 11, (1, 1, 1), False, 124)
        y = _cy_draw_text(page, 24, y + 14, contact.replace("  ·  ", "\n"), 9.5, (1, 1, 1), False, 124)
        for label, key in (("SKILLS", "skills"), ("LANGUAGES", "languages")):
            if str(d.get(key) or "").strip():
                y = _cy_draw_text(page, 24, y + 16, label, 10.5, (1, 1, 1), True, 124)
                y = _cy_draw_text(page, 24, y + 2, d[key], 9.5, (1, 1, 1), False, 124)
        x, w, y = 196, pw - 196 - 44, 64
        sections = [("OBJECTIVE", "objective"), ("EDUCATION", "education"),
                    ("EXPERIENCE", "experience"), ("PERSONAL DETAILS", "personal")]
    else:
        page.draw_rect(fitz.Rect(0, 0, pw, 118), color=accent, fill=accent)
        _cy_draw_text(page, 48, 52, name, 24, (1, 1, 1), True, pw - 96)
        _cy_draw_text(page, 48, 78, d.get("title") or "", 12.5, (1, 1, 1), False, pw - 96)
        _cy_draw_text(page, 48, 100, contact, 10, (1, 1, 1), False, pw - 96)
        x, w, y = 48, pw - 96, 152
        sections = [("OBJECTIVE", "objective"), ("EDUCATION", "education"),
                    ("EXPERIENCE", "experience"), ("SKILLS", "skills"),
                    ("LANGUAGES", "languages"), ("PERSONAL DETAILS", "personal")]
    for label, key in sections:
        val = str(d.get(key) or "").strip()
        if not val:
            continue
        if y > ph - 110:
            page = doc.new_page(width=pw, height=ph)
            if side:
                page.draw_rect(fitz.Rect(0, 0, 168, ph), color=accent, fill=accent)
            y = 64
        y = _cy_draw_text(page, x, y, label, 12, accent, True, w)
        page.draw_line(fitz.Point(x, y - 8), fitz.Point(x + w, y - 8), color=accent, width=1.1)
        y = _cy_draw_text(page, x, y + 4, val, 11, (0.14, 0.13, 0.12), False, w) + 14
    doc.set_metadata({"title": f"Resume - {name}"})
    return doc


def _cy_bill_doc(d, template=1, qr_png=None):
    fitz = _cy_fitz()
    accent = CYBER_ACCENTS[(template - 1) % 5]
    doc = fitz.open()
    page = doc.new_page(width=A4_PT[0], height=A4_PT[1])
    pw, ph = A4_PT
    page.draw_rect(fitz.Rect(0, 0, pw, 104), color=accent, fill=accent)
    _cy_draw_text(page, 44, 46, d.get("shop") or "Digital Seva Kendra", 21, (1, 1, 1), True, pw - 88)
    _cy_draw_text(page, 44, 70, d.get("shop_line") or "rajeshshop.in", 11, (1, 1, 1), False, pw - 88)
    _cy_draw_text(page, 44, 92, "TAX INVOICE" if d.get("gstin") else "BILL", 11, (1, 1, 1), True, pw - 88)
    y = 132
    left = f"Bill No: {d.get('bill_no') or ''}\nDate: {d.get('date') or time.strftime('%d-%m-%Y')}"
    if d.get("gstin"):
        left += f"\nGSTIN: {d['gstin']}"
    _cy_draw_text(page, 44, y, left, 11)
    cust = "Billed to:\n" + (d.get("customer") or "Customer")
    if d.get("customer_mobile"):
        cust += f"\n{d['customer_mobile']}"
    _cy_draw_text(page, pw - 244, y, cust, 11, max_w=200)
    y += 74
    cols = [(44, "#"), (76, "Item"), (360, "Qty"), (410, "Rate"), (478, "Amount")]
    page.draw_rect(fitz.Rect(40, y - 16, pw - 40, y + 8), color=accent, fill=accent)
    for cx, label in cols:
        _cy_draw_text(page, cx, y, label, 11, (1, 1, 1), True)
    y += 30
    total = 0.0
    for i, it in enumerate(d.get("items") or [], 1):
        qty = float(it.get("qty") or 0)
        rate = float(it.get("rate") or 0)
        amt = qty * rate
        total += amt
        if i % 2 == 0:
            page.draw_rect(fitz.Rect(40, y - 15, pw - 40, y + 7), color=(0.97, 0.95, 0.92), fill=(0.97, 0.95, 0.92))
        _cy_draw_text(page, 44, y, str(i), 11)
        _cy_draw_text(page, 76, y, str(it.get("name") or ""), 11, max_w=272)
        _cy_draw_text(page, 360, y, f"{qty:g}", 11)
        _cy_draw_text(page, 410, y, f"{rate:,.2f}", 11)
        _cy_draw_text(page, 478, y, f"{amt:,.2f}", 11)
        y += 24
        if y > ph - 190:
            page = doc.new_page(width=pw, height=ph)
            y = 64
    gst_pct = float(d.get("gst_pct") or 0)
    gst = total * gst_pct / 100
    grand = total + gst
    y += 8
    page.draw_line(fitz.Point(340, y), fitz.Point(pw - 44, y), color=accent, width=1.2)
    y += 22
    _cy_draw_text(page, 340, y, f"Subtotal\n" + (f"GST ({gst_pct:g}%)\n" if gst_pct else "") + "TOTAL",
                  11.5, bold=True)
    _cy_draw_text(page, 478, y, f"{total:,.2f}\n" + (f"{gst:,.2f}\n" if gst_pct else "") + f"{grand:,.2f}",
                  11.5, bold=True)
    if qr_png:
        page.insert_image(fitz.Rect(44, y - 6, 44 + 118, y + 112), stream=qr_png)
        _cy_draw_text(page, 44, y + 130, "Scan to pay (UPI)", 10, (0.35, 0.32, 0.29))
    _cy_draw_text(page, 44, ph - 52, d.get("note") or "Thank you!  ·  rajeshshop.in", 10.5, (0.35, 0.32, 0.29), max_w=pw - 88)
    doc.set_metadata({"title": f"Bill {d.get('bill_no') or ''}"})
    return doc, grand


# ---- Screen recording: MJPEG AVI written directly (no ffmpeg download,
# nothing runs until Record is pressed; hide-areas are blacked per frame) ----
class _CyAviWriter:
    def __init__(self, path, width, height, fps):
        self.f = open(path, "wb")
        self.w, self.h, self.fps = width, height, fps
        self.frames = []          # (offset, size) for the index
        self._header()

    def _header(self):
        import struct
        w, h, fps = self.w, self.h, self.fps
        avih = struct.pack("<IIIIIIIIIIIIII", int(1_000_000 / fps), 0, 0, 0x10, 0, 0, 1, 0, w, h, 0, 0, 0, 0)
        strh = struct.pack("<4s4sIHHIIIIIIIIhhhh", b"vids", b"MJPG", 0, 0, 0, 0, 1, fps, 0, 0, 0, 0xFFFFFFFF, 0, 0, 0, w, h)
        strf = struct.pack("<IiiHH4sIiiII", 40, w, h, 1, 24, b"MJPG", w * h * 3, 0, 0, 0, 0)
        strl = b"LIST" + struct.pack("<I", 4 + 8 + len(strh) + 8 + len(strf)) + b"strl" + \
            b"strh" + struct.pack("<I", len(strh)) + strh + b"strf" + struct.pack("<I", len(strf)) + strf
        hdrl = b"LIST" + struct.pack("<I", 4 + 8 + len(avih) + len(strl)) + b"hdrl" + \
            b"avih" + struct.pack("<I", len(avih)) + avih + strl
        self.f.write(b"RIFF" + struct.pack("<I", 0) + b"AVI " + hdrl)
        self.movi_pos = self.f.tell()
        self.f.write(b"LIST" + struct.pack("<I", 0) + b"movi")
        self.data_start = self.f.tell()

    def add(self, jpeg):
        import struct
        off = self.f.tell() - self.data_start + 4
        self.f.write(b"00dc" + struct.pack("<I", len(jpeg)) + jpeg)
        if len(jpeg) % 2:
            self.f.write(b"\0")
        self.frames.append((off, len(jpeg)))

    def close(self):
        import struct
        idx = b"".join(b"00dc" + struct.pack("<III", 0x10, off, size) for off, size in self.frames)
        movi_size = self.f.tell() - self.movi_pos - 8 + 4
        self.f.write(b"idx1" + struct.pack("<I", len(idx)) + idx)
        total = self.f.tell()
        self.f.seek(4)
        self.f.write(struct.pack("<I", total - 8))
        self.f.seek(self.movi_pos + 4)
        self.f.write(struct.pack("<I", movi_size))
        # patch frame counts in avih (offset: RIFF hdr 12 + hdrl 12 + avih tag/size 8 + 16) and strh length
        self.f.seek(12 + 12 + 8 + 16)
        self.f.write(struct.pack("<I", len(self.frames)))
        self.f.close()
        return len(self.frames)


_CY_WIA_LIST_PS = r'''
$ErrorActionPreference='Continue'
$out=@()
try{
  $dm=New-Object -ComObject WIA.DeviceManager
  for($i=1;$i -le $dm.DeviceInfos.Count;$i++){
    try{
      $info=$dm.DeviceInfos.Item($i)
      $name=''; try{$name=[string]$info.Properties.Item('Name').Value}catch{}
      if(-not $name){try{$name=[string]$info.Properties.Item('Description').Value}catch{}}
      if(-not $name){$name='Scanner '+$i}
      # V2.61: do not drop a device for Type!=1 or one bad property - MFP
      # printer/scanners register differently and vanished from the list.
      $out+=@{index=$i;name=$name;id=[string]$info.DeviceID;type=[int]$info.Type}
    }catch{}
  }
}catch{}
if($out.Count -eq 0){
  # Fallback: Windows PnP imaging/scanner devices (WSD/eSCL MFPs often have
  # no WIA entry until the vendor driver is used) - at least show the name.
  try{
    Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
      Where-Object { $_.Class -in @('Image','Scanner') -or $_.FriendlyName -match 'scan' } |
      ForEach-Object { $out+=@{index=0;name=[string]$_.FriendlyName;id=[string]$_.InstanceId;type=0} }
  }catch{}
}
ConvertTo-Json -InputObject @($out) -Compress
'''

_CY_WIA_SCAN_PS = r'''
param([string]$Out,[int]$Index=0,[int]$Dpi=300,[int]$Intent=1,[string]$Source='flatbed')
$ErrorActionPreference='Stop'
$fmt='{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}'
$dm=New-Object -ComObject WIA.DeviceManager
$info=$null
for($i=1;$i -le $dm.DeviceInfos.Count;$i++){
  $it=$dm.DeviceInfos.Item($i)
  if($Index -le 0 -or $i -eq $Index){$info=$it;break}  # V2.61 any WIA device, MFPs included
}
if(-not $info){throw 'No scanner found by Windows. Turn the printer/scanner ON, check USB/Wi-Fi, install its full driver (WIA scan driver), then press Find scanners.'}
$device=$info.Connect()
try{
  if($Source -eq 'feeder'){$device.Properties.Item('3088').Value=1}
  elseif($Source -eq 'duplex'){$device.Properties.Item('3088').Value=5}
  else{$device.Properties.Item('3088').Value=2}
}catch{}
$item=$device.Items.Item(1)
function SetP($id,$v){try{$item.Properties.Item($id).Value=$v}catch{}}
SetP '6146' $Intent
SetP '6147' $Dpi
SetP '6148' $Dpi
SetP '6149' 0
SetP '6150' 0
SetP '6151' ([int](210/25.4*$Dpi))
SetP '6152' ([int](297/25.4*$Dpi))
$image=$item.Transfer($fmt)
if(Test-Path $Out){Remove-Item $Out -Force}
$image.SaveFile($Out)
Write-Output 'OK'
'''

_CY_OCR_PS = r'''
param([Parameter(Mandatory)][string]$Path,[string]$Lang='en-US')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
$Path=(Resolve-Path $Path).Path
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric=$null
foreach($m in [System.WindowsRuntimeSystemExtensions].GetMethods()){try{$ps=@($m.GetParameters());if($m.Name -eq 'AsTask' -and $ps.Count -eq 1 -and $ps[0].ParameterType.Name -like 'IAsyncOperation*'){$asTaskGeneric=$m;break}}catch{}}
if(-not $asTaskGeneric){throw 'WINRT_ASYNC_BRIDGE_NOT_FOUND'}
function Await($op,$t){$task=$asTaskGeneric.MakeGenericMethod($t).Invoke($null,@($op));$task.Wait(-1)|Out-Null;$task.Result}
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang))
if(-not $engine){$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()}
if(-not $engine){throw 'Windows OCR language pack is not installed on this PC.'}
$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap=Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result=Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$words=@()
foreach($line in $result.Lines){foreach($w in $line.Words){
  $words+=@{text=$w.Text;x=$w.BoundingRect.X;y=$w.BoundingRect.Y;w=$w.BoundingRect.Width;h=$w.BoundingRect.Height}
}}
ConvertTo-Json -InputObject @{text=$result.Text;words=@($words)} -Depth 5 -Compress
'''


def _cy_run_ps(script, args, timeout=120, ps32=False):
    if not IS_WIN:
        raise RuntimeError("This tool needs Windows (it uses the scanner/OCR built into Windows).")
    fd, ps1 = tempfile.mkstemp(prefix="cyber_", suffix=".ps1")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
            f.write(script)
        ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "SysWOW64", "WindowsPowerShell", "v1.0", "powershell.exe") if ps32 else "powershell"
        r = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1] + args,
                           capture_output=True, text=True, timeout=timeout, creationflags=CNW)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout or "PowerShell failed").strip()[-300:])
        return r.stdout.strip()
    finally:
        try:
            os.unlink(ps1)
        except OSError:
            pass


def _cy_adjust_img(img, opts, prefix=""):
    """v2.84 Rotate / Crop for photo tools: 90/180/270 turn, fine
    straighten (-10..10 deg, white corners), zoom crop (100-200%)
    with move X/Y (-50..50). Applied before sheet/print, always."""
    from PIL import Image
    img = img.convert("RGB")
    try:
        rot = int(float(opts.get(prefix + "rotate") or 0)) % 360
    except Exception:
        rot = 0
    if rot:
        img = img.rotate(-rot, expand=True)     # clockwise, as labelled
    try:
        fine = max(-10.0, min(10.0, float(opts.get(prefix + "straighten") or 0)))
    except Exception:
        fine = 0.0
    if fine:
        img = img.rotate(-fine, expand=True, resample=Image.BICUBIC,
                         fillcolor=(255, 255, 255))
    try:
        zoom = max(100.0, min(200.0, float(opts.get(prefix + "zoom") or 100)))
        mx = max(-50.0, min(50.0, float(opts.get(prefix + "move_x") or 0)))
        my = max(-50.0, min(50.0, float(opts.get(prefix + "move_y") or 0)))
    except Exception:
        zoom, mx, my = 100.0, 0.0, 0.0
    if zoom > 100.0:
        cw = max(20, int(img.width * 100.0 / zoom))
        ch = max(20, int(img.height * 100.0 / zoom))
        cx = img.width / 2 + mx / 100.0 * (img.width - cw)
        cy = img.height / 2 + my / 100.0 * (img.height - ch)
        x0 = int(max(0, min(img.width - cw, cx - cw / 2)))
        y0 = int(max(0, min(img.height - ch, cy - ch / 2)))
        img = img.crop((x0, y0, x0 + cw, y0 + ch))
    return img


def _cy_adjust_active(opts, prefix=""):
    try:
        return bool(int(float(opts.get(prefix + "rotate") or 0)) % 360
                    or float(opts.get(prefix + "straighten") or 0)
                    or float(opts.get(prefix + "zoom") or 100) > 100)
    except Exception:
        return False


def _cy_passport_sheets_img(photo, size, count):
    """Sheet images for one finished passport photo, using
    passport_sheet's own layout (orientation/cols/rows/per) with the
    grid centred — v2.84 fix: the old Photo Print grid always used a
    landscape sheet, so 25x35 (12 per sheet) overflowed and cut off."""
    import passport_sheet
    from PIL import Image, ImageDraw
    lay = passport_sheet._layout(passport_sheet.normalize_size(size))
    sw, sh, cols, per = lay["sw"], lay["sh"], lay["cols"], lay["per"]
    if lay["full"]:
        sw, sh = photo.size
    gap = passport_sheet.GAP
    gw = cols * photo.width + (cols - 1) * gap
    gh = lay["rows"] * photo.height + (lay["rows"] - 1) * gap
    ox, oy = max(0, (sw - gw) // 2), max(0, (sh - gh) // 2)
    sheets, made = [], 0
    while made < count:
        sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
        d = ImageDraw.Draw(sheet)
        for k in range(min(per, count - made)):
            r, c = divmod(k, cols)
            x, y = ox + c * (photo.width + gap), oy + r * (photo.height + gap)
            sheet.paste(photo, (x, y))
            if not lay["full"]:
                d.rectangle([x, y, x + photo.width - 1, y + photo.height - 1],
                            outline=(190, 190, 190), width=2)
            made += 1
        sheets.append(sheet)
    return sheets


class CyberTools:
    """Job runner for the 20 tools. One job at a time per tool press; jobs run
    on daemon threads, report progress, and log every attempt + failure to the
    Agent log (copyable) — no silent failures."""

    def __init__(self, cfg, log):
        self._cfg, self._log = cfg, log
        self._jobs = {}
        self._lock = threading.Lock()
        self._rec = None          # active screen recording state

    # ---------- job plumbing ----------
    def start(self, tool, opts):
        if tool not in CYBER_TOOL_IDS:
            return {"ok": False, "msg": "Unknown tool."}
        jid = uuid.uuid4().hex[:12]
        job = {"id": jid, "tool": tool, "state": "running", "msg": "Working…",
               "pct": 0, "outputs": [], "preview": "", "detail": "", "cancel": False}
        with self._lock:
            self._jobs = {k: v for k, v in self._jobs.items() if v["state"] == "running"}
            self._jobs[jid] = job
        self._log(f"Cyber Tools: {tool} started")
        threading.Thread(target=self._run, args=(job, opts or {}), daemon=True).start()
        return {"ok": True, "job": jid}

    def job_state(self, jid):
        with self._lock:
            j = self._jobs.get(jid)
            return dict(j) if j else {"state": "error", "msg": "Job not found."}

    def cancel(self, jid):
        with self._lock:
            j = self._jobs.get(jid)
            if j:
                j["cancel"] = True
        if self._rec and self._rec.get("job") == jid:
            self._rec["stop"] = True
        return {"ok": True}

    def _run(self, job, opts):
        t0 = time.time()
        try:
            fn = getattr(self, "_tool_" + job["tool"])
            result = fn(job, opts) or {}
            job.update(result)
            job["state"] = "done"
            job["pct"] = 100
            job.setdefault("msg", "Done.")
            self._log(f"Cyber Tools: {job['tool']} done in {time.time()-t0:.1f}s — {job['msg']}")
        except Exception as e:
            job["state"] = "error"
            job["msg"] = str(e)[:400]
            self._log(f"Cyber Tools: {job['tool']} FAILED — {e}")
        finally:
            _gc.collect()

    def _prog(self, job):
        def progress(i, n, label=""):
            job["pct"] = int(100 * i / max(1, n))
            if label:
                job["msg"] = label
            if job["cancel"]:
                raise RuntimeError("Stopped by you.")
        return progress

    def _out(self, job, path, preview_img=None, preview_doc=None):
        job["outputs"].append({"path": path, "name": os.path.basename(path),
                                "size": os.path.getsize(path) if os.path.exists(path) else 0})
        if preview_img is not None:
            job["preview"] = _cy_preview_uri(preview_img)
        elif preview_doc is not None:
            job["preview"] = _cy_pdf_preview(preview_doc)

    @staticmethod
    def _files(opts, key="files", need=1):
        files = [f for f in (opts.get(key) or []) if f and os.path.isfile(f)]
        if len(files) < need:
            raise RuntimeError("Choose file(s) first, then press the button.")
        return files

    # ---------- 1 Print ----------
    def _tool_print(self, job, opts):
        files = self._files(opts)
        printer = str(opts.get("printer") or "")
        if not printer:
            raise RuntimeError("Choose a printer first (Printers & Rules sets the defaults).")
        colour = bool(opts.get("colour", True))
        duplex = bool(opts.get("duplex"))
        copies = max(1, min(99, int(opts.get("copies") or 1)))
        pages = str(opts.get("pages") or "").strip()
        role = "color" if colour else "bw"
        prog = self._prog(job)
        for i, path in enumerate(files):
            prog(i, len(files), f"Printing {os.path.basename(path)}")
            use_path, cleanup = path, None
            if pages and _cy_is_pdf(path):
                cleanup = _cy_unique(_cy_outdir(), "print-pages.pdf")
                done = False
                if _cy_pike() is not None:      # v2.84 lossless extract
                    try:
                        src = _pike_open(path, opts.get("password") or "")
                        sel = _cy_page_range(pages, len(src.pages))
                        nd = _cy_pike().Pdf.new()
                        for p in sel:
                            nd.pages.append(src.pages[p])
                        _pike_save(nd, cleanup)
                        nd.close(); src.close(); done = True
                    except RuntimeError:
                        raise
                    except Exception:
                        done = False
                if not done:
                    doc = _cy_open_pdf(path, opts.get("password") or "")
                    sel = _cy_page_range(pages, len(doc))
                    out = _cy_fitz().open()
                    for p in sel:
                        out.insert_pdf(doc, from_page=p, to_page=p)
                    _cy_save_doc(out, cleanup)
                    out.close()
                    doc.close()
                use_path = cleanup
            try:
                print_one({"copies": copies, "duplex": duplex, "paper": "A4"},
                          use_path, os.path.basename(use_path), None, role, printer, self._log)
            finally:
                if cleanup:
                    try:
                        os.unlink(cleanup)
                    except OSError:
                        pass
        return {"msg": f"Sent {len(files)} file(s) to {printer} ({'Colour' if colour else 'B&W'}, "
                       f"{'both sides' if duplex else 'one side'}, {copies} copy)."}

    # ---------- 2 Scan ----------
    def scanners(self):
        out = _cy_run_ps(_CY_WIA_LIST_PS, [], timeout=30)
        data = json.loads(out or "[]")
        data = data if isinstance(data, list) else [data]
        if not data:   # V2.61 32-bit-only WIA drivers are invisible to 64-bit PowerShell
            try:
                out = _cy_run_ps(_CY_WIA_LIST_PS, [], timeout=30, ps32=True)
                d2 = json.loads(out or "[]")
                data = d2 if isinstance(d2, list) else [d2]
            except Exception as e:
                self._log(f"Cyber Tools: 32-bit scanner search failed — {e}")
        self._log(f"Cyber Tools: {len(data)} scanner(s) found" + (": " + ", ".join(str(d.get('name')) for d in data) if data else ""))
        return data

    def scan_page(self, opts):
        folder = os.path.join(_cy_outdir(), "scans")
        os.makedirs(folder, exist_ok=True)
        out = _cy_unique(folder, "scan.jpg")
        args = ["-Out", out, "-Index", str(int(opts.get("index") or 0)),
                "-Dpi", str(int(opts.get("dpi") or 300)),
                "-Intent", str(int(opts.get("intent") or 1)),
                "-Source", str(opts.get("source") or "flatbed")]
        try:
            _cy_run_ps(_CY_WIA_SCAN_PS, args, timeout=240)
        except Exception as e:   # V2.61 retry with 32-bit PowerShell (32-bit WIA driver)
            self._log(f"Cyber Tools: scan failed ({e}) — retrying 32-bit")
            _cy_run_ps(_CY_WIA_SCAN_PS, args, timeout=240, ps32=True)
        if not os.path.exists(out) or os.path.getsize(out) == 0:
            raise RuntimeError("Scanner gave no page — check paper and try again.")
        self._log(f"Cyber Tools: scanned one page -> {out}")
        return {"ok": True, "path": out, "name": os.path.basename(out),
                "preview": _cy_preview_uri(load_print_image(out))}

    def _tool_scan(self, job, opts):
        files = self._files(opts)
        if str(opts.get("format") or "").lower() in ("jpeg", "jpg"):   # v2.62 Save as JPEG
            base = os.path.splitext(os.path.basename(str(opts.get("name") or "scanned")))[0] or "scanned"
            prog = self._prog(job)
            for i, path in enumerate(files):
                prog(i, len(files), f"Saving page {i + 1} as JPEG")
                img = load_print_image(path).convert("RGB")
                name = f"{base}.jpg" if len(files) == 1 else f"{base}-{i + 1}.jpg"
                out = _cy_unique(_cy_outdir(), name)
                img.save(out, "JPEG", quality=92)
                self._out(job, out, preview_img=img if i == 0 else None)
            return {"msg": f"{len(files)} scanned page(s) saved as JPEG in Downloads\\RajeshCyberTools."}
        doc = _cy_any_to_doc(files, "", self._log, self._prog(job))
        out = _cy_unique(_cy_outdir(), str(opts.get("name") or "scanned.pdf"))
        if not out.lower().endswith(".pdf"):
            out += ".pdf"
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        return {"msg": f"{len(files)} scanned page(s) saved as one PDF."}

    # ---------- 3 PVC / 4 Auto ID / 6 Auto Crop ----------
    def _cards_from(self, job, opts):
        files = self._files(opts)
        card_type = str(opts.get("cardtype") or "auto").lower()
        cards = []
        for path in files:
            if _cy_is_pdf(path):
                doc = _cy_open_pdf(path, opts.get("password") or "")
                from PIL import Image
                for pi, page in enumerate(doc):
                    pix = page.get_pixmap(matrix=_cy_fitz().Matrix(300 / 72, 300 / 72), alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    got = _cy_website_cards(img, card_type, pi)
                    cards.extend(got if got else _cy_crop_cards(img, self._log))
                doc.close()
            else:
                img = load_print_image(path)
                got = _cy_website_cards(img, card_type, 0)
                cards.extend(got if got else _cy_crop_cards(img, self._log))
        if not cards:
            raise RuntimeError("No card found in the file(s).")
        return cards

    def _tool_pvc(self, job, opts):
        cards = self._cards_from(job, opts)
        outdir = _cy_outdir()
        doc = _cy_card_pdf(cards, "pvc")
        pdf = _cy_unique(outdir, "pvc-card.pdf")
        _cy_save_doc(doc, pdf)
        self._out(job, pdf, preview_doc=doc)
        doc.close()
        for i, card in enumerate(cards):
            jpg = _cy_unique(outdir, f"pvc-{'front' if i == 0 else 'back' if i == 1 else i + 1}.jpg")
            card.resize((1011, 638)).save(jpg, "JPEG", quality=94, dpi=(300, 300))
            self._out(job, jpg)
        return {"msg": f"{len(cards)} side(s) ready at exact PVC size (85.6×54 mm). "
                       "Print the PDF on the PVC printer, or use the JPGs in the PVC printer software.",
                "detail": "Front/back auto-cropped and straightened. Check the preview before printing."}

    def _tool_autoid(self, job, opts):
        cards = self._cards_from(job, opts)
        mode = "46" if str(opts.get("sheet") or "") == "46" else ("a4small" if opts.get("small") else "a4")
        doc = _cy_card_pdf(cards, mode)
        out = _cy_unique(_cy_outdir(), "id-card-a4.pdf")
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        return {"msg": f"ID card front/back placed at real PVC size 85.6×53.98 mm ({len(cards)} side(s))"
                       + (" with small copies below." if opts.get("small") else ".")}

    def _tool_autocrop(self, job, opts):
        files = self._files(opts)
        doc = _cy_fitz().open()
        prog = self._prog(job)
        pages = 0
        for i, path in enumerate(files):
            prog(i, len(files), f"Cleaning {os.path.basename(path)}")
            if _cy_is_pdf(path):
                src = _cy_open_pdf(path, opts.get("password") or "")
                from PIL import Image
                for page in src:
                    pix = page.get_pixmap(matrix=_cy_fitz().Matrix(220 / 72, 220 / 72), alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    for card in _cy_crop_cards(img, self._log):
                        _cy_image_page(doc, card)
                        pages += 1
                src.close()
            else:
                for card in _cy_crop_cards(load_print_image(path), self._log):
                    _cy_image_page(doc, card)
                    pages += 1
        out = _cy_unique(_cy_outdir(), "clean-document.pdf")
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        return {"msg": f"{pages} clean straight page(s) saved as PDF."}

    # ---------- 5 E Sign ----------
    def _tool_esign(self, job, opts):
        path = self._files(opts)[0]
        if not _cy_is_pdf(path):
            raise RuntimeError("Choose a signed PDF file.")
        with open(path, "rb") as f:
            data = f.read()
        if b"/ByteRange" not in data:
            prev = ""
            try:
                d0 = _cy_open_pdf(path); prev = _cy_pdf_preview(d0); d0.close()
            except Exception:
                pass
            return {"msg": "This PDF has NO digital signature.", "preview": prev,
                    "detail": "Nothing to verify — it is a normal PDF. Use Open / Save as… on the original file if you need a copy."}
        node = node_exe()
        script = os.path.join(app_dir(), "sig-verify.js")
        if not node or not os.path.exists(script):
            return {"msg": "Signature found, but Node/sig-verify.js is missing on this PC, so it could not be verified.",
                    "detail": "Install the WhatsApp bot setup once (Node.js) and this tool will verify fully."}
        out = _cy_unique(_cy_outdir(), os.path.splitext(os.path.basename(path))[0] + "-verified.pdf")
        r = subprocess.run([node, script, "stamp", path, out], capture_output=True,
                           text=True, timeout=60, creationflags=CNW, cwd=app_dir())
        if r.returncode == 3:
            return {"msg": "This PDF is signed but encrypted, or already carries our verified badge.",
                    "detail": "The original file was not changed."}
        if r.returncode != 0 or not os.path.exists(out):
            err = (r.stderr or "")
            self._log("Cyber Tools: esign verify error: " + err[:300])
            if "Cannot find module" in err or "node" in err.lower()[:60]:
                raise RuntimeError("Signature found, but the verification part (Node/pdf-lib) "
                                   "is not installed on this PC. Install the WhatsApp bot setup "
                                   "once, then this tool will verify fully. Original file unchanged.")
            raise RuntimeError("Verification failed — the file may be damaged. "
                               "Original file unchanged. See Agent Log for details.")
        verdict = {}
        try:
            verdict = json.loads((r.stdout or "").strip().splitlines()[-1])
        except Exception:
            pass
        kind = verdict.get("kind") or "notverified"
        signer = verdict.get("signer") or ""
        doc = _cy_open_pdf(out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        msgs = {"valid": "✅ Signature VALID" + (f" — {signer}" if signer else ""),
                "invalid": "⚠ Signature INVALID — the file may have been changed after signing.",
                "notverified": "Signature present, but the signer could not be fully verified."}
        return {"msg": msgs.get(kind, msgs["notverified"]),
                "detail": "Your original file is untouched. The saved copy carries the verification badge for printing."}

    # ---------- 7 Portal PDF / 13 Merge / 14 Compress / 16 Mini Print ----------
    def _tool_portalpdf(self, job, opts):
        files = self._files(opts)
        target = max(50, int(opts.get("target_kb") or 500)) * 1024
        doc = _cy_any_to_doc(files, opts.get("password") or "", self._log, self._prog(job))
        data, note = _cy_compress_doc(doc, target, self._log, self._prog(job))
        out = _cy_unique(_cy_outdir(), "portal-upload.pdf")
        with open(out, "wb") as f:
            f.write(data)
        chk = _cy_open_pdf(out)
        self._out(job, out, preview_doc=chk)
        chk.close()
        doc.close()
        return {"msg": f"One PDF ready: {len(data)//1024} KB (limit {target//1024} KB) — {note}."}

    def _tool_merge(self, job, opts):
        files = self._files(opts)
        out = _cy_unique(_cy_outdir(), "merged.pdf")
        if _cy_pike() is not None and all(_cy_is_pdf(f) for f in files):
            try:                                # v2.84 lossless qpdf merge
                pikepdf = _cy_pike()
                dst = pikepdf.Pdf.new()
                prog = self._prog(job)
                for i, f in enumerate(files):
                    prog(i, len(files), os.path.basename(f))
                    src = _pike_open(f, opts.get("password") or "")
                    dst.pages.extend(src.pages)
                    src.close()
                n = len(dst.pages)
                _pike_save(dst, out)
                dst.close()
                chk = _cy_open_pdf(out)
                self._out(job, out, preview_doc=chk)
                chk.close()
                return {"msg": f"{len(files)} file(s) merged into one PDF ({n} page(s), lossless — text and links kept)."}
            except RuntimeError:
                raise
            except Exception as e:
                self._log(f"Cyber Tools: pikepdf merge fell back to PyMuPDF ({e})")
        doc = _cy_any_to_doc(files, opts.get("password") or "", self._log, self._prog(job))
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        n = len(doc)
        doc.close()
        return {"msg": f"{len(files)} file(s) merged into one PDF ({n} page(s))."}

    def _tool_compress(self, job, opts):
        path = self._files(opts)[0]
        target = max(10, int(opts.get("target_kb") or 200)) * 1024
        outdir = _cy_outdir()
        if _cy_is_pdf(path):
            doc = _cy_open_pdf(path, opts.get("password") or "")
            data, note = _cy_compress_doc(doc, target, self._log, self._prog(job))
            out = _cy_unique(outdir, os.path.splitext(os.path.basename(path))[0] + "-compressed.pdf")
            with open(out, "wb") as f:
                f.write(data)
            chk = _cy_open_pdf(out)
            self._out(job, out, preview_doc=chk)
            chk.close()
            doc.close()
            return {"msg": f"PDF is now {len(data)//1024} KB — {note}."}
        img = load_print_image(path)
        data = _cy_jpeg_exact(img, target, exact=False)
        out = _cy_unique(outdir, os.path.splitext(os.path.basename(path))[0] + "-compressed.jpg")
        with open(out, "wb") as f:
            f.write(data)
        self._out(job, out, preview_img=img)
        return {"msg": f"Photo is now {len(data)//1024} KB (limit {target//1024} KB)."}

    def _tool_miniprint(self, job, opts):
        files = self._files(opts)
        per = int(opts.get("per") or 4)
        if per not in (2, 4, 6, 8, 9, 12, 16):
            per = 4
        src = _cy_any_to_doc(files, opts.get("password") or "", self._log, self._prog(job))
        fitz = _cy_fitz()
        grids = {2: (1, 2), 4: (2, 2), 6: (2, 3), 8: (2, 4), 9: (3, 3), 12: (3, 4), 16: (4, 4)}
        cols, rows = grids[per]
        pw, ph = A4_PT
        out_doc = fitz.open()
        margin, gap = 30, 14
        cw = (pw - 2 * margin - (cols - 1) * gap) / cols
        ch = (ph - 2 * margin - (rows - 1) * gap) / rows
        for start in range(0, len(src), per):
            page = out_doc.new_page(width=pw, height=ph)
            for k in range(per):
                if start + k >= len(src):
                    break
                r, c = divmod(k, cols)
                rect = fitz.Rect(margin + c * (cw + gap), margin + r * (ch + gap),
                                 margin + c * (cw + gap) + cw, margin + r * (ch + gap) + ch)
                page.show_pdf_page(rect, src, start + k)
                page.draw_rect(rect, color=(0.8, 0.8, 0.8), width=0.5)
        out = _cy_unique(_cy_outdir(), f"mini-print-{per}-per-sheet.pdf")
        _cy_save_doc(out_doc, out)
        self._out(job, out, preview_doc=out_doc)
        sheets = len(out_doc)
        out_doc.close()
        src.close()
        return {"msg": f"{per} pages per A4 sheet — {sheets} sheet(s) ready to print."}

    # ---------- 15 Convert ----------
    def _tool_convert(self, job, opts):
        path = self._files(opts)[0]
        target = str(opts.get("to") or "pdf").lower()
        outdir = _cy_outdir()
        stem = os.path.splitext(os.path.basename(path))[0]
        x = ext(path)
        if target == "pdf":
            if _cy_is_pdf(path) and _cy_pike() is not None:
                try:                            # v2.84 repair + lossless squeeze
                    pdf = _pike_open(path, opts.get("password") or "")
                    out = _cy_unique(outdir, stem + ".pdf")
                    _pike_save(pdf, out)
                    pdf.close()
                    chk = _cy_open_pdf(out)
                    self._out(job, out, preview_doc=chk)
                    chk.close()
                    return {"msg": "PDF repaired and optimised losslessly (text, links and bookmarks kept)."}
                except RuntimeError:
                    raise
                except Exception as e:
                    self._log(f"Cyber Tools: pikepdf convert fell back to PyMuPDF ({e})")
            doc = _cy_any_to_doc([path], opts.get("password") or "", self._log, self._prog(job))
            out = _cy_unique(outdir, stem + ".pdf")
            _cy_save_doc(doc, out)
            self._out(job, out, preview_doc=doc)
            doc.close()
            return {"msg": "Converted to PDF."}
        if target in ("jpg", "png"):
            if _cy_is_pdf(path):
                doc = _cy_open_pdf(path, opts.get("password") or "")
                from PIL import Image
                for i, page in enumerate(doc):
                    pix = page.get_pixmap(matrix=_cy_fitz().Matrix(200 / 72, 200 / 72), alpha=False)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    out = _cy_unique(outdir, f"{stem}-page{i + 1}.{target}")
                    img.save(out, "JPEG" if target == "jpg" else "PNG", quality=92)
                    self._out(job, out, preview_img=img if i == 0 else None)
                n = len(doc)
                doc.close()
                return {"msg": f"{n} page(s) converted to {target.upper()} (200 dpi)."}
            img = load_print_image(path)
            out = _cy_unique(outdir, stem + "." + target)
            img.save(out, "JPEG" if target == "jpg" else "PNG", quality=92)
            self._out(job, out, preview_img=img)
            return {"msg": f"Converted to {target.upper()}."}
        if target == "docx":
            if _cy_is_pdf(path):
                doc = _cy_open_pdf(path, opts.get("password") or "")
                blocks = []
                for page in doc:
                    for para in page.get_text().split("\n\n"):
                        if para.strip():
                            blocks.append((para.strip(), "normal"))
                doc.close()
            elif x == "xlsx":
                blocks = [("    ".join(str(c) for c in r), "normal") for r in _cy_xlsx_rows(path)]
            elif x in ("txt", "md", "csv"):
                blocks = [(open(path, encoding="utf-8", errors="replace").read(), "normal")]
            else:
                raise RuntimeError("Word conversion works from PDF, Excel or text files.")
            out = _cy_unique(outdir, stem + ".docx")
            _cy_write_docx(out, blocks or [("", "normal")])
            self._out(job, out)
            return {"msg": "Converted to Word (.docx). Text is editable; exact layout of a PDF cannot be kept in Word."}
        if target == "xlsx":
            if x == "xlsx":
                raise RuntimeError("This is already an Excel file.")
            if _cy_is_pdf(path):
                doc = _cy_open_pdf(path, opts.get("password") or "")
                rows = []
                for page in doc:
                    for line in page.get_text().splitlines():
                        if line.strip():
                            rows.append(re.split(r"\s{2,}|\t", line.strip()))
                doc.close()
            elif x == "docx":
                rows = [[p] for p in _cy_docx_paragraphs(path)]
            elif x == "csv":
                import csv as _csv
                with open(path, encoding="utf-8", errors="replace", newline="") as f:
                    rows = list(_csv.reader(f))
            else:
                raise RuntimeError("Excel conversion works from PDF, Word or CSV files.")
            out = _cy_unique(outdir, stem + ".xlsx")
            _cy_write_xlsx(out, rows or [[""]])
            self._out(job, out)
            return {"msg": "Converted to Excel (.xlsx)."}
        if target == "txt":
            if _cy_is_pdf(path):
                doc = _cy_open_pdf(path, opts.get("password") or "")
                text = "\n\n".join(page.get_text() for page in doc)
                doc.close()
            elif x == "docx":
                text = "\n".join(_cy_docx_paragraphs(path))
            elif x == "xlsx":
                text = "\n".join("\t".join(str(c) for c in r) for r in _cy_xlsx_rows(path))
            else:
                raise RuntimeError("Text conversion works from PDF, Word or Excel files.")
            out = _cy_unique(outdir, stem + ".txt")
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
            self._out(job, out)
            return {"msg": "Text extracted to .txt."}
        raise RuntimeError("Choose what to convert to.")


    # ---------- v2.63 missing counter tools ----------
    @staticmethod
    def _cy_pages(spec, total):
        spec=str(spec or "").strip().lower()
        if not spec or spec=="all": return list(range(total))
        out=[]
        for part in spec.replace(" ","").split(","):
            if not part: continue
            if "-" in part:
                a,b=part.split("-",1); a=int(a); b=int(b)
                step=1 if b>=a else -1
                out += list(range(a-1,b,step)) if step>0 else list(range(a-1,b-2,-1))
            else: out.append(int(part)-1)
        out=[i for i in out if 0<=i<total]
        if not out: raise RuntimeError("Page number is outside this PDF. Example: 1,3,5-7")
        return out
    def _tool_pdfsplit(self, job, opts):
        path=self._files(opts)[0]
        if not _cy_is_pdf(path): raise RuntimeError("Choose a PDF file.")
        stem=os.path.splitext(os.path.basename(path))[0]; prog=self._prog(job)
        if _cy_pike() is not None:
            try:                                # v2.84 lossless qpdf split
                pikepdf=_cy_pike(); src=_pike_open(path, opts.get("password") or "")
                pages=self._cy_pages(opts.get("pages"),len(src.pages))
                if opts.get("each"):
                    for n,i in enumerate(pages):
                        nd=pikepdf.Pdf.new(); nd.pages.append(src.pages[i])
                        out=_cy_unique(_cy_outdir(),f"{stem}-page{i+1}.pdf"); _pike_save(nd,out); nd.close()
                        chk=_cy_open_pdf(out) if n==0 else None
                        self._out(job,out,preview_doc=chk)
                        if chk: chk.close()
                        prog(n+1,len(pages),"Splitting pages…")
                    msg=f"{len(pages)} separate PDF page(s) ready (lossless)."
                else:
                    nd=pikepdf.Pdf.new()
                    for n,i in enumerate(pages): nd.pages.append(src.pages[i]); prog(n+1,len(pages),"Extracting pages…")
                    out=_cy_unique(_cy_outdir(),stem+"-selected-pages.pdf"); _pike_save(nd,out); nd.close()
                    chk=_cy_open_pdf(out); self._out(job,out,preview_doc=chk); chk.close()
                    msg=f"{len(pages)} selected page(s) saved in one PDF (lossless)."
                src.close(); return {"msg":msg}
            except RuntimeError:
                raise
            except Exception as e:
                self._log(f"Cyber Tools: pikepdf split fell back to PyMuPDF ({e})")
        doc=_cy_open_pdf(path, opts.get("password") or ""); fitz=_cy_fitz()
        pages=self._cy_pages(opts.get("pages"),len(doc))
        if opts.get("each"):
            for n,i in enumerate(pages):
                nd=fitz.open(); nd.insert_pdf(doc,from_page=i,to_page=i)
                out=_cy_unique(_cy_outdir(),f"{stem}-page{i+1}.pdf"); _cy_save_doc(nd,out)
                self._out(job,out,preview_doc=nd if n==0 else None); nd.close(); prog(n+1,len(pages),"Splitting pages…")
            msg=f"{len(pages)} separate PDF page(s) ready."
        else:
            nd=fitz.open()
            for n,i in enumerate(pages): nd.insert_pdf(doc,from_page=i,to_page=i); prog(n+1,len(pages),"Extracting pages…")
            out=_cy_unique(_cy_outdir(),stem+"-selected-pages.pdf"); _cy_save_doc(nd,out); self._out(job,out,preview_doc=nd); nd.close()
            msg=f"{len(pages)} selected page(s) saved in one PDF."
        doc.close(); return {"msg":msg}
    def _tool_pdfrotate(self, job, opts):
        path=self._files(opts)[0]
        if not _cy_is_pdf(path): raise RuntimeError("Choose a PDF file.")
        angle=int(opts.get("angle") or 90)%360; prog=self._prog(job)
        if _cy_pike() is not None:
            try:                                # v2.84 lossless qpdf rotate
                pdf=_pike_open(path, opts.get("password") or "")
                pages=self._cy_pages(opts.get("pages"),len(pdf.pages))
                for n,i in enumerate(pages):
                    pg=pdf.pages[i]
                    pg.rotation=(int(pg.rotation)+angle)%360
                    prog(n+1,len(pages),"Rotating pages…")
                out=_cy_unique(_cy_outdir(),os.path.splitext(os.path.basename(path))[0]+"-rotated.pdf")
                _pike_save(pdf,out); pdf.close()
                chk=_cy_open_pdf(out); self._out(job,out,preview_doc=chk); chk.close()
                return {"msg":f"{len(pages)} page(s) rotated {angle}° (lossless)."}
            except RuntimeError:
                raise
            except Exception as e:
                self._log(f"Cyber Tools: pikepdf rotate fell back to PyMuPDF ({e})")
        doc=_cy_open_pdf(path, opts.get("password") or ""); pages=self._cy_pages(opts.get("pages"),len(doc))
        for n,i in enumerate(pages): doc[i].set_rotation((doc[i].rotation+angle)%360); prog(n+1,len(pages),"Rotating pages…")
        out=_cy_unique(_cy_outdir(),os.path.splitext(os.path.basename(path))[0]+"-rotated.pdf"); _cy_save_doc(doc,out); self._out(job,out,preview_doc=doc); doc.close()
        return {"msg":f"{len(pages)} page(s) rotated {angle}°."}
    def _tool_pdflock(self, job, opts):
        path=self._files(opts)[0]
        if not _cy_is_pdf(path): raise RuntimeError("Choose a PDF file.")
        mode=str(opts.get("mode") or "unlock"); pw=str(opts.get("password") or ""); newpw=str(opts.get("new_password") or "")
        stem=os.path.splitext(os.path.basename(path))[0]
        if mode=="lock" and len(newpw)<4:
            raise RuntimeError("New password must be at least 4 characters.")
        if _cy_pike() is not None:
            try:                                # v2.84 qpdf AES-256 lock/unlock
                pikepdf=_cy_pike(); pdf=_pike_open(path,pw)
                if mode=="lock":
                    out=_cy_unique(_cy_outdir(),stem+"-locked.pdf")
                    enc=pikepdf.Encryption(owner=newpw,user=newpw,R=6)
                    _pike_save(pdf,out,encryption=enc)
                    msg="PDF locked with your new password (AES-256). Keep the password safe — it cannot be recovered here."
                else:
                    out=_cy_unique(_cy_outdir(),stem+"-unlocked.pdf"); _pike_save(pdf,out)
                    msg="Unlocked PDF ready (password removed from this copy)."
                pdf.close()
                chk=_cy_open_pdf(out,newpw if mode=="lock" else "")
                self._out(job,out,preview_doc=chk); chk.close()
                return {"msg":msg}
            except RuntimeError:
                raise
            except Exception as e:
                self._log(f"Cyber Tools: pikepdf lock/unlock fell back to PyMuPDF ({e})")
        doc=_cy_open_pdf(path,pw); fitz=_cy_fitz()
        if mode=="lock":
            out=_cy_unique(_cy_outdir(),stem+"-locked.pdf")
            doc.save(out,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw=newpw,owner_pw=newpw,garbage=3,deflate=True)
            msg="PDF locked with your new password. Keep the password safe — it cannot be recovered here."
        else:
            out=_cy_unique(_cy_outdir(),stem+"-unlocked.pdf"); _cy_save_doc(doc,out)
            msg="Unlocked PDF ready (password removed from this copy)."
        chk=_cy_open_pdf(out,newpw if mode=="lock" else "")
        self._out(job,out,preview_doc=chk); chk.close(); doc.close(); return {"msg":msg}
    def _tool_watermark(self, job, opts):
        path=self._files(opts)[0]
        if not _cy_is_pdf(path): raise RuntimeError("Choose a PDF file.")
        text=str(opts.get("text") or "COPY").strip()[:60] or "COPY"
        prog=self._prog(job)
        if _cy_pike() is not None:
            try:                                # v2.84 overlay merge (qpdf)
                pikepdf=_cy_pike(); fitz=_cy_fitz()
                pdf=_pike_open(path, opts.get("password") or "")
                overlays={}
                for i,page in enumerate(pdf.pages):
                    box=page.mediabox
                    w=float(box[2])-float(box[0]); h=float(box[3])-float(box[1])
                    key=(round(w),round(h))
                    if key not in overlays:
                        od=fitz.open(); op=od.new_page(width=w,height=h)
                        size=max(28,min(72,w/9))
                        tw=fitz.get_text_length(text,fontname="hebo",fontsize=size)
                        op.insert_text((w/2-tw/2,h/2),text,fontsize=size,fontname="hebo",
                                       color=(0.85,0.35,0.05),fill_opacity=0.16,
                                       morph=(fitz.Point(w/2,h/2),fitz.Matrix(35)))
                        overlays[key]=pikepdf.open(__import__("io").BytesIO(od.tobytes()))
                        od.close()
                    page.add_overlay(overlays[key].pages[0])
                    prog(i+1,len(pdf.pages),"Adding watermark…")
                out=_cy_unique(_cy_outdir(),os.path.splitext(os.path.basename(path))[0]+"-watermark.pdf")
                _pike_save(pdf,out); pdf.close()
                for ov in overlays.values(): ov.close()
                chk=_cy_open_pdf(out); self._out(job,out,preview_doc=chk); chk.close()
                return {"msg":f"Watermark “{text}” added to every page."}
            except RuntimeError:
                raise
            except Exception as e:
                self._log(f"Cyber Tools: pikepdf watermark fell back to PyMuPDF ({e})")
        doc=_cy_open_pdf(path, opts.get("password") or "")
        for i,page in enumerate(doc):
            r=page.rect; size=max(28,min(72,r.width/9))
            tw=_cy_fitz().get_text_length(text,fontname="hebo",fontsize=size)
            page.insert_text((r.width/2-tw/2,r.height/2),text,fontsize=size,fontname="hebo",color=(0.85,0.35,0.05),fill_opacity=0.16,morph=(_cy_fitz().Point(r.width/2,r.height/2),_cy_fitz().Matrix(35)))
            prog(i+1,len(doc),"Adding watermark…")
        out=_cy_unique(_cy_outdir(),os.path.splitext(os.path.basename(path))[0]+"-watermark.pdf"); _cy_save_doc(doc,out); self._out(job,out,preview_doc=doc); doc.close()
        return {"msg":f"Watermark “{text}” added to every page."}
    def _tool_joiner(self, job, opts):
        photo=self._files(opts,"photo")[0]; sign=self._files(opts,"sign")[0]
        from PIL import Image
        a=load_print_image(photo).convert("RGB"); b=load_print_image(sign).convert("RGB")
        W=800; ah=int(a.height*W/a.width); bh=int(b.height*W/b.width)
        a=a.resize((W,ah)); b=b.resize((W,bh))
        canvas=Image.new("RGB",(W,ah+bh+16),"white"); canvas.paste(a,(0,0)); canvas.paste(b,(0,ah+16))
        out=_cy_unique(_cy_outdir(),"photo-and-signature.jpg"); canvas.save(out,"JPEG",quality=92); self._out(job,out,preview_img=canvas)
        return {"msg":"Photo + signature joined in one JPG."}
    def _tool_visiting(self, job, opts):
        name=str(opts.get("name") or "").strip(); shop=str(opts.get("shop") or "Digital Seva Kendra").strip()
        phone=str(opts.get("phone") or "").strip(); addr=str(opts.get("address") or "").strip()
        if not name: raise RuntimeError("Write the name for the visiting card.")
        fitz=_cy_fitz(); doc=fitz.open(); page=doc.new_page(width=A4_PT[0],height=A4_PT[1])
        cw,ch=252,144; x0,y0=28,28; gap=12
        for r in range(5):
            for c in range(2):
                x=x0+c*(cw+gap); y=y0+r*(ch+gap); rect=fitz.Rect(x,y,x+cw,y+ch)
                page.draw_rect(rect,color=(0.92,0.36,0.05),width=1.2)
                page.draw_rect(fitz.Rect(x,y,x+cw,y+10),color=(0.92,0.36,0.05),fill=(0.92,0.36,0.05))
                page.insert_text((x+16,y+42),name,fontsize=17,fontname="hebo",color=(0.1,0.08,0.06))
                page.insert_text((x+16,y+64),shop,fontsize=11,fontname="hebo",color=(0.92,0.36,0.05))
                if phone: page.insert_text((x+16,y+88),"Mobile: "+phone,fontsize=10.5)
                if addr: page.insert_textbox(fitz.Rect(x+16,y+98,x+cw-14,y+ch-8),addr,fontsize=9.5)
        out=_cy_unique(_cy_outdir(),"visiting-cards-10-on-a4.pdf"); _cy_save_doc(doc,out); self._out(job,out,preview_doc=doc); doc.close()
        return {"msg":"10 visiting cards ready on one A4 sheet — print and cut."}

    # ---------- 8 PDF Editor ----------
    def pdf_words(self, path, page_no, password=""):
        doc = _cy_open_pdf(path, password)
        page = doc[max(0, min(int(page_no or 0), len(doc) - 1))]
        words = [{"t": w[4], "x": w[0], "y": w[1], "x1": w[2], "y1": w[3]}
                 for w in page.get_text("words")]
        result = {"ok": True, "pages": len(doc), "page": page.number,
                  "w": page.rect.width, "h": page.rect.height,
                  "preview": _cy_pdf_preview(doc, page.number, 1100), "words": words}
        doc.close()
        return result

    def _tool_pdfeditor(self, job, opts):
        path = self._files(opts)[0]
        edits = opts.get("edits") or []
        if not edits:
            raise RuntimeError("Click a word in the preview, type the correction, then press Apply.")
        fitz = _cy_fitz()
        doc = _cy_open_pdf(path, opts.get("password") or "")
        for e in edits:
            page = doc[int(e["page"])]
            rect = fitz.Rect(float(e["x"]), float(e["y"]), float(e["x1"]), float(e["y1"]))
            size = max(6.0, rect.height * 0.74)
            page.add_redact_annot(rect, fill=(1, 1, 1))
            page.apply_redactions()
            text0 = str(e["text"])
            ff = _cy_font_for(text0) if not text0.isascii() else None
            kw = {"fontfile": ff, "fontname": "cy" + hashlib.md5(ff.encode()).hexdigest()[:8]} if ff else {"fontname": "helv"}
            # shrink to fit the original word's width, same place, same size
            text = str(e["text"])
            while size > 5 and fitz.get_text_length(text, fontname="helv", fontsize=size) > rect.width * 1.02:
                size -= 0.5
            page.insert_text((rect.x0, rect.y1 - rect.height * 0.16), text,
                             fontsize=size, color=(0, 0, 0), **kw)
        out = _cy_unique(_cy_outdir(), os.path.splitext(os.path.basename(path))[0] + "-edited.pdf")
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        return {"msg": f"{len(edits)} correction(s) applied in the same place and size.",
                "detail": "Font is matched as closely as the PC's fonts allow. Signed PDFs: editing breaks the signature — use E Sign to check first."}

    # ---------- 9 Edit Screenshot ----------
    def ocr_words(self, path):
        out = _cy_run_ps(_CY_OCR_PS, ["-Path", os.path.abspath(path)], timeout=90)
        data = json.loads(out)
        img = load_print_image(path)
        return {"ok": True, "words": data.get("words") or [], "w": img.width, "h": img.height,
                "preview": _cy_preview_uri(img, 1100)}

    def image_preview(self, path):
        img = load_print_image(path)
        return {"ok": True, "w": img.width, "h": img.height, "preview": _cy_preview_uri(img, 1100)}

    def _tool_screenshot(self, job, opts):
        from PIL import Image, ImageDraw, ImageFont
        path = self._files(opts)[0]
        boxes = opts.get("boxes") or []
        if not boxes:
            raise RuntimeError("Drag a box over the words to change (or press Find text), type the new words, then Apply.")
        img = load_print_image(path)
        draw = ImageDraw.Draw(img)
        fontfile = _cy_font()
        for b in boxes:
            x, y = float(b["x"]) * img.width, float(b["y"]) * img.height
            w, h = float(b["w"]) * img.width, float(b["h"]) * img.height
            # background = median colour just outside the box
            ring = img.crop((max(0, int(x) - 4), max(0, int(y) - 4),
                             min(img.width, int(x + w) + 4), min(img.height, int(y + h) + 4)))
            pixels = sorted(ring.getdata())
            bg = pixels[len(pixels) // 2]
            draw.rectangle([x, y, x + w, y + h], fill=bg)
            text = str(b.get("text") or "")
            if not text:
                continue
            # per-script runs, each with a glyph-checked font (no tofu boxes)
            runs, cur, cur_key = [], "", None
            for ch in text:
                key = "indic" if "\u0900" <= ch <= "\u09ff" else "main"
                if cur and key != cur_key:
                    runs.append(cur); cur = ""
                cur_key, cur = key, cur + ch
            if cur:
                runs.append(cur)
            def run_font(run, sz):
                ff = _cy_font_for(run) or fontfile
                try:
                    return ImageFont.truetype(ff, sz) if ff else ImageFont.load_default()
                except Exception:
                    return ImageFont.load_default()
            size = max(9, int(h * 0.82))
            while size > 8:
                if sum(draw.textlength(r, font=run_font(r, size)) for r in runs) <= w * 0.98:
                    break
                size -= 2
            dark = sum(bg) / 3 > 140
            cx = x + 2
            for r in runs:
                fnt = run_font(r, size)
                draw.text((cx, y + (h - size) / 2 - 1), r,
                          fill=(15, 15, 15) if dark else (245, 245, 245), font=fnt)
                cx += draw.textlength(r, font=fnt)
        out = _cy_unique(_cy_outdir(), os.path.splitext(os.path.basename(path))[0] + "-edited.jpg")
        img.save(out, "JPEG", quality=94)
        self._out(job, out, preview_img=img)
        return {"msg": f"{len(boxes)} change(s) applied. Background colour and text size matched automatically."}

    # ---------- 10 Photo Print ----------
    def _tool_photoprint(self, job, opts):
        """Passport sheet. v2.84: Rotate/Crop applied first; Joint photo
        (two people side by side in one passport photo); sheet grid from
        passport_sheet's own layout so nothing overflows/cuts off."""
        path = self._files(opts)[0]
        size = str(opts.get("size") or "35x45")
        count = max(1, min(60, int(opts.get("count") or 8)))
        bg = str(opts.get("bg") or "white")
        sheet = str(opts.get("sheet") or "4x6")
        joint = str(opts.get("mode") or "single") == "joint"
        outdir = _cy_outdir()
        import passport_sheet
        spec = passport_sheet.SIZES[passport_sheet.normalize_size(size)]

        def person(p, prefix):
            img = _cy_adjust_img(load_print_image(p), opts, prefix)
            if bg != "none":
                img, _ok = self._bg_colour(img, bg)
            return img

        if joint:
            partner = self._files(opts, "photo2")[0]
            from PIL import Image, ImageDraw
            half = spec["w"] // 2
            left = _cy_cover_crop(person(path, ""), half, spec["h"])
            right = _cy_cover_crop(person(partner, "p2_"), spec["w"] - half, spec["h"])
            photo = Image.new("RGB", (spec["w"], spec["h"]), (255, 255, 255))
            photo.paste(left, (0, 0)); photo.paste(right, (half, 0))
            ImageDraw.Draw(photo).line([(half, 0), (half, spec["h"])],
                                       fill=(210, 210, 210), width=2)
            return self._passport_sheet_out(job, photo, size, count, sheet,
                                            outdir, "joint",
                                            f"{count} joint photo(s) (two people, {size})")
        if sheet == "4x6" and bg == "none":
            photo = _cy_cover_crop(_cy_adjust_img(load_print_image(path), opts),
                                   spec["w"], spec["h"])
            return self._passport_sheet_out(job, photo, size, count, sheet,
                                            outdir, "passport",
                                            f"{count} passport photo(s) ({size}), original background kept")
        if sheet == "4x6":
            src, tmp_src = path, None
            if _cy_adjust_active(opts):
                tmp_src = tempfile.mkdtemp(prefix="cyadj_")
                src = os.path.join(tmp_src, "adjusted.jpg")
                _cy_adjust_img(load_print_image(path), opts).save(src, "JPEG", quality=95)
            tmp = tempfile.mkdtemp(prefix="cypp_")
            try:
                sheets = passport_sheets(src, count, tmp, {**self._cfg, "passport_bg": bg},
                                         self._log, size, bg != "none")
                from PIL import Image
                for i, sp in enumerate(sheets):
                    out = _cy_unique(outdir, f"passport-sheet-{size}" + (f"-{i + 1}" if len(sheets) > 1 else "") + ".jpg")
                    shutil.copyfile(sp, out)
                    self._out(job, out, preview_img=Image.open(out) if i == 0 else None)
                return {"msg": f"{count} passport photo(s) ({size}) on {len(sheets)} 4×6 sheet(s), background {bg}. "
                               "Press Print result — it prints on 4×6 photo paper with a safe margin, nothing cut off."}
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                if tmp_src:
                    shutil.rmtree(tmp_src, ignore_errors=True)
        # A4 sheet: same photo size, grid computed for A4 at 300 dpi
        photo = _cy_cover_crop(person(path, ""), spec["w"], spec["h"])
        return self._passport_sheet_out(job, photo, size, count, sheet,
                                        outdir, "passport",
                                        f"{count} passport photo(s) ({size})")

    def _passport_sheet_out(self, job, photo, size, count, sheet, outdir, kind, label):
        from PIL import Image, ImageDraw
        if sheet == "4x6":
            imgs = _cy_passport_sheets_img(photo, size, count)
            for i, sheet_img in enumerate(imgs):
                out = _cy_unique(outdir, f"{kind}-sheet-{size}" + (f"-{i + 1}" if len(imgs) > 1 else "") + ".jpg")
                sheet_img.save(out, "JPEG", quality=94, dpi=(300, 300))
                self._out(job, out, preview_img=sheet_img if i == 0 else None)
            return {"msg": f"{label} on {len(imgs)} 4×6 sheet(s). "
                           "Press Print result — safe margin inside the printer area, nothing cut off."}
        W, H = 2480, 3508                       # A4 at 300 dpi
        margin, gap = 90, 36                    # 7.6 mm safe margin
        cols = max(1, (W - 2 * margin + gap) // (photo.width + gap))
        rows = max(1, (H - 2 * margin + gap) // (photo.height + gap))
        per = cols * rows
        sheets = -(-count // per)
        made = 0
        for si in range(sheets):
            sheet_img = Image.new("RGB", (W, H), (255, 255, 255))
            d = ImageDraw.Draw(sheet_img)
            for k in range(min(per, count - made)):
                r, c = divmod(k, cols)
                x = margin + c * (photo.width + gap)
                y = margin + r * (photo.height + gap)
                sheet_img.paste(photo, (x, y))
                d.rectangle([x, y, x + photo.width - 1, y + photo.height - 1],
                            outline=(190, 190, 190), width=2)
                made += 1
            out = _cy_unique(outdir, f"{kind}-a4-{size}" + (f"-{si + 1}" if sheets > 1 else "") + ".jpg")
            sheet_img.save(out, "JPEG", quality=94, dpi=(300, 300))
            self._out(job, out, preview_img=sheet_img if si == 0 else None)
        return {"msg": f"{label} on {sheets} A4 sheet(s) — {per} per sheet."}

    def _bg_colour(self, img, bg):
        white, ok = _cy_white_bg(img, self._log, self._cfg)
        if bg == "blue" and ok:
            from PIL import Image, ImageChops
            # recolour near-white background to the website's light blue (fast mask)
            r, g, b = white.split()
            near = ImageChops.darker(ImageChops.darker(r, g), b).point(
                lambda v: 255 if v > 242 else 0)
            white = Image.composite(Image.new("RGB", white.size, (214, 232, 250)), white, near)
        return white, ok

    # ---------- 11 Photo & Sign ----------
    def _tool_photosign(self, job, opts):
        path = self._files(opts)[0]
        kind = str(opts.get("kind") or "photo")
        w = max(20, int(opts.get("w") or 413))
        h = max(20, int(opts.get("h") or 531))
        target = max(5, int(opts.get("target_kb") or 20)) * 1024
        exact = bool(opts.get("exact", True))
        img = _cy_adjust_img(load_print_image(path), opts)   # v2.84 rotate/crop
        if kind == "sign":
            img = _cy_sign_clean(img)
            img = _cy_fit_canvas(img, w, h)
        else:
            if opts.get("white_bg", True):
                img, _ok = _cy_white_bg(img, self._log, self._cfg)
            img = _cy_cover_crop(img, w, h)
        data = _cy_jpeg_exact(img, target, exact=exact)
        out = _cy_unique(_cy_outdir(), f"{kind}-{w}x{h}.jpg")
        with open(out, "wb") as f:
            f.write(data)
        self._out(job, out, preview_img=img)
        return {"msg": f"{'Signature' if kind == 'sign' else 'Photo'} ready: {w}×{h} px, "
                       f"{len(data) / 1024:.1f} KB" + (" (exact)" if exact and len(data) == target else "") + "."}

    # ---------- 12 PAN Tool ----------
    def _tool_pan(self, job, opts):
        preset = str(opts.get("preset") or "protean")
        outdir = _cy_outdir()
        msgs = []
        if preset == "uti":
            pw, ph, pkb, sw, sh, skb = 213, 213, 30, 400, 200, 60
        else:
            pw, ph, pkb, sw, sh, skb = 197, 276, 20, 354, 157, 10
        photo_img = sign_img = None
        if opts.get("photo"):
            img = load_print_image(opts["photo"][0])
            img, _ok = _cy_white_bg(img, self._log, self._cfg)
            photo_img = _cy_cover_crop(img, pw, ph)
            data = _cy_jpeg_exact(photo_img, pkb * 1024, exact=False)
            out = _cy_unique(outdir, "pan-photo.jpg")
            with open(out, "wb") as f:
                f.write(data)
            self._out(job, out, preview_img=photo_img)
            msgs.append(f"photo {pw}×{ph} px, {len(data)//1024} KB (limit {pkb} KB)")
        if opts.get("sign"):
            img = _cy_sign_clean(load_print_image(opts["sign"][0]))
            if opts.get("sign_rotate"):
                img = img.rotate(-90, expand=True)
            sign_img = _cy_fit_canvas(img, sw, sh)
            data = _cy_jpeg_exact(sign_img, skb * 1024, exact=False)
            out = _cy_unique(outdir, "pan-signature.jpg")
            with open(out, "wb") as f:
                f.write(data)
            self._out(job, out)
            msgs.append(f"signature {sw}×{sh} px, {len(data)//1024} KB (limit {skb} KB)")
        if opts.get("form"):
            doc = _cy_open_pdf(opts["form"][0], opts.get("password") or "")
            page = doc[0]
            import io as _io
            def place(img, x_mm, y_mm, w_mm, h_mm):
                if img is None:
                    return
                buf = _io.BytesIO()
                img.save(buf, "JPEG", quality=92)
                rect = _cy_fitz().Rect(x_mm * 72 / 25.4, y_mm * 72 / 25.4,
                                       (x_mm + w_mm) * 72 / 25.4, (y_mm + h_mm) * 72 / 25.4)
                page.insert_image(rect, stream=buf.getvalue())
            place(photo_img, float(opts.get("photo_x") or 168), float(opts.get("photo_y") or 18), 25, 35)
            place(sign_img, float(opts.get("sign_x") or 150), float(opts.get("sign_y") or 58), 45, 20)
            extra = [f for f in (opts.get("extra") or []) if os.path.isfile(f)]
            if extra:
                more = _cy_any_to_doc(extra, opts.get("password") or "", self._log)
                doc.insert_pdf(more)
                more.close()
            target = max(100, int(opts.get("target_kb") or 300)) * 1024
            data, note = _cy_compress_doc(doc, target, self._log, self._prog(job))
            out = _cy_unique(outdir, "pan-form-ready.pdf")
            with open(out, "wb") as f:
                f.write(data)
            chk = _cy_open_pdf(out)
            self._out(job, out, preview_doc=chk)
            chk.close()
            doc.close()
            msgs.append(f"form with photo+sign placed, {len(data)//1024} KB ({note})")
        if not msgs:
            raise RuntimeError("Choose the photo, signature or form file first.")
        return {"msg": "PAN ready — " + "; ".join(msgs) + ".",
                "detail": "Check the preview: if photo/sign sit in the wrong box, move the X/Y sliders and run again."}

    # ---------- 17 QR Generator ----------
    def _tool_qr(self, job, opts):
        text = str(opts.get("text") or "").strip()
        if not text:
            raise RuntimeError("Type the text, link or UPI ID first.")
        from PIL import Image
        matrix = _cy_qr_matrix(text, str(opts.get("ecc") or "M"))
        n = len(matrix)
        border = 4
        scale = max(4, int(opts.get("scale") or 12))
        img = Image.new("RGB", ((n + 2 * border) * scale, (n + 2 * border) * scale), (255, 255, 255))
        px = img.load()
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    for dy in range(scale):
                        for dx in range(scale):
                            px[(x + border) * scale + dx, (y + border) * scale + dy] = (0, 0, 0)
        outdir = _cy_outdir()
        fmt = str(opts.get("format") or "png").lower()
        if fmt == "svg":
            out = _cy_unique(outdir, "qr-code.svg")
            with open(out, "w", encoding="utf-8") as f:
                f.write(_cy_qr_svg(matrix, border))
        else:
            out = _cy_unique(outdir, "qr-code." + ("jpg" if fmt == "jpg" else "png"))
            img.save(out, "JPEG" if fmt == "jpg" else "PNG", quality=95)
        self._out(job, out, preview_img=img)
        return {"msg": f"QR code ready ({fmt.upper()}). Scan the preview with a phone to check it."}

    # ---------- 18 Resume Maker ----------
    def _tool_resume(self, job, opts):
        d = opts.get("data") or {}
        if not str(d.get("name") or "").strip():
            raise RuntimeError("Type the person's name first.")
        template = max(1, min(10, int(opts.get("template") or 1)))
        outdir = _cy_outdir()
        doc = _cy_resume_doc(d, template)
        safe = re.sub(r"[^A-Za-z0-9 ]+", "", str(d["name"])).strip().replace(" ", "-") or "resume"
        pdf = _cy_unique(outdir, f"resume-{safe}.pdf")
        _cy_save_doc(doc, pdf)
        self._out(job, pdf, preview_doc=doc)
        doc.close()
        blocks = [(d["name"], "title")]
        if d.get("title"):
            blocks.append((d["title"], "normal"))
        contact = "  ·  ".join(x for x in [d.get("mobile"), d.get("email"), d.get("address")] if str(x or "").strip())
        if contact:
            blocks.append((contact, "small"))
        for label, key in (("Objective", "objective"), ("Education", "education"), ("Experience", "experience"),
                           ("Skills", "skills"), ("Languages", "languages"), ("Personal Details", "personal")):
            if str(d.get(key) or "").strip():
                blocks.append((label, "head"))
                blocks.append((str(d[key]), "normal"))
        docx = _cy_unique(outdir, f"resume-{safe}.docx")
        _cy_write_docx(docx, blocks)
        self._out(job, docx)
        settings = _cy_settings()
        resumes = settings.get("resumes") or {}
        mobile = re.sub(r"\D", "", str(d.get("mobile") or ""))[-10:]
        if mobile:
            resumes[mobile] = {"name": d["name"], "template": template, "data": d,
                               "saved": time.strftime("%Y-%m-%d %H:%M")}
            settings["resumes"] = resumes
            _cy_settings_save(settings)
        return {"msg": f"Resume ready (design {template}) — PDF + Word saved."
                       + (f" Find it again later by mobile {mobile}." if mobile else "")}

    def resume_find(self, mobile):
        mobile = re.sub(r"\D", "", str(mobile or ""))[-10:]
        rec = (_cy_settings().get("resumes") or {}).get(mobile)
        return {"ok": bool(rec), "record": rec,
                "msg": "" if rec else "No saved resume for this mobile number."}

    # ---------- 19 Bill Maker ----------
    def _tool_bill(self, job, opts):
        d = dict(opts.get("data") or {})
        items = [i for i in (d.get("items") or []) if str(i.get("name") or "").strip()]
        if not items:
            raise RuntimeError("Add at least one bill item.")
        d["items"] = items
        settings = _cy_settings()
        shop = settings.get("shop") or {}
        d.setdefault("shop", shop.get("name") or "Digital Seva Kendra")
        d.setdefault("shop_line", shop.get("line") or "rajeshshop.in")
        d.setdefault("gstin", shop.get("gstin") or "")
        if not d.get("bill_no"):
            settings["bill_counter"] = int(settings.get("bill_counter") or 0) + 1
            d["bill_no"] = str(settings["bill_counter"])
        rates = settings.get("rates") or {}
        for it in items:
            rates[str(it["name"]).strip()] = float(it.get("rate") or 0)
        settings["rates"] = rates
        _cy_settings_save(settings)
        total = sum(float(i.get("qty") or 0) * float(i.get("rate") or 0) for i in items)
        grand = total * (1 + float(d.get("gst_pct") or 0) / 100)
        qr_png = None
        upi = str(d.get("upi") or shop.get("upi") or "").strip()
        if upi:
            from urllib.parse import quote
            payload = (f"upi://pay?pa={quote(upi)}&pn={quote(str(d['shop']))}"
                       f"&am={grand:.2f}&cu=INR&tn={quote('Bill ' + str(d['bill_no']))}")
            qr_png = _cy_qr_png_bytes(payload, scale=8)
        template = max(1, min(10, int(opts.get("template") or 1)))
        doc, grand2 = _cy_bill_doc(d, template, qr_png)
        out = _cy_unique(_cy_outdir(), f"bill-{d['bill_no']}.pdf")
        _cy_save_doc(doc, out)
        self._out(job, out, preview_doc=doc)
        doc.close()
        return {"msg": f"Bill {d['bill_no']} ready — total ₹{grand2:,.2f}"
                       + (" with UPI QR for exactly this amount." if qr_png else ". Add your UPI ID in shop settings to print a payment QR.")}

    def shop_settings(self, save=None):
        settings = _cy_settings()
        if save is not None:
            settings["shop"] = save
            _cy_settings_save(settings)
            return {"ok": True, "msg": "Shop name/logo/UPI saved — every bill will use it."}
        return {"ok": True, "shop": settings.get("shop") or {},
                "rates": settings.get("rates") or {}}

    # ---------- 20 Screen Recording ----------
    def record_start(self, opts, job_id=""):
        if self._rec:
            return {"ok": False, "msg": "Recording is already running — press Stop first."}
        if not IS_WIN:
            return {"ok": False, "msg": "Screen recording needs Windows."}
        fps = max(5, min(15, int(opts.get("fps") or 10)))
        width = int(opts.get("width") or 1280)
        hide = opts.get("hide") or []
        out = _cy_unique(_cy_outdir(), "screen-recording.avi")
        state = {"stop": False, "out": out, "job": job_id, "frames": 0, "error": ""}
        self._rec = state

        def work():
            import io as _io
            from PIL import Image, ImageDraw, ImageGrab
            writer = None
            try:
                first = ImageGrab.grab()
                scale = width / first.width if first.width > width else 1.0
                w = int(first.width * scale) // 2 * 2
                h = int(first.height * scale) // 2 * 2
                writer = _CyAviWriter(out, w, h, fps)
                interval = 1.0 / fps
                deadline = time.time() + 30 * 60
                while not state["stop"] and time.time() < deadline:
                    t0 = time.time()
                    frame = ImageGrab.grab().convert("RGB")
                    if scale != 1.0:
                        frame = frame.resize((w, h))
                    if hide:
                        d = ImageDraw.Draw(frame)
                        for a in hide:
                            d.rectangle([float(a["x"]) / 100 * w, float(a["y"]) / 100 * h,
                                         (float(a["x"]) + float(a["w"])) / 100 * w,
                                         (float(a["y"]) + float(a["h"])) / 100 * h], fill=(0, 0, 0))
                    buf = _io.BytesIO()
                    frame.save(buf, "JPEG", quality=62)
                    writer.add(buf.getvalue())
                    state["frames"] += 1
                    wait = interval - (time.time() - t0)
                    if wait > 0:
                        time.sleep(wait)
            except Exception as e:
                state["error"] = str(e)
                self._log(f"Cyber Tools: screen recording failed — {e}")
            finally:
                if writer:
                    writer.close()
                self._log(f"Cyber Tools: recording saved {out} ({state['frames']} frames)")
                self._rec = None

        threading.Thread(target=work, daemon=True).start()
        self._log("Cyber Tools: screen recording started")
        return {"ok": True, "msg": "Recording… press Stop when finished. Private areas you marked stay black.",
                "out": out}

    def record_stop(self):
        if not self._rec:
            return {"ok": False, "msg": "No recording is running."}
        out = self._rec["out"]
        self._rec["stop"] = True
        for _ in range(40):
            if self._rec is None:
                break
            time.sleep(0.1)
        size = os.path.getsize(out) if os.path.exists(out) else 0
        return {"ok": True, "msg": f"Recording saved ({size // 1024} KB). No sound — picture only.",
                "outputs": [{"path": out, "name": os.path.basename(out), "size": size}]}

    def _tool_record(self, job, opts):
        # Recording is start/stop from the page; this job form is not used.
        raise RuntimeError("Use the Start / Stop recording buttons.")


def _cy_page_range(text, total):
    pages = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a, b = int(a), int(b)
            pages.extend(range(min(a, b), max(a, b) + 1))
        else:
            pages.append(int(part))
    sel = [p - 1 for p in pages if 1 <= p <= total]
    if not sel:
        raise RuntimeError(f"Page range is outside this PDF (1–{total}).")
    return sel


def _cy_cover_crop(img, w, h):
    """Centre-crop to the exact aspect, then resize to exact pixels."""
    from PIL import Image
    img = img.convert("RGB")
    target = w / h
    cur = img.width / img.height
    if cur > target:
        nw = int(img.height * target)
        x = (img.width - nw) // 2
        img = img.crop((x, 0, x + nw, img.height))
    elif cur < target:
        nh = int(img.width / target)
        y = max(0, int((img.height - nh) * 0.32))   # keep the face (upper part), not dead centre
        img = img.crop((0, y, img.width, y + nh))
    return img.resize((w, h), Image.LANCZOS)


def _cy_fit_canvas(img, w, h):
    """Whole image fitted inside exact pixels on white (signatures)."""
    from PIL import Image
    img = img.convert("RGB")
    scale = min(w / img.width, h / img.height)
    nw, nh = max(1, int(img.width * scale)), max(1, int(img.height * scale))
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    canvas.paste(img.resize((nw, nh), Image.LANCZOS), ((w - nw) // 2, (h - nh) // 2))
    return canvas


def _cy_qr_png_bytes(text, scale=8, border=4):
    from PIL import Image
    import io as _io
    matrix = _cy_qr_matrix(text, "M")
    n = len(matrix)
    img = Image.new("RGB", ((n + 2 * border) * scale, (n + 2 * border) * scale), (255, 255, 255))
    px = img.load()
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                for dy in range(scale):
                    for dx in range(scale):
                        px[(x + border) * scale + dx, (y + border) * scale + dy] = (0, 0, 0)
    buf = _io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _cy_qr_svg(matrix, border=4):
    n = len(matrix)
    size = n + 2 * border
    rects = "".join(f'<rect x="{x + border}" y="{y + border}" width="1" height="1"/>'
                    for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">'
            f'<rect width="{size}" height="{size}" fill="#fff"/><g fill="#000">{rects}</g></svg>')


"""Compact pure-Python QR Code encoder (ISO/IEC 18004), written from the spec.

Byte mode (UTF-8), error-correction levels M and Q, versions 1-10
(smallest fitting version chosen automatically). No imports at all.

    qr_matrix(text, ecc='M') -> list[list[bool]]   True = dark, no quiet zone
    qr_svg(text, ecc='M', scale=10, border=4) -> str
"""

# Per version (1-10) and ECC level: (ecc codewords per block,
# ((block count, data codewords per block), ...)) for block groups 1[, 2].
_BLOCKS = {
    1:  {"M": (10, ((1, 16),)),        "Q": (13, ((1, 13),))},
    2:  {"M": (16, ((1, 28),)),        "Q": (22, ((1, 22),))},
    3:  {"M": (26, ((1, 44),)),        "Q": (18, ((2, 17),))},
    4:  {"M": (18, ((2, 32),)),        "Q": (26, ((2, 24),))},
    5:  {"M": (24, ((2, 43),)),        "Q": (18, ((2, 15), (2, 16)))},
    6:  {"M": (16, ((4, 27),)),        "Q": (24, ((4, 19),))},
    7:  {"M": (18, ((4, 31),)),        "Q": (18, ((2, 14), (4, 15)))},
    8:  {"M": (22, ((2, 38), (2, 39))), "Q": (22, ((4, 18), (2, 19)))},
    9:  {"M": (22, ((3, 36), (2, 37))), "Q": (20, ((4, 16), (4, 17)))},
    10: {"M": (26, ((4, 43), (1, 44))), "Q": (24, ((6, 19), (2, 20)))},
}
_ALIGN = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30),
          6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42), 9: (6, 26, 46),
          10: (6, 28, 50)}
_REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}
_FORMAT_ECC_BITS = {"M": 0b00, "Q": 0b11}  # format-information ECC indicator

# GF(256) with primitive polynomial x^8+x^4+x^3+x^2+1 (0x11D), generator 2.
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a, b):
    return 0 if a == 0 or b == 0 else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree):
    """Coefficients (highest degree first, leading 1 dropped) of
    prod_{i=0}^{degree-1} (x - alpha^i)."""
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef                                # coef * x
            nxt[j + 1] ^= _gf_mul(coef, _GF_EXP[i])       # coef * alpha^i
        poly = nxt
    return poly[1:]


def _rs_ecc(data, gen):
    """Reed-Solomon parity: remainder of data * x^len(gen) divided by the
    generator polynomial whose dropped-leading coefficients are gen."""
    rem = [0] * len(gen)
    for byte in data:
        factor = byte ^ rem.pop(0)
        rem.append(0)
        if factor:
            for i, coef in enumerate(gen):
                rem[i] ^= _gf_mul(coef, factor)
    return rem


def _data_capacity(version, ecc):
    """Number of data codewords."""
    return sum(count * size for count, size in _BLOCKS[version][ecc][1])


def _byte_capacity(version, ecc):
    """Max payload bytes: 4-bit mode + count field (8 bits up to v9,
    16 bits at v10) + 8 bits per byte must fit the data codewords."""
    count_bits = 8 if version <= 9 else 16
    return (_data_capacity(version, ecc) * 8 - 4 - count_bits) // 8


def _encode_codewords(payload, version, ecc):
    """Payload bytes -> interleaved data+ECC codewords plus remainder bits,
    as a flat list of bits (ints 0/1)."""
    capacity = _data_capacity(version, ecc)
    bits = []

    def put(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)                                        # byte mode
    put(len(payload), 8 if version <= 9 else 16)          # character count
    for byte in payload:
        put(byte, 8)
    put(0, min(4, capacity * 8 - len(bits)))              # terminator
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        codewords.append(byte)
    pad = 0
    while len(codewords) < capacity:                      # pad bytes EC 11 ...
        codewords.append(0xEC if pad % 2 == 0 else 0x11)
        pad += 1

    ecc_len, groups = _BLOCKS[version][ecc]
    gen = _rs_generator(ecc_len)
    blocks, pos = [], 0
    for count, size in groups:
        for _ in range(count):
            block = codewords[pos:pos + size]
            pos += size
            blocks.append((block, _rs_ecc(block, gen)))
    out = []
    for i in range(max(len(b) for b, _ in blocks)):       # interleave data
        for block, _ in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ecc_len):                              # interleave ECC
        for _, parity in blocks:
            out.append(parity[i])
    result = []
    for byte in out:
        for i in range(7, -1, -1):
            result.append((byte >> i) & 1)
    result.extend([0] * _REMAINDER_BITS[version])
    return result


def _format_bits(ecc, mask):
    """15-bit format information: 5 data bits + 10 BCH bits, XOR-masked."""
    data = (_FORMAT_ECC_BITS[ecc] << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version):
    """18-bit version information (versions >= 7): 6 bits + 12 BCH bits."""
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (version << 12) | rem


def _base_matrix(version):
    """Function patterns drawn; returns (matrix, is_function) grids."""
    size = 17 + 4 * version
    m = [[False] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def set_fn(x, y, dark):
        m[y][x] = dark
        fn[y][x] = True

    for i in range(size):                                 # timing patterns
        set_fn(6, i, i % 2 == 0)
        set_fn(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # finder + separator
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    dist = max(abs(dx), abs(dy))
                    set_fn(x, y, dist != 2 and dist != 4)
    centers = _ALIGN[version]                             # alignment patterns
    for cy in centers:
        for cx in centers:
            if (cx, cy) in ((6, 6), (6, size - 7), (size - 7, 6)):
                continue                                  # overlaps a finder
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_fn(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    for i in range(6):                                    # reserve format info
        set_fn(8, i, False)
        set_fn(i, 8, False)
    set_fn(8, 7, False)
    set_fn(8, 8, False)
    set_fn(7, 8, False)
    for i in range(8):
        set_fn(size - 1 - i, 8, False)
    for i in range(7):
        set_fn(8, size - 1 - i, False)
    set_fn(8, size - 8, True)                             # dark module
    if version >= 7:                                      # version information
        bits = _version_bits(version)
        for i in range(18):
            dark = ((bits >> i) & 1) == 1
            set_fn(size - 11 + i % 3, i // 3, dark)
            set_fn(i // 3, size - 11 + i % 3, dark)
    return m, fn


def _place_data(m, fn, bits):
    size = len(m)
    idx = 0
    upward = True
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5                                     # skip timing column
        for vert in range(size):
            y = size - 1 - vert if upward else vert
            for x in (right, right - 1):
                if not fn[y][x]:
                    m[y][x] = bits[idx] == 1
                    idx += 1
        upward = not upward
        right -= 2
    if idx != len(bits):
        raise AssertionError("data bits do not fill the symbol")


def _mask_bit(mask, r, c):
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _draw_format(m, ecc, mask):
    size = len(m)
    bits = _format_bits(ecc, mask)

    def bit(i):
        return ((bits >> i) & 1) == 1

    for i in range(6):
        m[i][8] = bit(i)
    m[7][8] = bit(6)
    m[8][8] = bit(7)
    m[8][7] = bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    for i in range(8):
        m[8][size - 1 - i] = bit(i)
    for i in range(8, 15):
        m[size - 15 + i][8] = bit(i)
    m[size - 8][8] = True                                 # dark module


def _penalty(m):
    size = len(m)
    lines = list(m) + [[m[r][c] for r in range(size)] for c in range(size)]
    score = 0
    for line in lines:                                    # rule 1: long runs
        run, color = 1, line[0]
        for cell in line[1:]:
            if cell == color:
                run += 1
            else:
                if run >= 5:
                    score += run - 2                      # 3 + (run - 5)
                run, color = 1, cell
        if run >= 5:
            score += run - 2
    for r in range(size - 1):                             # rule 2: 2x2 blocks
        for c in range(size - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    pat_a = [True, False, True, True, True, False, True,
             False, False, False, False]
    pat_b = pat_a[::-1]
    for line in lines:                                    # rule 3: finder-like
        for i in range(size - 10):
            window = line[i:i + 11]
            if window == pat_a or window == pat_b:
                score += 40
    dark = sum(sum(row) for row in m)                     # rule 4: balance
    percent = dark * 100.0 / (size * size)
    lower = int(percent // 5) * 5
    upper = lower + 5
    score += int(min(abs(lower - 50), abs(upper - 50)) // 5) * 10
    return score


def _cy_qr_matrix(text, ecc="M"):
    """Encode text as a QR symbol. Returns rows of booleans (True = dark),
    without quiet zone. Byte mode, UTF-8; ecc is 'M' or 'Q'; the smallest
    version in 1-10 that fits is used. Raises ValueError for a bad ecc
    level or text exceeding version 10 capacity."""
    if ecc not in _FORMAT_ECC_BITS:
        raise ValueError("ecc must be 'M' or 'Q', got %r" % (ecc,))
    if not isinstance(text, str):
        raise TypeError("text must be str, got %s" % type(text).__name__)
    payload = text.encode("utf-8")
    version = None
    for v in range(1, 11):
        if len(payload) <= _byte_capacity(v, ecc):
            version = v
            break
    if version is None:
        raise ValueError(
            "text is %d UTF-8 bytes; version 10-%s holds at most %d bytes"
            % (len(payload), ecc, _byte_capacity(10, ecc)))
    bits = _encode_codewords(payload, version, ecc)
    base, fn = _base_matrix(version)
    _place_data(base, fn, bits)
    best, best_score = None, None
    for mask in range(8):
        cand = [row[:] for row in base]
        for r in range(len(cand)):
            for c in range(len(cand)):
                if not fn[r][c] and _mask_bit(mask, r, c):
                    cand[r][c] = not cand[r][c]
        _draw_format(cand, ecc, mask)
        score = _penalty(cand)
        if best_score is None or score < best_score:
            best, best_score = cand, score
    return best


def _cy_qr_svg_full(text, ecc="M", scale=10, border=4):
    """Encode text as a standalone SVG string. scale = pixels per module,
    border = quiet-zone width in modules."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    if border < 0:
        raise ValueError("border must be >= 0")
    m = qr_matrix(text, ecc)
    size = len(m)
    dim = size + 2 * border
    path = "".join(
        "M%d %dh1v1h-1z" % (c + border, r + border)
        for r in range(size) for c in range(size) if m[r][c])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d"><rect width="100%%" height="100%%" fill="#fff"/>'
        '<path d="%s" fill="#000"/></svg>'
        % (dim * scale, dim * scale, dim, dim, path))


class Api:
    """Methods the page can call (window.pywebview.api.*). Attributes start with _ so pywebview does not expose them."""
    def __init__(self, cfg, agent, st, wa, mirror):
        self._cfg, self._agent, self._st, self._wa, self._mirror = cfg, agent, st, wa, mirror
        self._on_quit = None
        wa.payload_fn = self._wa_payload; mirror.on_prices = wa.push_cfg
        self._sync_lock = threading.Lock(); self._syncing = False; self._sync_err = ""
        self._tools = {"checking": False, "installing": "", "items": [], "msg": "", "error": ""}
        self._tools_lock = threading.Lock()
        threading.Thread(target=self._report_loop, daemon=True).start()          # nightly report to the owner's number
        wa.tg_fn = self._tg_payload; wa.on_tgcmd = self._tg_command; wa.on_tgowner = self._tg_owner_linked
        if not self._cfg.get("tg_pin"): self._cfg["tg_pin"] = self._new_pin(); save_cfg(self._cfg)
        threading.Thread(target=self._tg_alert_loop, daemon=True).start()        # alerts to the owner's Telegram
        self._window = None
        self._wifi = WifiShare(st.log); self._wifi.start()   # v2.35 Wi-Fi Share + v2.36 customer QR page
        self._wifi.on_url_change = lambda: self._wa.push_cfg()   # wifi_send URL -> bot -> presence heartbeat
        self._wa.push_cfg()
        self._pp_preview_done = set(); self._pp_preview_tries = {}; self._pp_bg_applied = {}; self._pp_prebuilt = set()   # V2.73 order id -> (override at, remove) last previewed
        threading.Thread(target=self._pp_preview_loop, daemon=True).start()      # V2.18 WhatsApp passport preview -> customer confirmation

    def quit_app(self):
        if self._on_quit: self._on_quit()
        return True


    # ---- Wi-Fi Share (v2.35) ----
    def wifi_discover(self):
        return self._wifi.discover()

    def wifi_pick_files(self):
        return self._wifi.pick_files(self._window)

    def wifi_send(self, ip, port=WIFI_TCP_PORT):
        return self._wifi.send(ip, port)

    def wifi_state(self):
        return self._wifi.state()

    def wifi_respond(self, pid, accept):
        return self._wifi.respond(pid, accept)

    def wifi_open_folder(self):
        return self._wifi.open_folder()

    def wifi_customer_decide(self, rid, accept):
        return self._wifi.cust_decide(rid, bool(accept))

    def wifi_customer_new_qr(self):
        return self._wifi.rotate_customer_token()

    def wifi_open_customer_folder(self):
        return self._wifi.open_customer_folder()


    # ---- Cyber Tools (v2.42): 20 offline counter tools ----
    def _cyber(self):
        if getattr(self, "_cyber_tools", None) is None:
            self._cyber_tools = CyberTools(self._cfg, self._st.log)
        return self._cyber_tools

    def cyber_pick(self, multiple=True):
        paths = None
        if self._window is not None:
            try:
                import webview
                dlg = getattr(webview, "OPEN_DIALOG", None)
                if dlg is None:
                    dlg = webview.FileDialog.OPEN
                paths = self._window.create_file_dialog(dlg, allow_multiple=bool(multiple))
            except Exception as e:
                self._st.log(f"Cyber Tools: file dialog failed ({e})")
        if not paths:
            try:
                import tkinter
                from tkinter import filedialog
                root = tkinter.Tk()
                root.withdraw()
                root.attributes("-topmost", True)
                paths = (filedialog.askopenfilenames(title="Choose file(s)") if multiple
                         else [filedialog.askopenfilename(title="Choose file")])
                root.destroy()
            except Exception:
                paths = None
        files = [{"path": str(p), "name": os.path.basename(str(p)),
                  "size": os.path.getsize(str(p))} for p in (paths or []) if p and os.path.isfile(str(p))]
        return {"ok": bool(files), "files": files}

    def cyber_drop(self, name, b64):
        """v2.86 drag-and-drop: the webview gives no real path for a dropped
        file, so JS sends its bytes; save a copy and hand back its path."""
        try:
            import base64 as _b64
            safe = os.path.basename(str(name or "dropped-file"))
            safe = re.sub(r"[^A-Za-z0-9._ ()\[\]-]", "_", safe)[:120] or "dropped-file"
            data = _b64.b64decode(str(b64 or ""), validate=False)
            if not data:
                return {"ok": False, "msg": "Dropped file was empty."}
            if len(data) > 60 * 1024 * 1024:
                return {"ok": False, "msg": "File is over 60 MB — use Choose file(s) for big files."}
            folder = os.path.join(_cy_outdir(), "dropped")
            os.makedirs(folder, exist_ok=True)
            dest = _cy_unique(folder, safe)
            with open(dest, "wb") as f:
                f.write(data)
            return {"ok": True, "file": {"path": dest, "name": os.path.basename(dest),
                                         "size": len(data)}}
        except Exception as e:
            return {"ok": False, "msg": "Drop failed: " + str(e)[:140]}

    def cyber_start(self, tool, opts):
        return self._cyber().start(str(tool), opts if isinstance(opts, dict) else {})

    def cyber_job(self, jid):
        return self._cyber().job_state(str(jid))

    def cyber_cancel(self, jid):
        return self._cyber().cancel(str(jid))

    def cyber_print(self, path, printer, colour=True, duplex=False, copies=1):
        def go():
            try:
                base = os.path.basename(str(path)).lower()
                if base.startswith(("passport-sheet-", "joint-sheet-")):
                    # v2.84: passport sheets go to 4x6 photo paper (GDI
                    # safe-margin path), not shrunk onto A4
                    print_one({"copies": max(1, int(copies or 1)), "paper": "4x6"},
                              str(path), os.path.basename(str(path)), None,
                              "passport", str(printer), self._st.log)
                else:
                    print_one({"copies": max(1, int(copies or 1)), "duplex": bool(duplex), "paper": "A4"},
                              str(path), os.path.basename(str(path)), None,
                              "color" if colour else "bw", str(printer), self._st.log)
                self._st.log(f"Cyber Tools: printed {os.path.basename(str(path))} on {printer}")
            except Exception as e:
                self._st.log(f"Cyber Tools: print FAILED — {e}")
        threading.Thread(target=go, daemon=True).start()
        return {"ok": True, "msg": "Printing… watch the printer. (Log shows if anything fails.)"}

    def cyber_open(self, path):
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def cyber_open_folder(self, path):
        return self.cyber_open(os.path.dirname(str(path)) or _cy_outdir())

    def _cy_dialog(self, kind, **kw):
        """Native save/folder dialog (pywebview, tkinter fallback)."""
        if self._window is not None:
            try:
                import webview
                dlg = getattr(webview, kind + "_DIALOG", None)
                if dlg is None:
                    dlg = getattr(webview.FileDialog, kind)
                r = self._window.create_file_dialog(dlg, **kw)
                if r:
                    return str(r[0]) if isinstance(r, (list, tuple)) else str(r)
                return ""
            except Exception as e:
                self._st.log(f"Cyber Tools: {kind.lower()} dialog failed ({e})")
        try:
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk(); root.withdraw()
            root.attributes("-topmost", True)
            if kind == "SAVE":
                r = filedialog.asksaveasfilename(
                    title="Save result as", initialdir=kw.get("directory") or "",
                    initialfile=kw.get("save_filename") or "")
            else:
                r = filedialog.askdirectory(title="Choose folder to save in")
            root.destroy()
            return r or ""
        except Exception:
            return ""

    def cyber_save_as(self, path):
        """v2.84 Save / Download button: copy one result where the owner
        chooses (the automatic copy in Downloads\\RajeshCyberTools stays)."""
        src = str(path or "")
        if not os.path.isfile(src):
            return {"ok": False, "msg": "Result file not found — run the tool again."}
        dest = self._cy_dialog("SAVE", directory=os.path.dirname(src),
                               save_filename=os.path.basename(src))
        if not dest:
            return {"ok": False, "msg": "Save cancelled."}
        try:
            if os.path.abspath(dest) != os.path.abspath(src):
                shutil.copyfile(src, dest)
            self._st.log(f"Cyber Tools: saved copy -> {dest}")
            return {"ok": True, "msg": "Saved: " + dest}
        except Exception as e:
            return {"ok": False, "msg": "Could not save: " + str(e)[:140]}

    def cyber_save_all(self, paths):
        """v2.84 Save all: copy every result into one chosen folder."""
        files = [str(p) for p in (paths or []) if os.path.isfile(str(p))]
        if not files:
            return {"ok": False, "msg": "No result files to save."}
        folder = self._cy_dialog("FOLDER")
        if not folder:
            return {"ok": False, "msg": "Save cancelled."}
        try:
            for f in files:
                dest = _cy_unique(folder, os.path.basename(f))
                if os.path.abspath(dest) != os.path.abspath(f):
                    shutil.copyfile(f, dest)
            self._st.log(f"Cyber Tools: saved {len(files)} file(s) -> {folder}")
            return {"ok": True, "msg": f"{len(files)} file(s) saved in {folder}"}
        except Exception as e:
            return {"ok": False, "msg": "Could not save: " + str(e)[:140]}

    def cyber_photo_preview(self, path, opts):
        """v2.84 live preview for Rotate/Crop controls."""
        try:
            img = _cy_adjust_img(load_print_image(str(path)), opts or {})
            return {"ok": True, "preview": _cy_preview_uri(img, 920)}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:200]}

    def cyber_scanners(self):
        try:
            return {"ok": True, "scanners": self._cyber().scanners()}
        except Exception as e:
            self._st.log(f"Cyber Tools: scanner search failed — {e}")
            return {"ok": False, "msg": str(e), "scanners": []}

    def cyber_scan_page(self, opts):
        try:
            return self._cyber().scan_page(opts or {})
        except Exception as e:
            self._st.log(f"Cyber Tools: scan FAILED — {e}")
            return {"ok": False, "msg": str(e)}

    def cyber_pdf_words(self, path, page=0, password=""):
        try:
            return self._cyber().pdf_words(str(path), page, password or "")
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def cyber_image_preview(self, path):
        try:
            return self._cyber().image_preview(str(path))
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def cyber_preview(self, path, password=""):
        """v2.85 universal Preview: PDF page 1 / image, for every tool."""
        path=str(path or "")
        if not os.path.isfile(path):
            return {"ok": False, "msg": "Choose a file first, then press Preview."}
        try:
            ext=os.path.splitext(path)[1].lower()
            if ext==".pdf":
                fitz=_cy_fitz(); doc=fitz.open(path)
                if doc.needs_pass and not doc.authenticate(password or ""):
                    return {"ok": False, "msg": "This PDF is password protected — type its password in the tool, then press Preview."}
                page=doc[0]; pix=page.get_pixmap(matrix=fitz.Matrix(1.4,1.4))
                import io as _io
                from PIL import Image as _Im
                img=_Im.open(_io.BytesIO(pix.tobytes("png"))).convert("RGB")
                return {"ok": True, "preview": _cy_preview_uri(img,920),
                        "msg": f"Preview — page 1 of {len(doc)} · {os.path.basename(path)}"}
            if ext in (".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff"):
                img=load_print_image(path)
                return {"ok": True, "preview": _cy_preview_uri(img,920),
                        "msg": f"Preview — {img.width}×{img.height} · {os.path.basename(path)}"}
            return {"ok": False, "msg": "Preview works for PDF and photo files. Use Open for this file type."}
        except Exception as e:
            return {"ok": False, "msg": "Preview failed: "+str(e)[:160]}

    def cyber_ocr(self, path):
        try:
            return self._cyber().ocr_words(str(path))
        except Exception as e:
            self._st.log(f"Cyber Tools: OCR failed — {e}")
            return {"ok": False, "msg": str(e)}

    def cyber_resume_find(self, mobile):
        return self._cyber().resume_find(mobile)

    def cyber_shop(self, save=None):
        return self._cyber().shop_settings(save if isinstance(save, dict) else None)

    def cyber_record_start(self, opts):
        return self._cyber().record_start(opts or {})

    def cyber_record_stop(self):
        return self._cyber().record_stop()

    def _on_printers(self):
        a, c = self._agent, self._cfg
        if not a.printers: return
        names = {p["name"] for p in a.printers}
        missing = [k for k in c["roles"] if not c["roles"].get(k) or c["roles"][k] not in names]
        if not missing: return
        def go():
            sug = suggest_profiles(a.printers)
            changed = False
            for k in missing:
                if sug.get(k) and c["roles"].get(k) != sug[k]:
                    c["roles"][k] = sug[k]; c.setdefault("profiles_auto", {})[k] = True; changed = True
            if changed:
                save_cfg(c); self._st.log("Printer profiles auto-detected from Windows capabilities - check Printers & Rules, change any once if needed.")
        threading.Thread(target=go, daemon=True).start()

    def auto_detect(self):
        """Re-run capability detection; fills empty/missing profiles only (owner choices stay)."""
        a, c = self._agent, self._cfg
        if not a.printers: a.printers = list_printers()
        caps = printer_capabilities(force=True)
        sug = suggest_profiles(a.printers, caps)
        names = {p["name"] for p in a.printers}; filled = []
        for k, v in sug.items():
            if v and (not c["roles"].get(k) or c["roles"][k] not in names):
                c["roles"][k] = v; c.setdefault("profiles_auto", {})[k] = True; filled.append(ROLE_TITLE[k])
        save_cfg(c)
        if not caps:
            return {"msg": "Could not read printer capabilities from Windows - your saved choices are unchanged."}
        return {"msg": ("Auto-detected: " + ", ".join(filled)) if filled else "Profiles already set - nothing changed. Your choices stay."}

    def _thumbs_for(self, o):
        """Up to 4 real preview thumbnails (data URIs, '' while loading/unsupported).
        Async + disk-cached; a failure retries after 45 s instead of sticking forever."""
        files = (o.get("files") or [])[:4]
        if not files or o.get("status") in ("rejected",): return []
        paths = P2P.paths(o["id"]) if o.get("p2p") else []
        out = []
        for i, f in enumerate(files):
            name = f.get("name") or ""
            local = paths[i] if i < len(paths) and paths[i] and os.path.exists(paths[i]) else ""
            identity = f.get("id") or local or (o["id"] + ":" + str(i))
            key = _thumb_key(identity)
            with _THUMB_LOCK:
                hit = _THUMB_CACHE.get(key)
                busy = key in _THUMB_BUSY
                retry_at = _THUMB_FAIL.get(key, 0)
            if hit:
                out.append(hit); continue
            disk = _thumb_disk_get(key)
            if disk:
                with _THUMB_LOCK: _THUMB_CACHE[key] = disk
                out.append(disk); continue
            out.append("")
            if busy or time.time() < retry_at: continue
            with _THUMB_LOCK: _THUMB_BUSY.add(key)
            def fetch(key=key, f=f, name=name, local=local, oid=o["id"], fi=i):
                raw = None; tmp = ""
                try:
                    if local:
                        raw = make_thumb_bytes(local, name or local)
                        threading.Thread(target=lambda: render_viewer_page(local, name or local, 0, 800),
                                         daemon=True).start()          # warm viewer first page
                    elif f.get("id"):
                        # v2.28: the queue already downloads the file for its thumbnail —
                        # keep that copy in the viewer cache (10 min, then deleted) and
                        # pre-render page 1, so Preview opens instantly, no re-download.
                        cache = getattr(self, "_viewer_cache", None)
                        if cache is None: cache = self._viewer_cache = {}
                        hit = cache.get((str(oid), fi))
                        if hit and os.path.exists(hit[0]):
                            raw = make_thumb_bytes(hit[0], name)
                        else:
                            tmp = tempfile.mkdtemp(prefix="viewer_")
                            safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name) or "file"
                            dest = os.path.join(tmp, safe); download(self._cfg, f["id"], dest)
                            cache[(str(oid), fi)] = (dest, tmp)
                            tm = threading.Timer(600, self._viewer_evict, args=((str(oid), fi),))
                            tm.daemon = True; tm.start(); tmp = ""     # owned by viewer cache now
                            raw = make_thumb_bytes(dest, name)
                            threading.Thread(target=lambda: render_viewer_page(dest, name, 0, 800),
                                             daemon=True).start()
                except Exception:
                    raw = None
                finally:
                    if tmp: shutil.rmtree(tmp, ignore_errors=True)   # failed copy never lingers
                with _THUMB_LOCK:
                    _THUMB_BUSY.discard(key)
                    if raw:
                        if len(_THUMB_CACHE) > 160: _THUMB_CACHE.clear()
                        _THUMB_CACHE[key] = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
                        _THUMB_FAIL.pop(key, None)
                    else:
                        _THUMB_FAIL[key] = time.time() + 45
                if raw: _thumb_disk_put(key, raw)
            threading.Thread(target=fetch, daemon=True).start()
        return out

    def _thumb_for(self, o):
        t = self._thumbs_for(o)
        return t[0] if t else ""

    def _queue(self):
        with self._st.lock: local = dict(self._st.jobs)
        out = []
        day0 = ist_day_start_ms()
        orders = [o for o in list(self._mirror.orders) + P2P.list_public()
                  if o.get("status") not in ("printed", "rejected") or (o.get("created_at") or 0) >= day0]
        for o in sorted(orders, key=queue_priority_key):   # newest active first, finished at the bottom, yesterday's finished auto-cleared
            files = o.get("files") or []
            if o.get("status") in ("printed", "rejected"):
                for f in files: _thumb_forget(f.get("id") or "")
            thumbs = self._thumbs_for(o) if o.get("status") not in ("printed", "rejected") else []
            out.append({"id": o["id"], "source": o.get("source") or "web", "token": o.get("token") or "", "name": o.get("name") or "",
                        "phone": o.get("wa_number") or o.get("phone") or "", "status": o.get("status") or "", "color": int(o.get("color") or 0),
                        "copies": int(o.get("copies") or 1), "amount": o.get("amount") or 0, "paper": o.get("paper") or "A4",
                        "pages": sum(int(f.get("pages") or 0) for f in files), "pay_status": o.get("pay_status") or "", "pay_method": o.get("pay_method") or "",
                        "created_at": o.get("created_at") or 0, "note": o.get("note") or "", "has_files": bool(files), "p2p": bool(o.get("p2p")),
                        "pay_ref": o.get("pay_ref") or "", "local": (local.get(o["id"]) or ("", ""))[1],
                        "kind": order_kind(o), "wa_state": (lambda op: {"size_pending": bool(op.get("size_pending")), "bg_pending": bool(op.get("bg_pending"))})(_pp_order_opts(o)), "file_count": len(files), "photos": passport_counts(o)[0] if order_kind(o) == "passport" else 0, "sheets": passport_counts(o)[1] if order_kind(o) == "passport" else 0,
                        "file_name": (files[0].get("name") or "") if files else "", "thumb": thumbs[0] if thumbs else "", "thumbs": thumbs, "file_exts": [ext(f.get("name") or "").upper()[:4] for f in files[:4]]})
        return out

    def get_state(self):
        a, c, st, m = self._agent, self._cfg, self._st, self._mirror
        ensure_counter_bridge(c, st.log)          # bridge down at start must not leave the Counter tab dead
        with st.lock:
            log = list(st.lines)[-100:]
        return {"conn": st.conn, "sync_text": ago(a.last_ok), "syncing": self._syncing, "sync_err": self._sync_err, "shop": a.shop, "site": c["site"].replace("https://", "").replace("http://", "").rstrip("/"),
                "site_full": c["site"], "key": c["key"], "gemini_key": read_config_env("GEMINI_API_KEY"), "ocr_mode": (read_config_env("OCR_MODE") or "auto").lower(), "startup": bool(c["startup"]), "open_counter": bool(c.get("open_counter")),
                "has_key": bool(c["key"]), "paused": a.paused, "photo_fit": c.get("photo_fit") or PHOTO_FIT,
                "counter_url": counter_url(c), "printers": a.printers, "roles": c["roles"], "profiles_auto": c.get("profiles_auto") or {}, "log": log,
                "update": self.nc_update_status(), "tray_error": getattr(st, "tray_error", ""), "queue": self._queue(), "flags": m.flags, "stats": m.stats if (m.stats or {}).get("_day") == ist_day_start_ms() else {}, "server_ok": m.ok, "server_err": m.err,
                "wa": self._wa.view(), "wa_site": m.wa_site, "wa_cfg": self._wa_cfg_view(), "tg": self._tg_view(),
                "p2p": {"enabled": P2P.enabled, "state": P2P.status_state(), "url": p2p_receiver_url() if P2P.enabled else ""},
                "prefs": {k: c.get(k, DEFAULTS.get(k)) for k in PREFS}}

    # ---- printers / rules (unchanged behaviour)
    def set_role(self, role, name):
        if role in self._cfg["roles"]:
            self._cfg["roles"][role] = name or ""
            self._cfg.setdefault("profiles_auto", {}).pop(role, None)   # owner's choice wins over auto-detect
            save_cfg(self._cfg)
        return True

    def toggle_pause(self):
        a = self._agent; a.paused = not a.paused
        if a.paused: self._st.conn = "paused"
        else: a.wake.set()
        return a.paused

    def set_photo_fit(self, v):
        global PHOTO_FIT
        if v in ("contain", "cover"):
            PHOTO_FIT = v; self._cfg["photo_fit"] = v; save_cfg(self._cfg)
        return True

    def save_all(self):
        save_cfg(self._cfg); self._st.log("Settings saved."); return True

    def set_pref(self, key, value):
        rule = PREFS.get(key)
        if rule is None: return False
        if rule is bool: value = bool(value)
        elif rule is str: value = str(value or "").strip()[:3]
        elif value not in rule: return False
        self._cfg[key] = value; save_cfg(self._cfg)
        PRINT_OPTS.update({k: self._cfg.get(k, "") for k in PRINT_KEYS})
        if key == "p2p_receiver": P2P.enabled = bool(value); self._st.log("P2P receiver: " + ("ON (customer files go straight to this PC)" if value else "OFF"))
        if key.startswith("duplex_"): self._st.log({"duplex_bw": "B&W printer", "duplex_color": "Color printer", "duplex_a3": "A3 printer", "duplex_passport": "Passport printer", "duplex_id": "ID Card printer"}.get(key, key) + " print side: " + ("DUPLEX (both sides)" if value == "duplex" else "single-sided"))
        return True

    def set_flag(self, name, value):
        """Rules that live on the website (shared with counter.html): auto-print of paid orders, WhatsApp bot mode, keep files for reprint."""
        if name not in ("autoprint", "wabot", "keepfiles"): return {"ok": False}
        try:
            d = api(self._cfg, "POST", "/api/admin/settings", {name: value})
            self._mirror.flags = d.get("flags", self._mirror.flags)
            self._st.log({"autoprint": "Auto-print of ONLINE-PAID orders: " + ("ON" if value else "OFF (they wait for your approval)"),
                          "wabot": "WhatsApp bot: " + ("instant B&W (skips the B&W/Color question)" if value == "instant" else "asks B&W / Color first"),
                          "keepfiles": "Keep files for reprint: " + ("ON (1 hour)" if value else "OFF")}[name])
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)[:80]}

    def save_settings(self, d):
        c = self._cfg
        old = (c["site"], c["key"])
        site = (d.get("site") or "").strip().rstrip("/")
        if site and not site.lower().startswith("http"): site = "https://" + site
        c["site"] = site or c["site"]; c["key"] = (d.get("key") or "").strip()
        c["open_counter"] = bool(d.get("open_counter"))
        c["wa_auto"] = bool(d.get("wa_auto", c.get("wa_auto", True)))
        c["preview_on"] = bool(d.get("preview_on", c.get("preview_on", False)))   # V12.51 preview toggle, default OFF
        want = bool(d.get("startup"))
        if want != c["startup"]:
            c["startup"] = want
            try: apply_startup(c, self._st.log)
            except Exception as e: self._st.log(f"Start-with-Windows failed: {e}")
        ocr_old = (read_config_env("OCR_MODE") or "auto").lower(); ocr_new = (d.get("ocr_mode") or "auto").strip().lower()
        if ocr_new not in ("auto", "gemini", "local"): ocr_new = "auto"
        if ocr_new != ocr_old:
            try: write_config_env("OCR_MODE", ocr_new); self._st.log("Certificate OCR mode: " + {"auto": "Auto (Gemini first, local fallback)", "gemini": "Gemini only", "local": "Local only (nothing leaves this PC)"}[ocr_new])
            except Exception as e: self._st.log(f"Could not save OCR mode: {e}")
        gem_old = read_config_env("GEMINI_API_KEY"); gem_new = (d.get("gemini_key") or "").strip()
        if gem_new != gem_old:
            try: write_config_env("GEMINI_API_KEY", gem_new); self._st.log("Gemini AI help key " + ("saved." if gem_new else "removed - AI help off."))
            except Exception as e: self._st.log(f"Could not save Gemini key: {e}")
        save_cfg(c); self._wa.push_cfg(); self._agent.shop = ""; self._agent.wake.set(); self._mirror.wake.set(); self._st.log("Connection saved.")
        if ((c["site"], c["key"]) != old or gem_new != gem_old or ocr_new != ocr_old) and self._wa.running():
            threading.Thread(target=self._wa.reconnect, daemon=True).start()
        elif c["wa_auto"] and c["key"] and not self._wa.running() and self._wa.problem() is None:
            threading.Thread(target=self._wa.start, daemon=True).start()
        chk = check_admin(c)
        if chk == "ok": self._st.log("Agent key is accepted by the website (counter + printing).")
        elif chk == "wrong": self._st.log("Agent key was REJECTED by the website - it must equal AGENT_KEY in Cloudflare.")
        return {"ok": True, "pin": chk}

    def sync_now(self):
        """Manual Sync (sidebar button): wake the jobs poll + counter mirror now.
        Never interrupts printing/P2P - it only wakes the pollers. One at a time."""
        if not self._sync_lock.acquire(blocking=False):
            return {"ok": False, "syncing": True}
        self._syncing = True; self._sync_err = ""
        def go():
            try:
                before = max(self._agent.last_ok or 0, self._mirror.last_ok or 0)
                self._mirror._st_ts = 0; self._mirror._pr_ts = 0   # stats + prices refresh too
                self._agent.wake.set(); self._mirror.wake.set()
                self._st.log("Syncing now (manual)...")
                deadline = time.time() + 10
                while time.time() < deadline:
                    if max(self._agent.last_ok or 0, self._mirror.last_ok or 0) > before:
                        self._st.log("Sync done."); return
                    time.sleep(0.25)
                self._sync_err = self._mirror.err or "No internet / website unreachable"
                self._st.log("Sync failed: " + self._sync_err)
            finally:
                self._syncing = False; self._sync_lock.release()
        threading.Thread(target=go, daemon=True).start()
        return {"ok": True, "syncing": True}

    def refresh_printers(self):
        def go():
            self._agent.printers = list_printers(); self._agent.pwake.set(); self._on_printers()
        threading.Thread(target=go, daemon=True).start(); self._st.log("Printer list refreshed."); return True

    def printer_prefs(self, role):
        name = self._cfg["roles"].get(role, "")
        if not name: return {"msg": "Choose a printer first."}
        open_printer_prefs(name); return {"msg": "Opening printer preferences..."}

    def make_queue(self, role=None):
        c = self._cfg
        src = c["roles"].get("color") or c["roles"].get("bw")
        if not src or not IS_WIN: return {"msg": "Choose the A4 printer first (Windows only)."}
        new = create_photo_queue(src)
        self._st.log(f"Creating photo queue: {new}")
        return {"msg": f"Click Yes in the Windows prompt. Then choose '{new}' for 4x6 Photos."}

    def open_poster(self):
        import webbrowser; webbrowser.open(self._cfg["site"].rstrip("/") + "/poster.html"); return True

    def open_counter_browser(self):
        import webbrowser; webbrowser.open(counter_url(self._cfg)); return True

    # ---- native Counter tab (v2.7): same website APIs the web counter uses, no web page load
    def _nc(self, fn):
        try:
            r = fn()
            return r if isinstance(r, dict) else {"ok": True, "data": r}
        except Exception as e:
            msg = str(e)[:120]
            try:
                import urllib.error as _ue
                if isinstance(e, _ue.HTTPError):
                    try: msg = (json.loads(e.read().decode() or "{}").get("error") or msg)[:120]
                    except Exception: pass
            except Exception: pass
            return {"ok": False, "msg": msg}

    def counter_state(self):
        def grab(path):
            try: return api(self._cfg, "GET", path, timeout=20)
            except Exception as e: return {"error": str(e)[:80]}
        st = grab("/api/admin/statement")
        if isinstance(st, dict) and isinstance(st.get("rows"), list): st["rows"] = st["rows"][:8]
        cash = [o for o in (self._mirror.orders or []) if o.get("status") == "cash_wait"]
        return {"ok": True, "stats": grab("/api/admin/stats"), "prices": grab("/api/admin/prices"),
                "notify": grab("/api/admin/notify"), "visitors": grab("/api/admin/visitors"),
                "suggestions": grab("/api/admin/suggestions"), "flags": self._mirror.flags or {},
                "statement": st, "tg": grab("/api/admin/tg-status"), "version": APP_VERSION,
                "cash_pending": {"n": len(cash), "amount": sum(float(o.get("amount") or 0) for o in cash)}}

    def nc_send_announce(self, title, body):
        title, body = str(title or "").strip()[:90], str(body or "").strip()[:240]
        if not title or not body: return {"ok": False, "msg": "Title and message are both needed."}
        r = self._nc(lambda: api(self._cfg, "POST", "/api/admin/notify", {"title": title, "body": body, "link": "/"}))
        if r.get("ok") is not False: self._st.log("Announcement sent to website + push subscribers.")
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or "Announcement is live on the website."}

    def nc_clear_announce(self):
        r = self._nc(lambda: api(self._cfg, "POST", "/api/admin/notify/clear", {}))
        if r.get("ok") is not False: self._st.log("Announcement cleared from the website.")
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or "Announcement cleared."}

    def nc_save_prices(self, prices):
        clean = {}
        for k in ("bw", "color", "a3", "photo4x6", "passport4x6", "passportA4"):
            try:
                v = float((prices or {}).get(k))
            except Exception:
                return {"ok": False, "msg": "Every price must be a number."}
            if v < 0 or v > 10000: return {"ok": False, "msg": "A price looks wrong - check the numbers."}
            clean[k] = v
        r = self._nc(lambda: api(self._cfg, "POST", "/api/admin/prices", clean))   # worker reads top-level keys
        if r.get("ok") is not False:
            self._mirror._pr_ts = 0; self._mirror.wake.set()
            self._st.log("Prices saved" + (" (A3 multiplier " + str(clean["a3"]) + ")" if clean["a3"] > 10 else "") + ".")
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or "Prices saved - website updated."}

    def nc_wa_restart(self):
        r = self._nc(lambda: api(self._cfg, "POST", "/api/admin/wa-restart", {}))
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or "WhatsApp bot restart requested."}

    def nc_clear_orders(self):
        r = self._nc(lambda: api(self._cfg, "POST", "/api/admin/clear", {}))
        if r.get("ok") is not False:
            self._mirror.wake.set(); self._st.log("ALL orders removed from the counter (owner action).")
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or "All orders removed."}

    def nc_suggestion_action(self, sid, action):
        if action not in ("read", "delete") or not str(sid).isdigit():
            return {"ok": False, "msg": "Bad suggestion."}
        r = self._nc(lambda: api(self._cfg, "POST", f"/api/admin/suggestions/{int(sid)}/{action}", {}))
        return {"ok": r.get("ok") is not False, "msg": r.get("msg") or ("Suggestion deleted." if action == "delete" else "Marked as read.")}

    _upd = {"state": "", "msg": ""}

    def nc_update_status(self):
        return dict(self._upd)

    def nc_check_update(self, manual=False):
        """Ask GitHub (public repo, no login) for the latest release. Fail-open."""
        if self._upd.get("state") in ("downloading", "ready"):
            return {"ok": True, "current": APP_VERSION, **self._upd}
        try:
            req = urllib.request.Request(UPDATE_API, headers={
                "accept": "application/vnd.github+json", "user-agent": "WindowsAgent/" + APP_VERSION})
            with urllib.request.urlopen(req, timeout=12) as r:
                rel = json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            msg = ("No update published yet - you are on v" + APP_VERSION + ".") if e.code == 404 else \
                  ("Could not check for updates (GitHub said " + str(e.code) + "). You are on v" + APP_VERSION + ".")
            return {"ok": False, "current": APP_VERSION, "state": "", "msg": msg}
        except Exception:
            return {"ok": False, "current": APP_VERSION, "state": "",
                    "msg": "Could not check for updates - check the internet. You are on v" + APP_VERSION + "."}
        tag = str(rel.get("tag_name") or "").strip()
        asset = next((a for a in (rel.get("assets") or []) if a.get("name") == "WindowsAgent.zip"), None)
        if tag and version_newer(tag):
            if not asset or not asset.get("browser_download_url"):
                return {"ok": False, "current": APP_VERSION, "state": "",
                        "msg": "Update " + tag + " exists but its download file is missing - try again later."}
            self._upd = {"state": "available", "latest": tag.lstrip("v"), "url": asset["browser_download_url"],
                         "progress": 0, "msg": "Update available - " + tag + " (you have v" + APP_VERSION + ")"}
            return {"ok": True, "current": APP_VERSION, **self._upd}
        self._upd = {"state": "", "msg": ""}
        return {"ok": True, "current": APP_VERSION, "state": "latest", "latest": tag.lstrip("v"),
                "msg": "You are on the latest version (v" + APP_VERSION + ")."}

    def nc_download_update(self):
        """Download WindowsAgent.zip from the release and stage it (existing swap helper)."""
        url = self._upd.get("url") or ""
        if self._upd.get("state") == "downloading":
            return {"ok": True, "msg": "Downloading update…"}
        if not url:
            r = self.nc_check_update(True)
            url = self._upd.get("url") or ""
            if not url: return {"ok": False, "msg": r.get("msg") or "No update available."}
        latest = self._upd.get("latest") or ""
        self._upd = {"state": "downloading", "latest": latest, "url": url, "progress": 0,
                     "msg": "Downloading update v" + latest + "…"}
        def go():
            try:
                folder = os.path.join(CONFIG_DIR, "update"); os.makedirs(folder, exist_ok=True)
                dest = os.path.join(folder, "WindowsAgent.zip")
                # v2.33 fast download: GitHub's release CDN often throttles a single
                # connection well below the shop's line speed, so fetch 4 ranges in
                # parallel (1 MB chunks). Any range failure falls back to the old
                # single-stream download. Size + zip CRC checks below stay as before.
                started = time.time(); done_box = [0]; total_box = [0]; last_ui = [0.0]
                def tick(n):
                    done_box[0] += n
                    now = time.time()
                    if now - last_ui[0] < 0.5: return
                    last_ui[0] = now
                    total = total_box[0]
                    if total: self._upd["progress"] = min(99, round(done_box[0] * 100 / total))
                    mbps = done_box[0] * 8 / max(0.1, now - started) / 1e6
                    self._upd["msg"] = ("Downloading update v" + latest + "… "
                                        + str(round(done_box[0] / 1048576, 1)) + " MB, "
                                        + str(round(mbps, 1)) + " Mbps")
                def fetch_range(start, end, fh, lock):
                    req = urllib.request.Request(url, headers={
                        "user-agent": "WindowsAgent/" + APP_VERSION,
                        "Range": "bytes=%d-%d" % (start, end)})
                    got = 0
                    with urllib.request.urlopen(req, timeout=60) as r:
                        if getattr(r, "status", 200) != 206: raise RuntimeError("range not supported")
                        pos = start
                        while True:
                            chunk = r.read(1048576)
                            if not chunk: break
                            with lock:
                                fh.seek(pos); fh.write(chunk)
                            pos += len(chunk); got += len(chunk); tick(len(chunk))
                    if got != end - start + 1: raise RuntimeError("range incomplete")
                total = 0
                try:
                    probe = urllib.request.Request(url, headers={
                        "user-agent": "WindowsAgent/" + APP_VERSION, "Range": "bytes=0-0"})
                    with urllib.request.urlopen(probe, timeout=30) as r:
                        cr = r.headers.get("Content-Range") or ""
                        if getattr(r, "status", 200) == 206 and "/" in cr:
                            total = int(cr.rsplit("/", 1)[1])
                        r.read()
                except Exception:
                    total = 0
                done = 0
                if total > 8 * 1048576:
                    total_box[0] = total
                    seg = (total + 3) // 4; lock = threading.Lock(); errors = []
                    with open(dest + ".part", "wb") as f:
                        f.truncate(total)
                        def run(i):
                            try: fetch_range(i * seg, min(total, (i + 1) * seg) - 1, f, lock)
                            except Exception as e: errors.append(e)
                        threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(4)]
                        for t in threads: t.start()
                        for t in threads: t.join()
                    if errors: raise RuntimeError(str(errors[0]))
                    done = done_box[0]
                else:
                    req = urllib.request.Request(url, headers={"user-agent": "WindowsAgent/" + APP_VERSION})
                    with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".part", "wb") as f:
                        total = int(r.headers.get("Content-Length") or 0); total_box[0] = total
                        while True:
                            chunk = r.read(1048576)
                            if not chunk: break
                            f.write(chunk); done += len(chunk); tick(len(chunk))
                if total and done != total: raise RuntimeError("download incomplete (" + str(done) + "/" + str(total) + " bytes)")
                os.replace(dest + ".part", dest)
                self._upd["progress"] = 100
                self._apply_update(dest)
                self._upd["latest"] = latest
            except Exception as e:
                self._upd = {"state": "error", "latest": latest, "url": url, "progress": 0,
                             "msg": "Update download failed: " + str(e)[:110] + " - check the internet and try again."}
                self._st.log("⚠️ " + self._upd["msg"])
        threading.Thread(target=go, daemon=True).start()
        return {"ok": True, "msg": self._upd["msg"]}

    def nc_update_agent(self):
        """Fallback only: open the releases page + watch Downloads for a manual zip."""
        try:
            import webbrowser
            webbrowser.open(UPDATE_PAGE)
        except Exception:
            pass
        if self._upd.get("state") not in ("watching", "downloading", "ready"):
            self._upd = {"state": "watching", "msg": "Download WindowsAgent.zip - I will apply it here automatically."}
            threading.Thread(target=self._update_watch, daemon=True).start()
        return {"ok": True, "version": APP_VERSION,
                "msg": "Download WindowsAgent.zip from the page that opened - the Agent will apply it automatically."}

    def _update_watch(self):
        import glob as _glob
        dl = os.path.join(os.path.expanduser("~"), "Downloads")
        deadline = time.time() + 600
        seen = set(_glob.glob(os.path.join(dl, "WindowsAgent*.zip")))
        while time.time() < deadline:
            time.sleep(3)
            for z in sorted(_glob.glob(os.path.join(dl, "WindowsAgent*.zip")), key=lambda p: os.path.getmtime(p), reverse=True):
                if z in seen:
                    continue
                try:
                    if time.time() - os.path.getmtime(z) < 2:
                        continue                      # still downloading
                    self._apply_update(z)
                    return
                except Exception as e:
                    self._upd = {"state": "error", "msg": f"Update could not be applied: {str(e)[:120]}"}
                    self._st.log("⚠️ " + self._upd["msg"])
                    return
        self._upd = {"state": "", "msg": ""}

    def _apply_update(self, zip_path, dest=None):
        """Replace JS files, stage EXE as WindowsAgent.new.exe + swap helper. Never touches config/session/node_modules."""
        import zipfile, shutil as _sh
        dest = dest or app_dir()
        with zipfile.ZipFile(zip_path) as zf:
            bad = zf.testzip()
            if bad: raise RuntimeError("update zip is damaged (" + bad + ") - download again")
            names = zf.namelist()
            def find(base):
                c = [n for n in names if os.path.basename(n) == base]
                return c[0] if c else None
            # artifact zip may contain WindowsAgent-package.zip inside
            inner = find("WindowsAgent-package.zip")
            if inner:
                tmp = os.path.join(dest, "_update_pkg.zip")
                with open(tmp, "wb") as f:
                    f.write(zf.read(inner))
                try:
                    return self._apply_update(tmp, dest)
                finally:
                    try: os.remove(tmp)
                    except OSError: pass
            applied = []
            for base in ("local-print-server.js", "wa-baileys.js", "pay-card.js", "sig-verify.js",
                         "pdf-verify-core.js", "pdf-trust-store.js", "portal-auto.js", "package.json"):
                n = find(base)
                if n:
                    with open(os.path.join(dest, base), "wb") as f:
                        f.write(zf.read(n))
                    applied.append(base)
            # onedir layout: WindowsAgent.exe + _internal/ (no temp extraction, no DLL error)
            internal = [n for n in names if "/_internal/" in ("/"+n) or n.startswith("_internal/")]
            exe = find("WindowsAgent.exe")
            if exe and internal:
                if not any(n.endswith("_internal/python312.dll") or n.endswith("_internal\\python312.dll") for n in names):
                    raise RuntimeError("update incomplete (python312.dll missing) - download again")
                prefix = exe[: -len("WindowsAgent.exe")]
                stage = os.path.join(dest, "_update_new")
                import shutil as _sh2
                _sh2.rmtree(stage, ignore_errors=True); os.makedirs(stage)
                for n in names:
                    if n.startswith(prefix) and not n.endswith("/"):
                        rel = n[len(prefix):]
                        if rel.startswith("config") or rel.startswith(".wa-session") or rel.startswith("node_modules"):
                            continue
                        out = os.path.join(stage, rel); os.makedirs(os.path.dirname(out), exist_ok=True)
                        with open(out, "wb") as f: f.write(zf.read(n))
                if not os.path.exists(os.path.join(stage, "_internal", "python312.dll")):
                    raise RuntimeError("update incomplete (python312.dll missing) - download again")
                bat = os.path.join(dest, "apply-update.bat")
                with open(bat, "w", encoding="utf-8") as f:
                    f.write("@echo off\r\n"
                            "timeout /t 2 /nobreak >nul\r\n"
                            ":wait\r\n"
                            "tasklist /fi \"imagename eq WindowsAgent.exe\" | find /i \"WindowsAgent.exe\" >nul && (timeout /t 2 /nobreak >nul & goto wait)\r\n"
                            "if exist WindowsAgent.exe copy /y WindowsAgent.exe WindowsAgent.old.exe >nul\r\n"
                            "if exist _internal (rmdir /s /q _internal_old 2>nul & move _internal _internal_old >nul)\r\n"
                            "move /y _update_new\\WindowsAgent.exe WindowsAgent.exe >nul\r\n"
                            "move _update_new\\_internal _internal >nul\r\n"
                            "if not exist _internal\\python312.dll (copy /y WindowsAgent.old.exe WindowsAgent.exe >nul & if exist _internal_old move _internal_old _internal >nul)\r\n"
                            "rmdir /s /q _update_new 2>nul\r\n"
                            "start \"\" WindowsAgent.exe\r\n"
                            "del \"%~f0\"\r\n")
                applied.append("WindowsAgent.exe + _internal (staged)")
                exe = None
            if exe:
                data = zf.read(exe)
                info = zf.getinfo(exe)
                if len(data) != info.file_size or len(data) < 10_000_000:
                    raise RuntimeError("update EXE incomplete - download again")
                tmp_exe = os.path.join(dest, "WindowsAgent.new.exe.part")
                with open(tmp_exe, "wb") as f:
                    f.write(data); f.flush(); os.fsync(f.fileno())
                if os.path.getsize(tmp_exe) != len(data):
                    raise RuntimeError("update EXE write incomplete - try again")
                os.replace(tmp_exe, os.path.join(dest, "WindowsAgent.new.exe"))
                bat = os.path.join(dest, "apply-update.bat")
                with open(bat, "w", encoding="utf-8") as f:
                    f.write("@echo off\r\n"
                            "timeout /t 2 /nobreak >nul\r\n"
                            ":wait\r\n"
                            "tasklist /fi \"imagename eq WindowsAgent.exe\" | find /i \"WindowsAgent.exe\" >nul && (timeout /t 2 /nobreak >nul & goto wait)\r\n"
                            "if exist WindowsAgent.exe copy /y WindowsAgent.exe WindowsAgent.old.exe >nul\r\n"
                            "move /y WindowsAgent.new.exe WindowsAgent.exe >nul\r\n"
                            "if not exist WindowsAgent.exe (copy /y WindowsAgent.old.exe WindowsAgent.exe >nul)\r\n"
                            "start \"\" WindowsAgent.exe\r\n"
                            "del \"%~f0\"\r\n")
                applied.append("WindowsAgent.exe (staged)")
        if not applied:
            raise RuntimeError("no Agent files found in the zip")
        self._upd = {"state": "ready", "msg": "Update downloaded - restart the Agent to apply it."}
        self._st.log("⬆️ Update staged: " + ", ".join(applied))
        return applied

    def nc_restart_for_update(self):
        bat = os.path.join(app_dir(), "apply-update.bat")
        if not os.path.exists(bat):
            return {"ok": False, "msg": "No staged update found."}
        try:
            import subprocess as _sp
            _sp.Popen(["cmd", "/c", bat], cwd=app_dir(), creationflags=0x08000000 if IS_WIN else 0)
        except Exception as e:
            return {"ok": False, "msg": str(e)[:100]}
        if self._on_quit:
            threading.Timer(0.5, self._on_quit).start()
        return {"ok": True, "msg": "Restarting with the new version…"}
    def nc_manual_upload(self, meta, files):
        """Counter manual document/photo: files arrive base64 from the page, posted multipart like counter.html."""
        try:
            import base64 as _b64, uuid as _uuid
            meta = meta or {}; files = files or []
            if not files: return {"ok": False, "msg": "Choose at least one file."}
            if len(files) > 20: return {"ok": False, "msg": "Max 20 files."}
            boundary = "----agent" + _uuid.uuid4().hex
            body = b""
            def part(name, value, filename=None, ctype=None):
                h = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                if filename: h += f'; filename="{filename}"'
                h += "\r\n"
                if ctype: h += f"Content-Type: {ctype}\r\n"
                return h.encode() + b"\r\n" + (value if isinstance(value, bytes) else str(value).encode()) + b"\r\n"
            m = {"name": str(meta.get("name") or "Counter customer")[:60],
                 "color": 1 if meta.get("color") else 0,
                 "copies": min(max(int(meta.get("copies") or 1), 1), 100),
                 "paper": meta.get("paper") if meta.get("paper") in ("A4", "A3", "4x6") else "A4",
                 "pay": meta.get("pay") if meta.get("pay") in ("cash", "upi", "free") else "cash",
                 "kind": "doc", "info": "Added at the counter (Agent)"}
            body += part("meta", json.dumps(m))
            for f in files:
                data = _b64.b64decode(f.get("data") or "")
                if len(data) > 25 * 1024 * 1024: return {"ok": False, "msg": "A file is larger than 25 MB."}
                name = re.sub(r"[^A-Za-z0-9._-]", "_", str(f.get("name") or "file"))[:100]
                body += part("files", data, filename=name, ctype=str(f.get("type") or "application/octet-stream")[:80])
            body += f"--{boundary}--\r\n".encode()
            req = urllib.request.Request(self._cfg["site"].rstrip("/") + "/api/admin/manual-upload", data=body, method="POST",
                headers={"x-agent-key": self._cfg["key"], "content-type": f"multipart/form-data; boundary={boundary}",
                         "user-agent": "WindowsAgent/" + APP_VERSION})
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.loads(r.read().decode() or "{}")
            self._mirror.wake.set(); self._agent.wake.set()
            self._st.log(f"Manual counter order added: {len(files)} file(s), amount Rs {d.get('amount')}.")
            return {"ok": True, "msg": f"Order added - amount \u20b9{d.get('amount')}. It will print from the Live Queue.", "amount": d.get("amount")}
        except Exception as e:
            msg = str(e)[:140]
            try:
                import urllib.error as _ue
                if isinstance(e, _ue.HTTPError):
                    msg = (json.loads(e.read().decode() or "{}").get("error") or msg)[:140]
            except Exception: pass
            return {"ok": False, "msg": msg}

    # ---- Tools / Dependencies check (v2.1): background thread, never blocks printing/P2P/WhatsApp
    def tools_state(self):
        with self._tools_lock:
            return json.loads(json.dumps(self._tools))

    def tools_check(self):
        with self._tools_lock:
            if self._tools["checking"] or self._tools["installing"]:
                return json.loads(json.dumps(self._tools))
            self._tools["checking"] = True; self._tools["msg"] = ""; self._tools["error"] = ""
        def go():
            try:
                items = check_tools(self._agent.printers or None)
                with self._tools_lock: self._tools["items"] = items
            except Exception as e:
                with self._tools_lock: self._tools["error"] = "Check failed: " + str(e)[:120]
            finally:
                with self._tools_lock: self._tools["checking"] = False
        threading.Thread(target=go, daemon=True).start()
        return self.tools_state()

    def tools_install(self, tid):
        """Only called after the in-app confirmation. One install at a time."""
        with self._tools_lock:
            if self._tools["installing"] or self._tools["checking"]:
                return json.loads(json.dumps(self._tools))
            item = next((i for i in self._tools["items"] if i["id"] == tid), None)
            if not item or not item.get("action"):
                return json.loads(json.dumps(self._tools))
            self._tools["installing"] = tid; self._tools["msg"] = "Working on " + item["name"] + "…"; self._tools["error"] = ""
        threading.Thread(target=self._tools_install_work, args=(item,), daemon=True).start()
        return self.tools_state()

    def _tools_msg(self, msg, error=""):
        with self._tools_lock:
            self._tools["msg"] = msg; self._tools["error"] = error
        self._st.log("Tools: " + (error or msg))

    def _tools_install_work(self, item):
        tid, action = item["id"], item["action"]
        try:
            if action == "open_url":
                import webbrowser; webbrowser.open(TOOL_URLS[tid])
                self._tools_msg("Official download page opened for " + item["name"] + ". Install it there, then press Recheck.")
            elif action == "printer_settings":
                if IS_WIN: os.startfile("ms-settings:printers")
                self._tools_msg("Windows printer settings opened. Install the printer, then press Recheck.")
            elif action == "qpdf":
                bat = os.path.join(app_dir(), "INSTALL_QPDF.bat")
                if IS_WIN and os.path.exists(bat):
                    os.startfile(bat)
                    self._tools_msg("INSTALL_QPDF.bat opened in a window. Finish it there, then press Recheck.")
                else:
                    import webbrowser; webbrowser.open(TOOL_URLS["qpdf"])
                    self._tools_msg("Official QPDF download page opened. Install it, then press Recheck.")
            elif action == "npm":
                if not node_exe():
                    self._tools_msg("", "Node.js is missing - install Node.js first (button above), then try again.")
                elif not self._wa.install():
                    self._tools_msg("", "Could not start npm install - is Node.js installed? See the WhatsApp log above.")
                else:
                    self._tools_msg("Installing WhatsApp parts (npm install) - a few minutes…")
                    deadline = time.time() + 900
                    while self._wa.installing and time.time() < deadline: time.sleep(1)
                    ok = os.path.isdir(os.path.join(app_dir(), "node_modules", "@whiskeysockets", "baileys"))
                    self._tools_msg("WhatsApp parts installed." if ok else "", "" if ok else "Install did not finish - see the WhatsApp log above, check internet, try again.")
            elif action == "pip":
                pkgs = {"app_parts": ["pywebview>=5,<6", "pystray>=0.19,<1", "pillow>=10,<12"],
                        "rembg": ["rembg", "onnxruntime", "pillow"],
                        "pymupdf": ["PyMuPDF>=1.24,<2"], "opencv": ["opencv-python-headless>=4.8"]}[tid]
                py = _system_python_cmd()
                if not py:
                    import webbrowser; webbrowser.open(TOOL_URLS["python"])
                    self._tools_msg("", "Python is missing, so this cannot install yet. The official Python download page is open - install Python 3.12 (tick \"Add python.exe to PATH\"), then Recheck and try again.")
                else:
                    self._tools_msg("Installing " + item["name"] + " (pip) - a few minutes…")
                    pr = subprocess.Popen(py + ["-m", "pip", "install", "--upgrade"] + pkgs,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=CNW,
                                          text=True, encoding="utf-8", errors="replace")
                    last = ""
                    for line in pr.stdout:
                        if line.strip(): last = line.strip()[:140]
                    pr.wait()
                    if pr.returncode == 0:
                        self._tools_msg(item["name"] + " installed.")
                    else:
                        self._tools_msg("", "Install failed: " + (last or ("pip exit code " + str(pr.returncode))))
            else:
                self._tools_msg("", "Unknown action for " + item["name"] + ".")
        except Exception as e:
            self._tools_msg("", "Could not install " + item["name"] + ": " + str(e)[:140])
        finally:
            with self._tools_lock:
                self._tools["installing"] = ""
            self.tools_check()          # recheck status afterwards

    # ---- the Live Queue buttons
    def order_action(self, oid, action):
        ep = ORDER_ACTIONS.get(action)
        if not ep or not re.fullmatch(r"[A-Z0-9]+", str(oid or "")): return {"ok": False, "error": "bad request"}
        try:
            api(self._cfg, "POST", f"/api/admin/{ep}/{oid}")
            self._st.log({"approve": "Approved & sent to printer", "cash": "💵 Cash received – printing", "reject": "Cancelled", "reprint": "Reprint started"}[action] + f": {oid}")
            self._mirror.wake.set(); self._agent.wake.set()
            return {"ok": True}
        except urllib.error.HTTPError as e:
            try: msg = json.loads(e.read().decode() or "{}").get("error")
            except Exception: msg = None
            return {"ok": False, "error": msg or f"Website said {e.code}"}
        except Exception as e:
            return {"ok": False, "error": str(e)[:80]}

    def wa_choice(self, oid, choice):
        """v2.91 Live Queue: owner selects the customer's WhatsApp options
        (1=B&W 2=Color 3=Passport, then size 1-5) - same flow as customer."""
        if not re.fullmatch(r"[A-Z0-9]+", str(oid or "")) or str(choice) not in ("1","2","3","4","5"):
            return {"ok": False, "error": "bad request"}
        try:
            r = api(self._cfg, "POST", f"/api/admin/wa-choice/{oid}", {"choice": str(choice)})
            self._st.log(f"Selected option {choice} for customer from Live Queue: {oid}")
            self._mirror.wake.set(); self._agent.wake.set()
            return {"ok": True, **(r or {})}
        except urllib.error.HTTPError as e:
            try: msg = json.loads(e.read().decode() or "{}").get("error")
            except Exception: msg = None
            return {"ok": False, "error": msg or f"Website said {e.code}"}
        except Exception as e:
            return {"ok": False, "error": str(e)[:80]}

    def p2p_action(self, oid, action):
        """Live Queue buttons for orders that arrived through P2P (handled entirely on this PC)."""
        ep = {"approve": "approve", "cash": "cash-approve", "reject": "reject", "reprint": "reprint"}.get(action)
        if not ep or not P2P_ID_RX.match(str(oid or "")): return {"ok": False, "error": "bad request"}
        ok, msg = P2P.action(ep, oid)
        if ok: self._st.log({"approve": "Approved & sent to printer", "cash": "💵 Cash received – printing", "reject": "Cancelled", "reprint": "Reprint started"}[action] + f": {oid} (P2P)")
        return {"ok": True} if ok else {"ok": False, "error": msg}

    # ---- native in-app viewer (v2.27): image + PDF preview inside the Agent
    # window, rendered locally (PyMuPDF/Pillow). Nothing opens externally, so
    # preview is instant; the downloaded copy is cached only while viewing and
    # deleted on close / after 10 minutes (privacy).
    def _viewer_resolve(self, oid, p2p, file_idx):
        """(local_path, file_name, file_names, status, token, tmpdir_to_clean)"""
        if p2p:
            o = P2P.get(oid); paths = [x for x in P2P.paths(oid) if x] if o else []
            if not paths: raise ValueError("The file is already deleted (privacy) - nothing to preview.")
            names = [os.path.basename(x).split("_", 1)[-1] or os.path.basename(x) for x in paths]
            i = max(0, min(int(file_idx or 0), len(paths) - 1))
            return paths[i], names[i], names, (o or {}).get("status", ""), (o or {}).get("token", ""), ""
        o = next((x for x in self._mirror.orders if x.get("id") == oid), None)
        # v2.91: Preview shows the FINAL result as it will print. Passport
        # order with a size chosen (or size_pending default 12) -> preview
        # the built sheet image(s), same cache as print, not the raw photo.
        if o and order_kind(o) == "passport" and (o.get("files") or []):
            _op = _pp_order_opts(o)
            if _op.get("size_pending") or passport_size(o):
                try:
                    sheets = (pp_batch_sheets(o, self._cfg, self._st.log, size_override="30x35", copies_override=12)
                              if _op.get("size_pending") and not passport_size(o)
                              else pp_batch_sheets(o, self._cfg, self._st.log))
                    if sheets:
                        names = [f"Final sheet {i+1} of {len(sheets)} (as it will print)" for i in range(len(sheets))]
                        i = max(0, min(int(file_idx or 0), len(sheets) - 1))
                        return sheets[i], names[i] + ".jpg", names, o.get("status", ""), o.get("token", ""), ""
                except Exception as e:
                    self._st.log(f"Final-sheet preview failed, showing photo: {str(e)[:80]}")
        files = (o or {}).get("files") or []
        if not files: raise ValueError("The file is already deleted (privacy) - nothing to preview.")
        names = [f.get("name") or "file" for f in files]
        i = max(0, min(int(file_idx or 0), len(files) - 1))
        cache = getattr(self, "_viewer_cache", None)
        if cache is None: cache = self._viewer_cache = {}
        key = (str(oid), i)
        hit = cache.get(key)
        if hit and os.path.exists(hit[0]):
            return hit[0], names[i], names, o.get("status", ""), o.get("token", ""), ""
        lock = getattr(self, "_viewer_dl_lock", None)
        if lock is None: lock = self._viewer_dl_lock = threading.Lock()
        with lock:                                    # queue prefetch + viewer never download twice
            hit = cache.get(key)
            if hit and os.path.exists(hit[0]):
                return hit[0], names[i], names, o.get("status", ""), o.get("token", ""), ""
            tmp = tempfile.mkdtemp(prefix="viewer_")
            safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in names[i]) or "file"
            dest = os.path.join(tmp, safe)
            try:
                download(self._cfg, files[i]["id"], dest)
            except Exception:
                shutil.rmtree(tmp, ignore_errors=True); raise
            cache[key] = (dest, tmp)
            tm = threading.Timer(600, self._viewer_evict, args=(key,)); tm.daemon = True; tm.start()
            return dest, names[i], names, o.get("status", ""), o.get("token", ""), tmp

    def _viewer_evict(self, key):
        hit = getattr(self, "_viewer_cache", {}).pop(key, None)
        if hit: shutil.rmtree(hit[1], ignore_errors=True)

    def viewer_open(self, oid, p2p=False, file_idx=0, page=0, hi=False):
        # v2.28: first paint is an 800px render (fast), the UI then asks hi=True
        # for the sharp 1500px version and swaps it in. Next page/file prefetch
        # runs in the background so navigation feels instant.
        try:
            path, name, names, status, token, _ = self._viewer_resolve(oid, bool(p2p), file_idx)
            img, pages, i = render_viewer_page(path, name, page, 2400 if hi else 1000)
            fi = max(0, min(int(file_idx or 0), len(names) - 1))
            if not hi:
                threading.Thread(target=self._viewer_prefetch,
                                 args=(oid, bool(p2p), fi, i, pages, len(names)), daemon=True).start()
            return {"ok": True, "img": img, "name": name, "pages": pages, "page": i,
                    "file_idx": fi, "files": names, "status": status, "token": token, "hi": bool(hi)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "Could not preview this file (" + str(e)[:70] + ")"}

    def _viewer_prefetch(self, oid, p2p, fi, page, pages, nfiles):
        """Warm the cache: sharp current page, next page, next file's first page."""
        try:
            path, name, *_ = self._viewer_resolve(oid, p2p, fi)
            render_viewer_page(path, name, page, 1500)
            if page + 1 < pages:
                render_viewer_page(path, name, page + 1, 800)
                render_viewer_page(path, name, page + 1, 1500)
            if fi + 1 < nfiles:
                p2, n2, *_ = self._viewer_resolve(oid, p2p, fi + 1)
                render_viewer_page(p2, n2, 0, 800)
        except Exception:
            pass

    def viewer_close(self, oid):
        # v2.28: keep the cached copy for its 10-minute life so reopening the
        # same order is instant; the timer still deletes it (privacy).
        return {"ok": True}

    def p2p_preview(self, oid):
        return self.viewer_open(oid, True)

    def preview(self, oid):
        return self.viewer_open(oid, False)

    # ---- WhatsApp bot
    def wa_start(self):
        self._cfg["wa_auto"] = True; save_cfg(self._cfg); threading.Thread(target=self._wa.start, daemon=True).start(); return True

    def wa_stop(self):
        self._cfg["wa_auto"] = False; save_cfg(self._cfg); threading.Thread(target=self._wa.stop, daemon=True).start(); return True

    def wa_reconnect(self):
        threading.Thread(target=self._wa.reconnect, daemon=True).start(); return True

    def wa_logout(self):
        threading.Thread(target=self._wa.logout, daemon=True).start(); return True

    def wa_install(self):
        return self._wa.install()

    def wa_folder(self):
        if IS_WIN: os.startfile(app_dir())
        return True

    # ---- shop switch / customer messages / daily report (WhatsApp tab)
    def _wa_payload(self):
        p = wa_payload(self._cfg, self._mirror.prices, self._agent.shop)
        try:
            p["wifi_send"] = self._wifi.customer_url()   # v2.36: LAN URL for presence heartbeat
        except Exception:
            p["wifi_send"] = ""
        return p

    def _wa_cfg_view(self):
        c = self._cfg
        return {"closed": bool(c.get("wa_closed")), "msg_closed": c.get("wa_msg_closed") or DEFAULT_CLOSED_MSG, "msg_welcome": c.get("wa_msg_welcome") or "",
                "msg_price": c.get("wa_msg_price") or DEFAULT_PRICE_MSG, "msg_ready": c.get("wa_msg_ready") or "",
                "report_on": bool(c.get("wa_report_on")), "report_time": c.get("wa_report_time") or "21:30", "report_to": c.get("wa_report_to") or "",
                "report_last": c.get("wa_report_last") or "", "default_closed": DEFAULT_CLOSED_MSG, "default_price": DEFAULT_PRICE_MSG}

    def wa_set_closed(self, v):
        c = self._cfg; c["wa_closed"] = bool(v); save_cfg(c); self._wa.push_cfg()
        self._wa.log("🌙 Shop CLOSED - customers now get the 'closed' message" if v else "🏪 Shop OPEN - the bot answers normally")
        return True

    def wa_save_msgs(self, d):
        c = self._cfg
        for k, key in (("closed", "wa_msg_closed"), ("welcome", "wa_msg_welcome"), ("price", "wa_msg_price"), ("ready", "wa_msg_ready")):
            c[key] = str((d or {}).get(k) or "").strip()[:900]
        save_cfg(c); self._wa.push_cfg(); self._wa.log("✅ Customer messages saved")
        return {"ok": True}

    def wa_save_report(self, d):
        c, d = self._cfg, d or {}
        t = str(d.get("time") or "21:30").strip()
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t): return {"ok": False, "msg": "Time must look like 21:30"}
        to = re.sub(r"\D", "", str(d.get("to") or ""))
        if len(to) == 10: to = "91" + to                          # a plain Indian mobile number
        if to and not 8 <= len(to) <= 15: return {"ok": False, "msg": "Enter the number with country code, e.g. 919876543210"}
        c["wa_report_on"] = bool(d.get("on")); c["wa_report_time"] = t; c["wa_report_to"] = to; save_cfg(c)
        self._wa.log("✅ Daily report: " + (f"ON at {t}" if c["wa_report_on"] else "OFF"))
        return {"ok": True, "msg": "Report settings saved"}

    def wa_report_now(self):
        ok, msg = self._send_report(); return {"ok": ok, "msg": msg}

    def wa_log_clear(self):
        with self._wa.lock: self._wa.lines.clear()
        return True

    def _build_report(self):
        c = self._cfg
        s = api(c, "GET", "/api/admin/stats", timeout=20)                       # today's ledger: UPI, cash, pages, orders
        upi, cash = s.get("upi") or {}, s.get("cash") or {}
        IST, DAY = 19800000, 86400000
        start = (int(time.time() * 1000) + IST) // DAY * DAY - IST             # today 00:00 India time
        orders = list(self._mirror.orders)
        wa_n = sum(1 for o in orders if o.get("source") == "whatsapp" and int(o.get("created_at") or 0) >= start)
        tg_n = sum(1 for o in orders if o.get("source") == "telegram" and int(o.get("created_at") or 0) >= start)
        pend = [o for o in orders if o.get("status") == "cash_wait"]
        total = float(upi.get("amount") or 0) + float(cash.get("amount") or 0)
        lines = [f"*Today's report* · {time.strftime('%d-%m-%Y')}", f"{self._agent.shop or 'Digital Seva Kendra'}", "",
                 f"Total orders: *{int(s.get('orders') or 0)}*", f"WhatsApp orders: *{wa_n}*", f"Telegram orders: *{tg_n}*", f"Total pages printed: *{int(s.get('pages') or 0)}*", "",
                 f"UPI: *{_money(upi.get('amount') or 0)}* ({int(upi.get('orders') or 0)} orders)",
                 f"Cash: *{_money(cash.get('amount') or 0)}* ({int(cash.get('orders') or 0)} orders)",
                 "━━━━━━━━━━", f"*Total income: {_money(total)}*"]
        if pend: lines += ["", f"Cash still pending: *{len(pend)}* orders ({_money(sum(float(o.get('amount') or 0) for o in pend))})"]
        return "\n".join(lines)

    def _send_report(self):
        c = self._cfg
        to = re.sub(r"\D", "", c.get("wa_report_to") or "") or re.sub(r"\D", "", self._wa.number or "")
        wa_ok = bool(to) and self._wa.state == "ready"
        tg_ok = self._tg_ready()
        if not wa_ok and not tg_ok:
            if not to and not c.get("tg_owner"): return False, "Enter the number that should receive the report."
            return False, "No bot is connected right now (WhatsApp or Telegram)."
        try: text = self._build_report()
        except Exception as e: return False, "Could not read today's numbers (" + str(e)[:60] + ")"
        sent = []
        if wa_ok and self._wa.send_cmd("send", {"to": to, "text": text}): sent.append("WhatsApp +" + to[-4:].rjust(len(to), "•"))
        if tg_ok and self._wa.send_cmd("tgsend", {"chat": "owner", "text": text}): sent.append("Telegram")
        if not sent: return False, "The bot is not running."
        self._wa.log("Daily report sent to " + " & ".join(sent))
        return True, "Report sent to " + " & ".join(sent)

    def _report_loop(self):
        # Once a day, at the chosen time (or at the first moment after it when the PC / bot was off): the day's numbers go to the owner (WhatsApp and/or Telegram).
        while True:
            time.sleep(30)
            try:
                c = self._cfg
                if not c.get("wa_report_on"): continue
                now = time.localtime(); today = time.strftime("%Y-%m-%d", now)
                if c.get("wa_report_last") == today: continue
                hh, mm = (int(x) for x in (c.get("wa_report_time") or "21:30").split(":"))
                if (now.tm_hour, now.tm_min) < (hh, mm) or not (self._wa.state == "ready" or self._tg_ready()): continue
                ok, _ = self._send_report()
                if ok: c["wa_report_last"] = today; save_cfg(c)
            except Exception:
                pass

    # ---- Telegram: settings, owner commands, alerts
    def _new_pin(self):
        return "%08d" % (int.from_bytes(os.urandom(4), "big") % 10**8)

    def _tg_payload(self):
        c = self._cfg; tok = (c.get("tg_token") or "").strip()
        return {"enabled": bool(c.get("tg_on") and tok), "token": tok, "owner": c.get("tg_owner") or 0, "pin": c.get("tg_pin") or ""}

    def _tg_view(self):
        c, w = self._cfg, self._wa
        run = bool(w.proc and w.proc.poll() is None); owner = str(c.get("tg_owner") or "")
        return {"on": bool(c.get("tg_on")), "token_set": bool(c.get("tg_token")), "run": run, "state": w.tg_state if run else "off", "user": w.tg_user if run else "",
                "err": w.tg_err, "owner_set": bool(owner), "owner_tail": owner[-4:], "pin": c.get("tg_pin") or "", "alerts": bool(c.get("tg_alerts", True))}

    def _tg_ready(self):
        w = self._wa
        return bool(w.proc and w.proc.poll() is None and w.tg_state == "ready" and self._cfg.get("tg_owner"))

    def tg_save(self, d):
        c, d = self._cfg, d or {}
        tok = str(d.get("token") or "").strip()
        if tok:
            if not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,60}", tok): return {"ok": False, "msg": "That token does not look right - copy the whole token from @BotFather"}
            c["tg_token"] = tok
        on = bool(d.get("on"))
        if on and not c.get("tg_token"): return {"ok": False, "msg": "Paste the bot token first"}
        c["tg_on"] = on
        if "alerts" in d: c["tg_alerts"] = bool(d["alerts"])
        if not c.get("tg_pin"): c["tg_pin"] = self._new_pin()
        save_cfg(c); self._wa.push_cfg()
        msg = "Telegram bot is connecting…" if on else "Telegram bot turned off"
        if on and not (self._wa.proc and self._wa.proc.poll() is None): msg += " (start the bot process from WhatsApp above first)"
        return {"ok": True, "msg": msg}

    def tg_set_alerts(self, v):
        c = self._cfg; c["tg_alerts"] = bool(v); save_cfg(c); return True

    def tg_new_pin(self):
        c = self._cfg; c["tg_pin"] = self._new_pin(); save_cfg(c); self._wa.push_cfg(); return True

    def tg_unlink(self):
        c = self._cfg; c["tg_owner"] = ""; c["tg_pin"] = self._new_pin(); save_cfg(c); self._wa.push_cfg(); self._wa.log("Telegram owner unlinked"); return True

    def tg_test(self):
        if not self._tg_ready(): return {"ok": False, "msg": "Telegram is not online, or no owner is linked yet"}
        ok = self._wa.send_cmd("tgsend", {"chat": "owner", "text": "*Test message* — the Telegram bot is working."})
        return {"ok": ok, "msg": "Test message sent" if ok else "The bot is not running"}

    def _tg_owner_linked(self, uid, name):                 # the owner sent the right PIN to the bot
        c = self._cfg; c["tg_owner"] = str(uid); c["tg_pin"] = self._new_pin(); save_cfg(c); self._wa.push_cfg()

    def _tg_command(self, d):
        cmd, arg, chat = d.get("cmd") or "", (d.get("arg") or "").strip(), d.get("chat")
        try:
            if cmd in ("start", "help"): txt = TG_HELP
            elif cmd == "status": txt = self._tg_status()
            elif cmd == "cash": txt = self._tg_cash()
            elif cmd == "cashok": txt = self._tg_cashok(arg)
            elif cmd in ("cashapprove", "cashreject"): txt = self._tg_cash_decide(arg, cmd == "cashapprove")
            elif cmd == "open": self.wa_set_closed(False); txt = "*Shop open* — the bot is taking orders normally."
            elif cmd == "close": self.wa_set_closed(True); txt = "*Shop closed* — customers will get the closed message. Send /open to reopen."
            elif cmd == "done": txt = self._tg_doc_done(arg)
            elif cmd == "report": txt = self._build_report()
            else: return
        except Exception as e:
            txt = "Error: " + str(e)[:150]
        self._wa.send_cmd("tgsend", {"chat": chat, "text": txt})

    def _tg_doc_done(self, arg):
        # V2.48: /done DOCxxxx TRACKING -> website saves it and WhatsApps the customer "হয়ে গেছে" + tracking.
        parts = (arg or "").split()
        if len(parts) < 2: return "Usage: /done DOCxxxx TRACKING_NUMBER  (the DOC id is in the documents message)"
        try:
            d = api(self._cfg, "POST", "/api/agent/owner-docs/tracking",
                    body={"id": parts[0].upper(), "tracking": " ".join(parts[1:])[:60]}, timeout=20)
        except Exception as e:
            return "Failed: " + str(e)[:150]
        if d.get("ok"): return f"✅ Tracking saved for {d.get('id')}: {d.get('tracking')}\nCustomer informed on WhatsApp."
        return "Failed: " + str(d.get("error") or "unknown error")

    def _tg_status(self):
        m = self._mirror; s = m.stats or {}; upi, cash = s.get("upi") or {}, s.get("cash") or {}
        pend = [o for o in m.orders if o.get("status") == "cash_wait"]
        busy = [o for o in m.orders if o.get("status") in ("approved", "printing")]
        total = float(upi.get("amount") or 0) + float(cash.get("amount") or 0)
        wa = "Connected" if self._wa.state == "ready" else "Disconnected"
        return "\n".join(["*Current status*", "Shop: " + ("*Closed*" if self._cfg.get("wa_closed") else "*Open*"), "WhatsApp: " + wa,
                          f"In print queue: *{len(busy)}*", f"Cash pending: *{len(pend)}* ({_money(sum(float(o.get('amount') or 0) for o in pend))})", "",
                          f"Today UPI: *{_money(upi.get('amount') or 0)}*", f"Today cash: *{_money(cash.get('amount') or 0)}*", f"Total: *{_money(total)}*"])

    def _tg_cash(self):
        pend = [o for o in self._mirror.orders if o.get("status") == "cash_wait"]
        if not pend: return "No cash pending."
        now = int(time.time() * 1000); rows = ["*Cash pending: %d*" % len(pend)]
        for o in pend[:12]:
            mins = max(0, (now - int(o.get("created_at") or now)) // 60000)
            rows.append(f"#{o.get('token') or o.get('id')} · {_money(o.get('amount') or 0)} · {mins} minutes ago")
        return "\n".join(rows + ["", "When paid: /cashok TOKEN"])

    def _tg_cashok(self, arg):
        key = re.sub(r"[^A-Za-z0-9]", "", arg or "").upper()
        if not key: return "Usage: /cashok TOKEN  (e.g. /cashok AB12) — send /cash to see tokens."
        o = next((x for x in self._mirror.orders if x.get("status") == "cash_wait" and key in (str(x.get("token") or "").upper(), str(x.get("id") or "").upper())), None)
        if not o: return f"No cash-pending order found for #{key}. Send /cash to check."
        r = self.order_action(o["id"], "cash")
        return f"#{o.get('token') or o['id']} — cash received, printing started." if r.get("ok") else "Failed: " + str(r.get("error") or "")

    def _tg_cash_decide(self, oid, approve):
        # V2.18: owner tapped Approve/Reject under a cash-order Telegram alert.
        o = next((x for x in self._mirror.orders if str(x.get("id")) == str(oid) and x.get("status") == "cash_wait"), None)
        if not o: return "⌛ That cash order is already handled (or no longer waiting)."
        tok = o.get("token") or oid
        if str(oid).startswith("P2P-"): r = self.p2p_action(oid, "cash" if approve else "reject")
        else: r = self.order_action(oid, "cash" if approve else "reject")
        if not r.get("ok"): return "Failed: " + str(r.get("error") or "")
        return (f"✅ *#{tok} approved* — cash received, printing started." if approve
                else f"❌ *#{tok} rejected* — order cancelled, customer informed.")

    def _pp_preview_loop(self):
        # V2.18: WhatsApp passport order waiting for preview -> build the sheet here,
        # send the preview image to the customer's WhatsApp, mark it sent on the website.
        # The customer then replies 1 (confirm -> payment) or 2 (change size). No reply = no print.
        while True:
            time.sleep(4)
            try:
                # v2.89 auto-crop on arrival: as soon as a passport order
                # reaches the Agent, build every portrait's sheet into the
                # cache (before preview/payment/print), whatever the
                # preview toggle. Preview/print then reuse the same sheet.
                for o in list(self._mirror.orders):
                    try:
                        _op = _pp_order_opts(o)
                        if _op.get("kind") != "passport" or not (o.get("files") or []):
                            continue
                        # Rajesh flow: photo/document arrival = NO removal.
                        # Customer selects 3 (passport) -> background
                        # auto-removes and the DEFAULT 12-photo sheet
                        # (30x35) is built at once for one-click Print.
                        # Customer then selects a size -> that sheet is
                        # built instead (5 = full photo, original bg).
                        if o.get("status") == "wa_wait" and _op.get("size_pending"):
                            _k = (o.get("id"), "default12", len(o.get("files") or []))
                            if _k not in self._pp_prebuilt:
                                self._pp_prebuilt.add(_k)
                                self._wa.log(f"🪪 passport selected: background auto-remove + default 12-photo sheet ready for one-click Print ({o.get('id')})")
                                pp_batch_sheets(o, self._cfg, self._wa.log, size_override="30x35", copies_override=12)
                        elif o.get("status") in ("pp_preview", "pay_choose", "pay_wait", "cash_wait") and passport_size(o):
                            _k = (o.get("id"), passport_size(o), o.get("copies"), len(o.get("files") or []))
                            if _k not in self._pp_prebuilt:
                                self._pp_prebuilt.add(_k)
                                pp_batch_sheets(o, self._cfg, self._wa.log)
                    except Exception as e:
                        self._wa.log(f"⚠️ passport auto-crop pre-build failed for {o.get('id')}: {str(e)[:100]}")
                if self._wa.state != "ready": continue
                for o in list(self._mirror.orders):
                    if o.get("status") != "pp_preview" or o.get("source") != "whatsapp": continue
                    oid = o.get("id")
                    if not oid: continue
                    try: opt = json.loads(o.get("opts") or "{}") or {}
                    except Exception: opt = {}
                    if oid in self._pp_preview_done or opt.get("preview_sent"):
                        # V2.73: 4x6 customer replied remove/yes (or original) after
                        # the preview -> rebuild + resend the preview once per choice.
                        if not self._pp_bg_changed(o):
                            self._pp_preview_done.add(oid); continue
                        self._pp_preview_done.discard(oid); self._pp_preview_tries[oid] = 0
                    if self._pp_preview_tries.get(oid, 0) >= 3: continue
                    self._pp_preview_tries[oid] = self._pp_preview_tries.get(oid, 0) + 1
                    try:
                        self._pp_send_preview(o, opt)
                        self._pp_preview_done.add(oid)
                    except Exception as e:
                        self._wa.log(f"⚠️ passport preview failed for {oid}: {str(e)[:100]}")
            except Exception:
                pass

    def _pp_bg_changed(self, o):
        """True when a 4x6 order has a customer bg choice newer than the preview sent."""
        try:
            import passport_sheet as _ps
            if _ps.normalize_size(passport_size(o)) != "4x6":
                return False
            with open(os.path.join(app_dir(), "pp-bg-overrides.json"), encoding="utf-8") as fh:
                ov = (json.load(fh) or {}).get(str(o.get("id")))
            if not ov:
                return False
            return self._pp_bg_applied.get(o.get("id")) != (ov.get("at"), bool(ov.get("remove")))
        except Exception:
            return False

    def _pp_send_preview(self, o, opt):
        files = o.get("files") or []
        if not files: raise RuntimeError("no file on order")
        chat = o.get("wa_chat") or ((o.get("wa_number") or "") + "@c.us")
        if not chat or chat == "@c.us": raise RuntimeError("no customer chat")
        tmp = tempfile.mkdtemp(prefix="pp_preview_")
        try:
            remove_bg = passport_bg_remove(o)
            # v2.89: preview = the full SHEET image(s) as they will print,
            # one per portrait in the batch (same cached sheets as print).
            sheets = pp_batch_sheets(o, self._cfg, self._wa.log)
            if not sheets: raise RuntimeError("sheet build returned nothing")
            tok = o.get("token") or o.get("id")
            try:
                import passport_sheet as _ps
                is_4x6 = _ps.normalize_size(passport_size(o)) == "4x6"
            except Exception:
                is_4x6 = passport_size(o) == "4x6"
            if is_4x6:
                # V2.73: tell the bot this chat may reply remove/yes/original,
                # and remember which choice this preview shows.
                self._wa.send_cmd("pp4x6", {"to": chat, "order": o.get("id"), "remove": remove_bg})
                try:
                    with open(os.path.join(app_dir(), "pp-bg-overrides.json"), encoding="utf-8") as fh:
                        ov = (json.load(fh) or {}).get(str(o.get("id"))) or {}
                    self._pp_bg_applied[o.get("id")] = (ov.get("at"), remove_bg)
                except Exception:
                    self._pp_bg_applied[o.get("id")] = (None, remove_bg)
                bg_line = ("Background remove করা হয়েছে। Original background চাইলে *original* লিখুন।\n" if remove_bg
                           else "Original background-ই রাখা হয়েছে। Background remove করতে চাইলে *remove* লিখুন।\n")
                cap = (f"🪪 *আপনার ৪×৬ ফটোর প্রিভিউ*\nটোকেন: *#{tok}* · মোট {_money(o.get('amount') or 0)}\n"
                       + bg_line +
                       "ছবি ঠিক থাকলে *1* লিখুন — তারপর পেমেন্টের অপশন আসবে।\nবদলাতে চাইলে *2* লিখুন · বাতিল *0*\n"
                       "_This is your 4x6 photo preview. Reply remove to remove the background, 1 to confirm, 2 to change, 0 to cancel._")
            else:
                cap = (f"🪪 *আপনার পাসপোর্ট শিটের প্রিভিউ*\nটোকেন: *#{tok}* · মোট {_money(o.get('amount') or 0)}\n"
                       "ছবি ঠিক থাকলে *1* লিখুন — তারপর পেমেন্টের অপশন আসবে।\nবদলাতে চাইলে *2* লিখুন · বাতিল *0*\n"
                       "_This is your passport sheet preview. Reply 1 to confirm, 2 to change, 0 to cancel._")
            for n, sp in enumerate(sheets, 1):
                cap_n = cap if len(sheets) == 1 else cap.replace("প্রিভিউ*", f"প্রিভিউ ({n}/{len(sheets)})*", 1)
                if not self._wa.send_cmd("waimg", {"to": chat, "path": sp, "caption": cap_n}):
                    raise RuntimeError("WhatsApp bot not running")
                time.sleep(1)
            time.sleep(2)   # let the image go out before the website unlocks confirmation
            api(self._cfg, "POST", f"/api/agent/pp-preview-sent/{o['id']}", timeout=20)
            self._wa.log(f"🪪 passport preview sent for #{tok}")
        finally:
            threading.Timer(120, shutil.rmtree, args=(tmp,), kwargs={"ignore_errors": True}).start()

    def _tg_alert_text(self, kind, o):
        tok = o.get("token") or o.get("id"); amt = _money(o.get("amount") or 0)
        src = "Telegram" if str(o.get("wa_chat") or "").startswith("tg:") else ("WhatsApp" if o.get("source") == "whatsapp" else "Website")
        nm = re.sub(r"[*_`]", "", str(o.get("name") or "")).strip(); who = src + (" · " + nm if nm else "")
        if kind == "cash":
            files = o.get("files") or []
            what = f"{o.get('copies')} passport photos" if o.get("kind") == "passport" else f"{o.get('pages') or '?'} page(s) × {o.get('copies')} · {'Colour' if o.get('color') else 'B&W'}"
            fnames = ", ".join(str(f.get("name") or "") for f in files)[:160]
            return (f"💵 *Cash order — approve?*\nToken: *#{tok}*\n{who}\n{what}" + (f"\nFiles: {fnames}" if fnames else "") +
                    f"\nAmount: *{amt}* (cash at counter)\n\nApprove = cash received, print starts. Reject = cancel + inform customer.")
        if kind == "paid": return f"✅ *Payment received* · #{tok}\n{who}\n*{amt}* (UPI)"
        if kind == "error": return f"⚠️ *Print problem* · #{tok}\n{who}\nCheck the Live Queue in the app."
        return f"🆕 *New web order* · #{tok}\n{who}\n*{amt}* — waiting for approval"

    def _tg_alert_loop(self):
        # New things in the shop queue -> a Telegram message to the owner. The first look after start-up only memorises what already exists (no flood).
        primed, done = False, set()
        while True:
            time.sleep(4)
            try:
                m = self._mirror
                if not m.ok: continue
                ev = []
                for o in list(m.orders):
                    st, oid = o.get("status") or "", o.get("id")
                    if not oid: continue
                    if st == "cash_wait": ev.append((oid, "cash", o))
                    elif st in ("approved", "printing", "printed") and o.get("pay_status") == "paid": ev.append((oid, "paid", o))
                    elif st == "error": ev.append((oid, "error", o))
                    elif st == "pending" and (o.get("source") or "web") == "web": ev.append((oid, "new", o))
                if not primed:
                    done.update((i, k) for i, k, _ in ev); primed = True; continue
                for oid, kind, o in ev:
                    if (oid, kind) in done: continue
                    done.add((oid, kind))
                    if self._cfg.get("tg_alerts", True) and self._tg_ready():
                        msg = {"chat": "owner", "text": self._tg_alert_text(kind, o)}
                        if kind == "cash":   # V2.18 Approve/Reject buttons (owner-only in the bot)
                            msg["kb"] = [[{"text": "✅ Approve — cash received, print", "callback_data": "ca:" + str(oid)},
                                          {"text": "❌ Reject", "callback_data": "cr:" + str(oid)}]]
                        self._wa.send_cmd("tgsend", msg)
                if len(done) > 5000: done = set(list(done)[-2000:])
            except Exception:
                pass

    def open_url(self, url):
        import webbrowser
        if str(url).startswith("https://nodejs.org/"): webbrowser.open(url)
        return True


UI_HTML = r'''<!doctype html>
<html lang="en" data-theme="light"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Windows Agent</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js"></script>
<style>
/* ============================================================
   rajeshshop.in Windows Agent v1.3 — fresh dashboard design
   Cream canvas · ink sidebar · one orange accent · flat cards
   ============================================================ */
:root{
  --orange:#EA580C; --orange-d:#C2410C; --orange-soft:#FFF1E7;
  --ink:#171410; --ink2:#3E382F; --mute:#71685C; --faint:#9A9184;
  --bg:#F6F3ED; --card:#FFFFFF; --card2:#FBF9F5; --line:#E8E1D5; --line2:#EFE9DE;
  --side:#161310; --side2:#211C16; --side-line:#322B21; --side-mute:#A79C8C;
  --green:#15803D; --green-soft:#E7F6EC; --amber:#B45309; --amber-soft:#FEF3D9;
  --red:#C81E1E; --red-soft:#FDECEC; --teal:#0F766E; --teal-soft:#E6F4F1;
  --shadow:0 1px 2px rgba(23,20,16,.05),0 10px 28px -18px rgba(23,20,16,.28);
  --shadow-lg:0 2px 4px rgba(23,20,16,.06),0 24px 48px -24px rgba(23,20,16,.35);
  --r:18px;
}
[data-theme=dark]{
  --orange:#F97316; --orange-d:#FB923C; --orange-soft:#33200F;
  --ink:#F7F2EA; --ink2:#E4DCCF; --mute:#B4AA9B; --faint:#8B8172;
  --bg:#14110E; --card:#1E1A16; --card2:#24201B; --line:#342E26; --line2:#2B261F;
  --side:#0E0C0A; --side2:#1A1712; --side-line:#2B261F; --side-mute:#9C9282;
  --green:#4ADE80; --green-soft:#12291A; --amber:#FBBF24; --amber-soft:#2E230C;
  --red:#F87171; --red-soft:#331414; --teal:#2DD4BF; --teal-soft:#0C2A27;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 12px 30px -18px rgba(0,0,0,.7);
  --shadow-lg:0 2px 4px rgba(0,0,0,.5),0 26px 52px -24px rgba(0,0,0,.85);
  color-scheme:dark;
}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{
  font-family:"Figtree","Segoe UI Variable Text","Segoe UI","Noto Sans Bengali",system-ui,sans-serif;
  background:var(--bg);color:var(--ink);font-size:14.5px;line-height:1.45;
  -webkit-font-smoothing:antialiased;overflow:hidden;
}
button{font-family:inherit;cursor:pointer}
.hidden{display:none!important}
::selection{background:#FED7AA}
.page::-webkit-scrollbar,#waLog::-webkit-scrollbar,#log::-webkit-scrollbar{width:10px;height:10px}
.page::-webkit-scrollbar-thumb,#waLog::-webkit-scrollbar-thumb,#log::-webkit-scrollbar-thumb{background:var(--line);border-radius:6px;border:2px solid var(--bg)}
.page::-webkit-scrollbar-track{background:transparent}

/* ---------- shell: ink sidebar + cream content ---------- */
.shell{display:flex;height:100%;max-height:100%}
.side{
  width:264px;flex:none;background:var(--side);color:#F7F2EA;
  display:flex;flex-direction:column;padding:18px 16px 14px;gap:6px;
  min-height:0;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;
}
.brand{display:flex;align-items:center;gap:13px;padding:2px 8px 16px;border-bottom:1px solid var(--side-line);margin-bottom:12px}
.logo{width:52px;height:52px;flex:none;border-radius:15px;overflow:hidden;box-shadow:0 8px 20px -8px rgba(234,88,12,.65)}
.logo svg{width:52px;height:52px;display:block}
.brand h1{margin:0;font-size:16px;white-space:nowrap;font-weight:800;letter-spacing:-.02em;line-height:1.15;color:#FFF9F1}
.brand h1 .ver{display:inline-block;vertical-align:2px;margin-left:6px;font-size:10.5px;font-weight:800;letter-spacing:.04em;padding:2px 8px;border-radius:999px;background:var(--side2);color:var(--side-mute);border:1px solid var(--side-line)}
.brand>div{min-width:0}.brand small{display:block;margin-top:3px;font-size:11.5px;line-height:1.45;color:var(--side-mute)}
.brand small b{color:#FB923C;font-weight:700}
.navlabel{font-size:10.5px;font-weight:800;letter-spacing:.14em;text-transform:uppercase;color:var(--faint);padding:4px 12px 8px}
.tabs{display:flex;flex-direction:column;gap:4px}
.tab{
  white-space:nowrap;display:flex;align-items:center;gap:12px;width:100%;text-align:left;
  padding:12px 13px;border:0;border-radius:13px;background:transparent;
  color:#D8D0C2;font-size:14.5px;font-weight:600;position:relative;
  transition:background .15s,color .15s;
}
.tab .vi{width:20px;height:20px;flex:none;opacity:.85}
.tab small{margin-left:auto;font-size:11.5px;color:var(--side-mute);font-weight:600}
.tab:hover{background:var(--side2);color:#FFF9F1}
.tab.on{background:var(--orange);color:#fff;box-shadow:0 10px 22px -12px rgba(234,88,12,.9)}
.tab.on small{color:rgba(255,255,255,.82)}
.tab .bd{min-width:22px;height:22px;border-radius:999px;background:#F59E0B;color:#1A1206;font-size:12px;font-weight:800;display:inline-flex;align-items:center;justify-content:center;padding:0 7px;margin-left:auto}
.tab .dot{width:9px;height:9px;border-radius:50%;background:#6B6255;margin-left:auto;flex:none}
.tab .dot.ok{background:#22C55E;box-shadow:0 0 0 4px rgba(34,197,94,.18)}
.tab .dot.warn{background:#F59E0B;box-shadow:0 0 0 4px rgba(245,158,11,.18)}
.tab .dot.bad{background:#EF4444;box-shadow:0 0 0 4px rgba(239,68,68,.16)}
.side .sp{flex:1;min-height:6px}.side>*{flex:none}
.sidecard{background:var(--side2);border:1px solid var(--side-line);border-radius:16px;padding:14px 15px}
.chip b{display:block;font-size:14.5px;font-weight:800;color:#FFF9F1}
.chip span{display:block;font-size:12px;color:var(--side-mute);margin-top:2px}
.chip.ok b{color:#4ADE80}.chip.bad b{color:#F87171}.chip.warn b{color:#FBBF24}
.kv{display:flex;justify-content:space-between;align-items:baseline;margin-top:11px;padding-top:11px;border-top:1px solid var(--side-line)}
.kv small{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--faint)}
.kv b{font-size:13px;color:#EDE6DA;font-variant-numeric:tabular-nums}
.siderow{display:flex;gap:8px;margin-top:12px}
.ib{
  flex:1;height:42px;border:1px solid var(--side-line);border-radius:12px;
  background:var(--side2);color:#EDE6DA;font-size:16px;display:flex;align-items:center;justify-content:center;gap:7px;
  transition:background .15s,border-color .15s;
}
.ib:hover{background:#2B251D;border-color:#453B2D}
.ib .vi{width:19px;height:19px}
#bSettings,#bSound,#bTheme{flex:.55}#bUpdate{flex:1.6;font-size:11.5px;padding:0 4px;font-weight:800;white-space:nowrap;min-width:0}

.content{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column}
main{flex:1;min-height:0;display:flex;flex-direction:column}
.page{flex:1;overflow:auto;padding:22px 26px 24px}
.pagehead{margin:0 0 20px}
.pagehead h2{margin:0;font-size:27px;font-weight:850;letter-spacing:-.025em}
.pagehead p{margin:5px 0 0;color:var(--mute);font-size:14px}
.pagehead p b{color:var(--orange-d)}
footer{
  flex:none;display:flex;align-items:center;gap:10px;flex-wrap:wrap;
  padding:11px 30px;border-top:1px solid var(--line);background:var(--card2);
  color:var(--mute);font-size:12.5px;
}
footer b{color:var(--ink2);letter-spacing:.05em;font-size:11.5px}
footer .r{margin-left:auto;font-weight:700;color:var(--orange-d)}
footer .vi{color:var(--orange)}

/* ---------- shared cards & controls ---------- */
.glass,.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--shadow)}
.card{padding:20px}
.ch{display:flex;gap:15px;align-items:flex-start;margin-bottom:18px}
.ch .ci{
  width:48px;height:48px;flex:none;border-radius:15px;display:grid;place-items:center;
  background:var(--orange-soft);color:var(--orange-d);font-size:22px;
}
.ch .ci .vi{width:24px;height:24px}
.ch h2{margin:1px 0 0;font-size:18px;font-weight:800;letter-spacing:-.015em}
.ch p{margin:3px 0 0;color:var(--mute);font-size:13px;line-height:1.5}
.ch p code{background:var(--card2);border:1px solid var(--line2);padding:0 6px;border-radius:6px;font-size:12px}
.btn{
  display:inline-flex;align-items:center;justify-content:center;gap:8px;white-space:nowrap;
  padding:11px 18px;border:1px solid var(--line);border-radius:13px;
  background:var(--card);color:var(--ink);font-size:13.5px;font-weight:700;
  transition:background .15s,border-color .15s,transform .1s;
}
.btn:hover{border-color:#D8CDB8;background:var(--card2)}
[data-theme=dark] .btn:hover{border-color:#4A4234}
.btn:active{transform:scale(.98)}
.btn:disabled{opacity:.55;cursor:wait}
.btn.pri{background:var(--orange);border-color:var(--orange);color:#fff;box-shadow:0 10px 22px -12px rgba(234,88,12,.85)}
.btn.pri:hover{background:var(--orange-d);border-color:var(--orange-d)}
.btn.go{background:var(--green);border-color:var(--green);color:#fff;box-shadow:0 10px 22px -12px rgba(21,128,61,.8)}
[data-theme=dark] .btn.go{color:#0B1F12}
.btn.warn{background:var(--amber);border-color:var(--amber);color:#fff}
[data-theme=dark] .btn.warn{color:#241A04}
.btn.red{background:var(--red-soft);border-color:transparent;color:var(--red)}
.btn.red:hover{background:var(--red);color:#fff}
.btn.sm{padding:8px 13px;font-size:12.5px;border-radius:11px}
.btn .vi{width:17px;height:17px}
input[type=text],input[type=password],input[type=time],select,textarea{
  width:100%;padding:12px 14px;border:1.5px solid var(--line);border-radius:13px;
  background:var(--card);color:var(--ink);font-family:inherit;font-size:14px;outline:none;
  transition:border-color .15s,box-shadow .15s;
}
input:focus,select:focus,textarea:focus{border-color:var(--orange);box-shadow:0 0 0 4px rgba(234,88,12,.14)}
textarea{resize:vertical;line-height:1.55;min-height:64px}
.ml{display:block;font-weight:700;font-size:13.5px;margin:0 0 7px}
.ml small{display:block;color:var(--mute);font-weight:500;font-size:12px;margin-top:2px;line-height:1.45}
.fld{margin-bottom:16px}
.hint{color:var(--mute);font-size:12.5px;line-height:1.6;margin:8px 0 0}
.hint code{background:var(--card2);border:1px solid var(--line2);padding:0 6px;border-radius:6px}
.row{display:flex;gap:9px;flex-wrap:wrap;align-items:center}
.btnrow,.btnbar{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}
.lbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin-bottom:12px}
.sw{
  width:56px;height:32px;flex:none;border-radius:999px;background:#D9D0BF;position:relative;cursor:pointer;
  transition:background .2s;
}
[data-theme=dark] .sw{background:#453D30}
.sw:after{content:"";position:absolute;top:4px;left:4px;width:24px;height:24px;border-radius:50%;background:#fff;box-shadow:0 2px 6px rgba(0,0,0,.25);transition:left .2s}
.sw.on{background:var(--green)}
.sw.on:after{left:28px}
.seg{display:inline-flex;gap:4px;padding:4px;background:var(--card2);border:1px solid var(--line);border-radius:14px}
.seg button{border:0;background:transparent;color:var(--mute);font-weight:700;font-size:13px;padding:9px 16px;border-radius:10px}
.seg button.on{background:var(--ink);color:var(--bg);box-shadow:var(--shadow)}
[data-theme=dark] .seg button.on{background:var(--orange);color:#fff}
.stat{
  display:flex;align-items:center;gap:14px;padding:16px 18px;border-radius:16px;
  background:var(--card2);border:1px solid var(--line2);margin:0 0 14px;
}
.stat b{font-size:15.5px}
.led{width:14px;height:14px;flex:none;border-radius:50%;background:#B8AE9C}
.led.ok{background:#22C55E;box-shadow:0 0 0 5px rgba(34,197,94,.16)}
.led.warn{background:#F59E0B;box-shadow:0 0 0 5px rgba(245,158,11,.16)}
.led.bad{background:#EF4444;box-shadow:0 0 0 5px rgba(239,68,68,.14)}


/* ---------- live queue ---------- */
.statusstrip{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:14px}
.statusstrip .b{
  display:flex;align-items:center;gap:10px;padding:15px 18px;border-radius:16px;
  background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow);
  font-size:14px;font-weight:750;line-height:1.35;
}
.statusstrip .b:before{content:"";width:11px;height:11px;flex:none;border-radius:50%;background:#B8AE9C}
.statusstrip .b.ok:before{background:#22C55E;box-shadow:0 0 0 5px rgba(34,197,94,.16)}
.statusstrip .b.warn:before{background:#F59E0B;box-shadow:0 0 0 5px rgba(245,158,11,.16)}
.statusstrip .b.bad:before{background:#EF4444;box-shadow:0 0 0 5px rgba(239,68,68,.14)}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.kpi{padding:20px 22px;position:relative}
.kpi small{display:block;color:var(--mute);font-weight:750;font-size:11px;letter-spacing:.06em;padding-right:52px;line-height:1.5;min-height:33px;text-transform:uppercase}
.kpi b{display:block;font-size:34px;font-weight:850;letter-spacing:-.03em;margin-top:7px;font-variant-numeric:tabular-nums;line-height:1}
.kpi em{display:block;font-style:normal;color:var(--faint);font-size:12.5px;margin-top:7px}
.kpi i{
  position:absolute;right:18px;top:18px;width:40px;height:40px;border-radius:13px;
  display:grid;place-items:center;font-style:normal;font-size:21px;
  background:var(--orange-soft);color:var(--orange-d);
}
.kpi i .vi{width:22px;height:22px}
.kpi.k2 i{background:var(--green-soft);color:var(--green)}
.kpi.k3 i{background:var(--card2);color:var(--ink2)}
.kpi.k4 i{background:var(--amber-soft);color:var(--amber)}
.kpi.amber{border-color:#F0D9A8}
[data-theme=dark] .kpi.amber{border-color:#5C4712}
.kpi.hot{border-color:var(--amber);box-shadow:0 0 0 4px rgba(245,158,11,.16),var(--shadow)}
.p2pbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:11px 0 0;color:var(--mute);font-size:13px}
.filters{display:flex;gap:8px;margin:14px 0 12px;flex-wrap:wrap;align-items:center}
.fl{
  padding:9px 17px;border:1px solid var(--line);border-radius:999px;background:var(--card);
  color:var(--ink2);font-weight:700;font-size:13px;display:inline-flex;align-items:center;gap:7px;
  transition:background .15s,color .15s,border-color .15s;
}
.fl:hover{border-color:#D8CDB8}
.fl.on{background:var(--ink);border-color:var(--ink);color:var(--bg)}
[data-theme=dark] .fl.on{background:var(--orange);border-color:var(--orange);color:#fff}
.fl.clr{order:99;margin-left:auto;color:var(--red);border-color:transparent;background:transparent}
.fl.clr:hover{background:var(--red-soft)}
.fl .vi{width:16px;height:16px}

/* order cards */
.job{
  position:relative;display:grid;grid-template-columns:1fr auto;column-gap:20px;
  padding:20px 22px 18px 28px;margin-bottom:14px;overflow:hidden;
}
.job:before{content:"";position:absolute;left:0;top:0;bottom:0;width:6px;background:var(--ac,var(--orange))}
.job.a-wa{--ac:#22C55E}.job.a-tg{--ac:#0F766E}.job.a-ct{--ac:#57504A}.job.a-p2p{--ac:#F59E0B}.job.a-web{--ac:var(--orange)}
.job.cash{--ac:#F59E0B;border-color:#F0D9A8;background:linear-gradient(180deg,#FFFBF0,var(--card) 55%)}
[data-theme=dark] .job.cash{border-color:#5C4712;background:linear-gradient(180deg,#2A2110,var(--card) 55%)}
.jh{grid-column:2;grid-row:1/3;display:flex;flex-direction:column;align-items:flex-end;gap:8px}
.amt{font-size:30px;font-weight:850;letter-spacing:-.03em;font-variant-numeric:tabular-nums;line-height:1}
.tok{grid-column:1;font-size:25px;font-weight:850;letter-spacing:.01em;line-height:1.1}
.who{grid-column:1;color:var(--mute);font-size:13.5px;margin-top:4px}
.meta{grid-column:1;display:flex;gap:7px;flex-wrap:wrap;align-items:center;margin-top:13px}
.acts{grid-column:1/-1;display:flex;gap:9px;flex-wrap:wrap;align-items:center;border-top:1px solid var(--line2);margin-top:16px;padding-top:15px}
.acts .btn{padding:12px 20px;font-size:14px}
.cashbtn{flex:1 1 300px;max-width:460px;font-size:15.5px!important;padding:14px 22px!important}
.src{padding:6px 13px;border-radius:999px;font-size:12px;font-weight:800;white-space:nowrap;display:inline-flex;align-items:center;gap:6px}
.src .vi{width:15px;height:15px}
.src.web{background:var(--orange-soft);color:var(--orange-d)}
.src.wa{background:var(--green-soft);color:var(--green)}
.src.tg{background:var(--teal-soft);color:var(--teal)}
.src.ct{background:var(--card2);color:var(--ink2);border:1px solid var(--line2)}
.src.p2p{background:var(--amber-soft);color:var(--amber)}
.b{padding:6px 12px;border-radius:999px;font-size:12.5px;font-weight:750;background:var(--card2);border:1px solid var(--line2);color:var(--ink2);white-space:nowrap;display:inline-flex;align-items:center;gap:6px}
.b .vi{width:15px;height:15px}
.b.bw{background:var(--ink);border-color:var(--ink);color:var(--bg)}
.b.col{background:var(--orange);border-color:var(--orange);color:#fff}
.b.ok{background:var(--green-soft);border-color:transparent;color:var(--green)}
.b.amber{background:var(--amber-soft);border-color:transparent;color:var(--amber)}
.b.info,.b.blue{background:var(--orange-soft);border-color:transparent;color:var(--orange-d)}
.b.bad{background:var(--red-soft);border-color:transparent;color:var(--red)}
.b.mute{color:var(--mute)}
.pulse{animation:pulse 1.8s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(245,158,11,.45)}70%{box-shadow:0 0 0 10px rgba(245,158,11,0)}100%{box-shadow:0 0 0 0 rgba(245,158,11,0)}}
.empty{text-align:center;padding:64px 20px;color:var(--mute);font-size:15px}
.empty big{display:grid;place-items:center;width:84px;height:84px;margin:0 auto 18px;border-radius:26px;background:var(--orange-soft);color:var(--orange-d);font-size:40px}
.empty big .vi{width:42px;height:42px}

/* ---------- whatsapp / telegram grids ---------- */
.wa-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:16px;align-items:stretch}
.wa-grid>.card{display:flex;flex-direction:column;min-width:0}
.s7{grid-column:span 7}.s5{grid-column:span 5}.s8{grid-column:span 8}.s4{grid-column:span 4}.s12{grid-column:span 12}
@media(max-width:1180px){.s7,.s5,.s8,.s4{grid-column:span 12}}
.wkpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
@media(max-width:1180px){.wkpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
.wkpis .kpi{box-shadow:none;background:var(--card2)}
.mgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 20px}
@media(max-width:1180px){.mgrid{grid-template-columns:1fr}}
.mgrid .f{min-width:0}
.mgrid textarea{min-height:104px}
.qrbox{display:flex;flex-direction:column;align-items:center;gap:12px;padding:22px;border-radius:16px;background:#fff;color:#171410;border:1px solid var(--line);margin:4px 0 14px}
#qrDraw img,#qrDraw canvas{display:block;border-radius:8px}
.steps{margin:2px 0 0;padding-left:22px;line-height:1.85;color:var(--mute);font-size:13.5px}
.steps b{color:var(--ink)}
.flow{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;counter-reset:st}
@media(max-width:1180px){.flow{grid-template-columns:repeat(2,minmax(0,1fr))}}
.flow li{counter-increment:st;position:relative;padding:52px 16px 16px;border-radius:16px;background:var(--card2);border:1px solid var(--line2);font-size:13px;line-height:1.6;color:var(--mute)}
.flow li::before{content:counter(st);position:absolute;left:16px;top:15px;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;font-weight:850;font-size:14px;color:#fff;background:var(--orange)}
.flow li b{color:var(--ink)}
.cmds{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media(max-width:1180px){.cmds{grid-template-columns:repeat(2,minmax(0,1fr))}}
.cmds div{background:var(--card2);border:1px solid var(--line2);border-radius:14px;padding:14px 16px;font-size:13px;line-height:1.6;color:var(--mute)}
.cmds code{font-weight:850;color:var(--orange-d);font-size:14px}
.pinbox{font-family:Consolas,"Courier New",monospace;font-size:20px;font-weight:800;letter-spacing:.04em;padding:15px 18px;border-radius:14px;background:var(--ink);color:#FDE68A;user-select:all;word-break:break-all;text-align:center}
#waLog,#log{
  font-family:Consolas,"Courier New",monospace;font-size:12.5px;line-height:1.65;
  background:#171310;color:#D8D0C2;border:1px solid var(--side-line);border-radius:16px;
  padding:16px 18px;height:300px;overflow:auto;white-space:pre-wrap;
}
#log{height:190px}
.ll .lt{color:#7D7362}.ll.ok{color:#4ADE80}.ll.bad{color:#F87171;font-weight:700}
.ll.msg{color:#5EEAD4}.ll.warn{color:#FBBF24}.ll.dim{color:#A79C8C}

/* ---------- printers & rules ---------- */
.rules-wrap{max-width:1180px}
.rgroup{font-size:11.5px;font-weight:850;letter-spacing:.12em;text-transform:uppercase;color:var(--faint);margin:16px 0 10px}
.rgroup:first-of-type{margin-top:4px}
.rgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
@media(max-width:1180px){.rgrid{grid-template-columns:1fr}}
.rl{background:var(--card2);border:1px solid var(--line2);border-radius:16px;padding:18px;display:flex;flex-direction:column}
.rh{display:flex;align-items:flex-start;gap:12px}
.ri{width:42px;height:42px;flex:none;border-radius:13px;display:grid;place-items:center;background:var(--orange-soft);color:var(--orange-d);font-size:19px}
.ri .vi{width:21px;height:21px}
.rt{flex:1;min-width:0}
.rt b{display:block;font-size:15px;line-height:1.3}
.tg{display:inline-block;margin-top:5px;font-size:10.5px;font-weight:850;letter-spacing:.08em;padding:3px 9px;border-radius:999px;background:var(--line2);color:var(--mute)}
.tg.on{background:var(--green-soft);color:var(--green)}
.rl p{color:var(--mute);font-size:13px;line-height:1.6;margin:12px 0}
.rl .seg{margin-bottom:12px;align-self:flex-start}
.ex{margin-top:auto;border-top:1px dashed var(--line);padding-top:12px;display:flex;flex-direction:column;gap:7px}
.ex div{display:flex;gap:10px;align-items:flex-start;font-size:12.5px;color:var(--mute);line-height:1.5}
.ex em{flex:none;font-style:normal;font-weight:850;font-size:10.5px;letter-spacing:.05em;padding:3px 8px;border-radius:7px;margin-top:1px}
.ex em.y{background:var(--green-soft);color:var(--green)}
.ex em.n{background:var(--line2);color:var(--mute)}
.ex em.a{background:var(--amber-soft);color:var(--amber)}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
@media(max-width:1180px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.pc{background:var(--card2);border:1px solid var(--line2);border-radius:16px;padding:20px;display:flex;flex-direction:column}
.pc .ic{width:48px;height:48px;border-radius:15px;display:grid;place-items:center;background:var(--orange-soft);color:var(--orange-d);font-size:22px;margin-bottom:14px}
.pc .ic .vi{width:24px;height:24px}
.pc h3{margin:0;font-size:16.5px;font-weight:800}
.pc .sub{color:var(--mute);font-size:12.5px;margin:3px 0 16px}
.pc .pl{font-size:11px;font-weight:850;letter-spacing:.1em;text-transform:uppercase;color:var(--faint);margin:12px 0 7px}
.pc hr{border:0;border-top:1px solid var(--line2);margin:16px 0 4px;width:100%}
.pc label{display:flex;gap:9px;align-items:center;font-size:13px;color:var(--ink2);padding:5px 0;cursor:pointer}
.pc .two{display:grid;grid-template-columns:1fr 76px;gap:8px}
.pc .dup{margin-top:6px}
.pc .dup label{display:block;font-size:12px;color:var(--mute);line-height:1.45;margin-bottom:7px;cursor:default}
.mini{
  margin-top:10px;padding:10px 13px;border:1px solid var(--line);border-radius:11px;
  background:var(--card);color:var(--ink2);font-size:12.5px;font-weight:700;text-align:left;
  display:flex;align-items:center;gap:8px;
}
.mini:hover{border-color:#D8CDB8;background:var(--card)}
.pill{margin-top:auto;padding-top:16px;font-size:13px;font-weight:800;color:var(--mute);display:flex;align-items:center;gap:8px}
.pill.ok{color:var(--green)}.pill.bad{color:var(--red)}.pill.warn{color:var(--amber)}.pill.info{color:var(--orange-d)}
.pause{
  width:100%;margin-top:16px;padding:16px;border:0;border-radius:15px;
  background:var(--amber);color:#fff;font-size:15.5px;font-weight:850;
  display:flex;align-items:center;justify-content:center;gap:10px;
}
[data-theme=dark] .pause{color:#241A04}
.pause.on{background:var(--green);color:#fff}
[data-theme=dark] .pause.on{color:#0B1F12}

/* premium polish v1.5: calmer hierarchy, softer depth (Printers & Rules) */
#pRules .card{padding:22px;border-radius:20px}
#pRules .ch{margin-bottom:16px;padding-bottom:14px;border-bottom:1px solid var(--line2)}
#pRules .ch .ci{box-shadow:inset 0 0 0 1px rgba(234,88,12,.14),0 6px 14px -10px rgba(234,88,12,.55)}
#pRules .ch h2{font-size:18.5px;letter-spacing:-.02em}
.rgroup{display:flex;align-items:center;gap:14px}
.rgroup::after{content:"";flex:1;height:1px;background:var(--line2)}
.rl,.pc{border-radius:18px;transition:border-color .18s,box-shadow .18s,transform .18s}
.rl{padding:17px 18px}
.pc{padding:18px}
.rl:hover,.pc:hover{border-color:var(--line);box-shadow:0 14px 30px -22px rgba(23,20,16,.35);transform:translateY(-1px)}
[data-theme=dark] .rl:hover,[data-theme=dark] .pc:hover{box-shadow:0 14px 30px -20px rgba(0,0,0,.8)}
#pRules .btnbar{margin-top:20px}
.side .pause{margin-top:10px;padding:13px 12px;font-size:14.5px;border-radius:13px;letter-spacing:.01em;white-space:nowrap}
button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--orange);outline-offset:2px}

/* card arrangement v1.5: one rhythm — 16px gaps, 20px radius, aligned baselines */
:root{--r:20px}
.pagehead{margin-bottom:16px}
.statusstrip,.kpis,.rgrid,.grid,.wkpis{gap:12px}
.statusstrip{margin-bottom:12px}
.statusstrip .b{min-height:50px;padding:12px 16px;border-radius:16px}
.kpi{padding:18px 20px;border-radius:18px}
.kpi small{letter-spacing:.07em}
.kpi b{margin-top:9px}
.kpi em{margin-top:8px}
.kpi i{right:16px;top:16px;width:42px;height:42px;border-radius:14px;box-shadow:inset 0 0 0 1px rgba(23,20,16,.05)}
.job{padding:18px 20px 16px 26px;margin-bottom:12px;border-radius:18px;transition:border-color .18s,box-shadow .18s}
.job:hover{border-color:var(--line);box-shadow:0 16px 34px -24px rgba(23,20,16,.4)}
[data-theme=dark] .job:hover{box-shadow:0 16px 34px -22px rgba(0,0,0,.85)}
.tok{font-size:26px}.amt{font-size:31px}
.meta{margin-top:11px}
.acts{margin-top:13px;padding-top:12px}
.pc select,.pc input[type=text]{padding:11px 13px;font-size:13px}
.pc .pill{border-top:1px dashed var(--line2)}
.mini{padding:11px 12px;font-size:12px;white-space:nowrap}
.wa-grid{gap:12px}

/* v1.6: queue thumbnails + profile badges */
.job{grid-template-columns:84px 1fr auto}
.jthumb{grid-column:1;grid-row:1/4;position:relative;width:84px;height:104px;border-radius:14px;overflow:hidden;background:var(--card2);border:1px solid var(--line2);cursor:pointer;padding:0}
.jthumb img{width:100%;height:100%;object-fit:cover;object-position:top center;display:block}
.jthumb .tile{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;color:var(--mute);font-size:11px;font-weight:850;letter-spacing:.06em}
.jthumb .tile b{font-size:15px;color:var(--orange-d)}
.jthumb .cnt{position:absolute;right:6px;bottom:6px;z-index:3;background:rgba(234,88,12,.94);color:#fff;font-size:12px;font-weight:900;padding:3px 9px;border-radius:999px;box-shadow:0 2px 8px rgba(0,0,0,.35)}
.jthumb.multi{box-shadow:4px 4px 0 var(--card2),4px 4px 0 1px var(--line2),8px 8px 0 var(--card),8px 8px 0 1px var(--line2)}
.jthumb .grid{display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:2px;height:100%;background:var(--line2)}
.jthumb .grid.g2{grid-template-rows:1fr}.jthumb .grid.g3 .cell:first-child{grid-row:1/3}
.jthumb .grid .cell{position:relative;overflow:hidden;background:var(--card2);min-height:0}
.jthumb .grid .cell img{width:100%;height:100%;object-fit:cover;object-position:top center;display:block}
.jthumb .grid .cell .tile{height:100%;font-size:9px;gap:2px}.jthumb .grid .cell .tile b{font-size:11px}
.jthumb .grid .cell.more:after{content:attr(data-more);position:absolute;inset:0;display:grid;place-items:center;background:rgba(17,17,16,.62);color:#fff;font-size:17px;font-weight:900}
.jthumb:hover{border-color:var(--orange)}
.tok,.who,.meta{grid-column:2}.jh{grid-column:3}
.autob{display:inline-block;margin-left:7px;background:var(--green-soft);color:var(--green);font-size:10px;font-weight:850;letter-spacing:.05em;padding:3px 8px;border-radius:999px;vertical-align:2px}
@media(max-width:900px){.job{grid-template-columns:64px 1fr auto}.jthumb{width:64px;height:84px}}
/* ---------- counter tab ---------- */
#pCounter{padding:0;display:flex;flex-direction:column;overflow:hidden}
.cbar{display:flex;gap:10px;align-items:center;padding:14px 30px 12px;color:var(--mute);font-size:13.5px;font-weight:650}
.cbar .sp{flex:1}
#cwrap{flex:1;position:relative;display:flex;min-height:0}
#frame{flex:1;border:0;border-top:1px solid var(--line);width:100%;background:#fff}
#cover{position:absolute;inset:0;display:grid;place-items:center;background:var(--bg);z-index:5}
#cover.off{display:none}
.cbox{text-align:center;max-width:420px;padding:30px}
.cbox h3{margin:14px 0 6px;font-size:20px}
.cbox p{color:var(--mute);margin:0 0 18px;line-height:1.6}
.cspin{width:42px;height:42px;margin:0 auto;border-radius:50%;border:4px solid var(--line);border-top-color:var(--orange);animation:cspin 1s linear infinite}
#cover.err .cspin{display:none}
@keyframes cspin{to{transform:rotate(360deg)}}
[data-theme=dark] #frame{background:#14110E;color-scheme:dark}
#p2pRx{position:fixed;left:-20px;bottom:0;width:2px;height:2px;border:0;opacity:0;pointer-events:none}


/* native counter (v2.7) */
#pCounter{padding:22px 30px;overflow:auto;display:block}
.nc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(350px,1fr));gap:16px;align-items:stretch}.nc-card{display:flex;flex-direction:column}.nc-card .nc-row{margin-top:auto;padding-top:14px}
.nc-card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;box-shadow:var(--shadow)}
.nc-card h3{margin:0 0 4px;font-size:16.5px;font-weight:850}
.nc-card p.sub{margin:0 0 14px;color:var(--mute);font-size:12.5px;line-height:1.5}
.nc-card label{display:block;font-weight:750;font-size:12.5px;margin:12px 0 6px}
.nc-card input[type=text],.nc-card input[type=number],.nc-card select,.nc-card textarea{width:100%;box-sizing:border-box;padding:12px 13px;font-size:14px;min-height:46px}
.nc-row{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.nc-row .btn{min-height:46px;padding:10px 18px;font-size:14px}
.nc-cur{background:var(--card2);border:1px solid var(--line);border-radius:12px;padding:12px 14px;font-size:13.5px;line-height:1.55}
.nc-prices{display:grid;grid-template-columns:1fr 1fr;gap:12px 14px;align-items:end}
.nc-prices label{margin:0}
.nc-prices .a3wrap{grid-column:1/-1;background:#FFF3E8;border:1.5px solid var(--orange);border-radius:12px;padding:10px 12px}
[data-theme=dark] .nc-prices .a3wrap{background:#2A1D10}
.nc-stat{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;text-align:center}
.nc-stat b{display:block;font-size:20px}
.nc-stat span{font-size:11px;color:var(--mute);font-weight:750;letter-spacing:.04em}
.nc-sug{border-top:1px solid var(--line);padding:10px 0;font-size:13.5px;line-height:1.55}
.nc-sug:first-of-type{border-top:0}
.nc-sug .who2{color:var(--mute);font-size:12px;font-weight:700}
.nc-msg{margin-top:12px;font-size:13.5px;font-weight:700;min-height:18px}
.nc-danger{border-color:#F3C2C2}
/* native counter v2.8 - website style */
.nc-hero{display:grid;grid-template-columns:repeat(4,1fr) 46px;gap:14px;margin-bottom:16px;align-items:stretch}
.nc-kpi{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px 18px;box-shadow:var(--shadow);position:relative;overflow:hidden}
.nc-kpi:before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--orange)}
.nc-kpi small{display:block;font-size:11px;font-weight:800;letter-spacing:.07em;text-transform:uppercase;color:var(--mute)}
.nc-kpi b{display:block;font-size:27px;font-weight:900;letter-spacing:-.02em;margin-top:4px;color:var(--ink)}
.nc-kpi em{font-style:normal;font-size:12px;color:var(--mute)}
.nc-kpi.hot b{color:var(--orange-d)}
.nc-refresh{border:1px solid var(--line);border-radius:18px;background:var(--card);color:var(--orange-d);cursor:pointer;display:grid;place-items:center;box-shadow:var(--shadow)}
.nc-refresh:hover{border-color:var(--orange)}
.nc-refresh .vi{width:20px;height:20px}
.nc-card h3{display:flex;align-items:center;gap:10px}
.nc-ic{flex:none;width:34px;height:34px;border-radius:11px;background:var(--orange-soft);color:var(--orange-d);display:grid;place-items:center}
.nc-ic .vi{width:18px;height:18px}
.nc-mini{border-top:1px solid var(--line);padding:8px 0;font-size:13px;display:flex;justify-content:space-between;gap:10px}
.nc-mini:first-of-type{border-top:0}
.nc-mini span{color:var(--mute)}
.nc-sugbtns{display:flex;gap:8px;margin-top:6px}
.nc-sugbtns button{border:1px solid var(--line);background:var(--card2);border-radius:9px;padding:6px 12px;font-weight:750;font-size:12px;cursor:pointer;min-height:32px}
.nc-foot{display:flex;gap:12px;align-items:center;margin-top:16px;color:var(--mute);font-size:12.5px}
.nc-foot button{border:0;background:none;color:var(--orange-d);font-weight:800;cursor:pointer;font-size:13px;padding:8px 4px}
@media(max-width:1100px){.nc-hero{grid-template-columns:repeat(2,1fr) 46px}}
/* ---------- modal / toast / alerts ---------- */
.ov{position:fixed;inset:0;background:rgba(23,20,16,.55);backdrop-filter:blur(3px);display:grid;place-items:center;z-index:60;padding:24px}
.modal{background:var(--card);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow-lg);padding:30px;width:min(520px,100%);max-height:calc(100vh - 48px);overflow:auto}
.modal h3{margin:0;font-size:21px;font-weight:850;letter-spacing:-.02em}
.modal>p{color:var(--mute);margin:6px 0 20px;font-size:13.5px}
.modal .l{display:block;font-weight:750;font-size:13px;margin:16px 0 7px}
.modal .chk{display:flex;gap:11px;align-items:flex-start;margin-top:15px;font-size:13.5px;color:var(--ink2);cursor:pointer;line-height:1.5}
.modal .chk input{width:19px;height:19px;flex:none;accent-color:var(--orange);margin-top:1px}
/* shop poster with scannable QR in the sidebar empty space (v2.0, dark card v2.1) */
.poster{margin-top:12px;background:var(--side2);border:1px solid var(--side-line);border-top:3px solid var(--orange);border-radius:16px;padding:14px 12px 12px;text-align:center;cursor:pointer;width:100%;font:inherit;flex:none;color:#F7F2EA;transition:border-color .18s,background .18s}
.poster:hover{border-color:var(--orange)}
.poster h4{margin:0 0 2px;font-size:15px;font-weight:850;color:#FB923C;letter-spacing:-.01em}
.poster p{margin:0 0 10px;font-size:11.5px;color:var(--side-mute);font-weight:600;line-height:1.35}
/* white pad stays only immediately around the QR modules (quiet zone) so it scans off the dark card */
.poster img{width:min(128px,12.5vh);height:auto;display:block;margin:0 auto;image-rendering:pixelated;background:#fff;padding:7px;border-radius:12px}
.poster b{display:block;margin-top:9px;font-size:14px;color:#FFF9F1}
.poster small{display:block;font-size:11px;color:var(--side-mute);font-weight:600;margin-top:1px}
@media (max-height:980px){.poster{padding:10px}.poster p,.poster small{display:none}.poster b{margin-top:6px}.poster img{width:104px}}
@media (max-height:900px){.side{padding-top:12px}.brand{padding-bottom:10px;margin-bottom:8px}.logo,.logo svg{width:42px;height:42px}.tab{padding-top:8px;padding-bottom:8px}.poster img{width:82px}.sidecard{padding:11px 13px}.pause{padding:11px;margin-top:8px}.navlabel{padding-bottom:4px}}
@media (max-height:800px){.poster{display:none}}
.posterbig{text-align:center}
.posterbig img{width:min(330px,60vh);height:auto;image-rendering:pixelated;margin:6px auto 4px;display:block}
.syncbtn{display:inline-flex;align-items:center;gap:6px;border:0;cursor:pointer;font:inherit;font-weight:800;font-size:12.5px;padding:5px 12px;border-radius:999px;background:var(--orange);color:#fff}
.syncbtn:disabled{opacity:.55;cursor:default}
.syncbtn .vi{width:15px;height:15px}
.syncbtn.spin .vi{animation:spin 1s linear infinite}
/* Tools / Dependencies check (v2.1) */
.toolsbtn{width:100%;height:38px;margin-top:8px;border:1px solid var(--side-line);border-radius:12px;background:var(--side2);color:#EDE6DA;font-size:13.5px;font-weight:700;display:flex;align-items:center;justify-content:center;gap:8px;transition:background .15s,border-color .15s}
.toolsbtn:hover{background:#2B251D;border-color:var(--orange)}
.toolsbtn .vi{width:18px;height:18px;color:#FB923C}
.toolsmodal{width:min(660px,100%)}
.toolrow{display:flex;gap:14px;align-items:flex-start;padding:13px 15px;border:1px solid var(--line);border-radius:14px;margin-top:10px;background:var(--card2)}
.toolrow .tm{flex:1;min-width:0}
.toolrow b{font-size:14.5px}
.toolrow .lvl{font-size:10.5px;font-weight:850;letter-spacing:.06em;text-transform:uppercase;color:var(--orange-d);margin-left:8px}
.toolrow .lvl.opt{color:var(--faint)}
.toolrow p{margin:2px 0 0;font-size:12.5px;color:var(--mute);line-height:1.45}
.toolrow .det{margin-top:4px;font-size:12px;color:var(--ink2);font-weight:650;word-break:break-all}
.toolrow .tr{display:flex;flex-direction:column;align-items:flex-end;gap:8px;flex:none}
.tstat{font-size:11.5px;font-weight:850;padding:4px 11px;border-radius:999px;white-space:nowrap}
.tstat.ok{background:var(--green-soft);color:var(--green)}
.tstat.bad{background:var(--red-soft);color:var(--red)}
.tstat.chk{background:var(--amber-soft);color:var(--amber)}
.toolsmsg{margin-top:14px;font-size:13px;font-weight:650;color:var(--ink2);line-height:1.55}
.toolsmsg.err{color:var(--red)}
.toolconfirm{margin-top:14px;padding:15px;border:1px solid var(--orange);border-radius:14px;background:var(--orange-soft);font-size:13.5px;line-height:1.55;color:var(--ink2)}
@keyframes spin{to{transform:rotate(360deg)}}

/* native viewer (v2.28 premium) */
#viewerOv{padding:16px;z-index:75;background:rgba(24,18,12,.72);backdrop-filter:blur(6px)}
.viewer{width:min(1120px,100%);height:min(94vh,100%);display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:22px;box-shadow:0 30px 80px rgba(0,0,0,.5);overflow:hidden;animation:up .3s cubic-bezier(.16,1,.3,1)}
.vw-bar{display:flex;align-items:center;gap:10px;padding:12px 16px;background:linear-gradient(180deg,var(--card),var(--card2));border-bottom:1px solid var(--line);flex-wrap:wrap}
.vw-ico{width:42px;height:42px;flex:none;display:grid;place-items:center;border-radius:13px;background:var(--orange-soft);color:var(--orange-d);font-size:20px}
.vw-title{flex:1;min-width:150px}
.vw-title b{display:block;font-weight:850;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink)}
.vw-chips{display:flex;gap:6px;margin-top:4px;flex-wrap:wrap}
.vw-chip{font-size:11px;font-weight:850;letter-spacing:.02em;padding:3px 10px;border-radius:999px;background:var(--card2);border:1px solid var(--line);color:var(--ink2);white-space:nowrap}
.vw-chip.tok{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.vw-chip.st{background:var(--amber-soft);color:var(--amber);border-color:transparent}
.vw-chip.st.ok{background:var(--green-soft);color:var(--green)}
.vw-group{display:flex;align-items:center;gap:4px;background:var(--card2);border:1px solid var(--line);border-radius:999px;padding:4px}
.vw-btn{border:0;background:transparent;border-radius:999px;min-width:36px;height:36px;padding:0 11px;font-weight:800;font-size:14px;cursor:pointer;color:var(--ink);transition:background .15s}
.vw-btn:hover:not(:disabled){background:var(--orange-soft)}
.vw-btn:disabled{opacity:.35;cursor:default}
.vw-btn.pri{background:var(--orange);color:#fff;padding:0 20px;height:44px;border-radius:999px;box-shadow:0 6px 18px rgba(234,88,12,.35)}
.vw-btn.pri:hover:not(:disabled){background:var(--orange-d)}
.vw-btn.x{border:1px solid var(--line);background:var(--card2)}
.vw-page{font-weight:850;min-width:58px;text-align:center;font-size:13.5px;color:var(--ink2)}
.vw-stage{flex:1;overflow:auto;background:radial-gradient(900px 600px at 50% 0%,#4a4034,#2b251d 70%);display:grid;place-items:center;padding:22px;position:relative}
.vw-stage img{max-width:100%;max-height:100%;object-fit:contain;background:#fff;border-radius:6px;box-shadow:0 18px 50px rgba(0,0,0,.55);transition:transform .15s,opacity .2s;animation:up .25s ease}
.vw-msg{color:#F7F2EA;font-weight:700;font-size:15px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:14px}
.vw-spin{width:42px;height:42px;border-radius:50%;border:4px solid rgba(247,242,234,.25);border-top-color:var(--orange);animation:spin .8s linear infinite}
.vw-hint{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);background:rgba(24,18,12,.75);color:#F7F2EA;font-size:11.5px;font-weight:700;padding:6px 14px;border-radius:999px;white-space:nowrap;pointer-events:none}
.toast{
  position:fixed;left:50%;bottom:30px;transform:translateX(-50%);z-index:80;
  background:var(--ink);color:var(--bg);font-weight:700;font-size:14px;
  padding:14px 24px;border-radius:999px;box-shadow:var(--shadow-lg);max-width:88vw;text-align:center;
}
#alerts{position:fixed;right:22px;bottom:22px;z-index:70;display:flex;flex-direction:column;gap:10px}
.alert{
  background:var(--ink);color:var(--bg);border-left:6px solid var(--orange);
  border-radius:16px;padding:16px 20px;font-weight:800;font-size:15px;box-shadow:var(--shadow-lg);
  animation:slidein .35s cubic-bezier(.16,1,.3,1);max-width:360px;
}
.alert small{display:block;font-weight:600;opacity:.75;margin-top:3px;font-size:13px}
@keyframes slidein{from{opacity:0;transform:translateX(24px)}to{opacity:1;transform:none}}
.fade{animation:up .45s cubic-bezier(.16,1,.3,1)}
@keyframes up{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:none}}
html.paused .fade,html.paused .pulse{animation:none}

/* vector icons (emoji in text is swapped for these by script) */
.vi{width:1.12em;height:1.12em;vertical-align:-.2em;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;overflow:visible}
.vi.dotc{stroke:none;width:.85em;height:.85em;vertical-align:-.08em}

@media(max-width:1120px){
  .side{width:216px;padding:18px 12px 14px}
  .page{padding:20px 20px 24px}
  .statusstrip,.kpis{grid-template-columns:repeat(2,1fr)}
  .tab small{display:none}
}


/* ---------- Wi-Fi Share (v2.35) ---------- */
.wifi-dev{display:flex;align-items:center;gap:12px;width:100%;text-align:left;padding:13px 15px;margin:0 0 9px;border:1.5px solid var(--line2);border-radius:15px;background:var(--card);color:var(--ink);cursor:pointer;font:inherit}
.wifi-dev:hover{border-color:var(--orange)}
.wifi-dev.on{border-color:var(--orange);background:var(--orange-soft,#FFF3EC)}
.wifi-dev b{display:block;font-size:15px}
.wifi-dev small{color:var(--mute);font-size:12.5px}
.wifi-dev .dot2{margin-left:auto;width:10px;height:10px;border-radius:50%;background:#16a34a;flex:none}
.wifi-file{display:flex;justify-content:space-between;gap:12px;padding:9px 2px;border-bottom:1px solid var(--line2);font-size:14px}
.wifi-file small{color:var(--mute)}
.wifi-barwrap{height:14px;border-radius:999px;background:var(--line2);overflow:hidden;margin:8px 0 6px}
.wifi-bar{height:100%;width:0;background:var(--orange);border-radius:999px;transition:width .3s}
.wifi-note{font-size:13px;color:var(--mute);line-height:1.55}
.wifi-code{font-size:26px;font-weight:900;letter-spacing:.35em;color:var(--orange-d)}
.wifi-bar.done{background:#16a34a}
.wifi-status{font-size:17px;font-weight:900;color:#15803d;margin:10px 0 2px}
.wifi-q{margin-top:8px}
.wifi-qrow{display:flex;align-items:center;gap:10px;padding:8px 11px;margin:0 0 7px;border:1.5px solid var(--line2);border-radius:12px;font-size:13.5px}
.wifi-qrow .qn{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:700}
.wifi-qrow .qs{color:var(--mute);font-size:12.5px;white-space:nowrap}
.wifi-qrow .qp{font-weight:900;white-space:nowrap}
.wifi-qrow.complete{border-color:#16a34a;background:#f0fdf4;color:#14532d}
.wifi-qrow.complete .qp,.wifi-qrow.complete .qs{color:#15803d}
.cust-wrap{display:flex;gap:22px;align-items:center;flex-wrap:wrap}
.cust-qr{width:232px;height:232px;flex:none;background:#fff;border:1.5px solid var(--line2);border-radius:18px;display:flex;align-items:center;justify-content:center;padding:10px;text-align:center}
.cust-qr img{width:210px;height:210px;display:block}
.cust-qr canvas,.cust-qr table{margin:auto}
.cust-side{flex:1;min-width:260px}
.cust-url{font-family:ui-monospace,Consolas,monospace;font-size:15px;font-weight:800;word-break:break-all;background:var(--orange-soft,#FFF3EC);border:1.5px solid var(--line2);border-radius:12px;padding:11px 13px;margin:10px 0}
.cust-steps{margin:8px 0 4px;padding-left:20px;line-height:1.65;font-size:14px}
.cust-req{border:2px solid var(--orange);background:var(--orange-soft,#FFF3EC);border-radius:16px;padding:15px 16px;margin:0 0 14px}
.cust-req h4{font-size:16.5px;margin:0 0 4px}
.cust-req .rf{font-size:13.5px;line-height:1.6;word-break:break-all}
.cust-req .rmeta{font-size:12.5px;opacity:.75;margin-top:5px}
.cust-req .btnbar{margin-top:12px}
.btn.green{background:#15803d;border-color:#15803d;color:#fff}
.btn.green:hover{background:#166534;border-color:#166534}
.toast-ok{background:#15803d!important;color:#fff!important}
/* ---------- Cyber Tools (v2.42) ---------- */
.cy-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(196px,1fr));gap:12px}
.cy-tile{display:flex;gap:12px;align-items:flex-start;text-align:left;padding:16px;border:1.5px solid var(--line);border-radius:16px;background:var(--card);color:var(--ink);cursor:pointer;font:inherit;transition:border-color .15s,transform .1s}
.cy-tile:hover{border-color:var(--orange)}
.cy-tile:active{transform:scale(.985)}
.cy-tile .ci{width:44px;height:44px;flex:none;border-radius:13px;display:grid;place-items:center;background:var(--orange-soft);color:var(--orange-d)}
.cy-tile .ci .vi{width:23px;height:23px}
.cy-tile b{display:block;font-size:14.5px;line-height:1.3}
.cy-tile small{display:block;color:var(--mute);font-size:12px;margin-top:3px;line-height:1.45}
.cy-row{display:flex;gap:12px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px}
.cy-f{display:flex;flex-direction:column;gap:6px;font-weight:700;font-size:13px;min-width:150px;flex:1}
.cy-f small{color:var(--mute);font-weight:500;font-size:12px}
.cy-f input,.cy-f select,.cy-f textarea{width:100%}
.cy-check{display:flex;gap:9px;align-items:center;font-weight:650;font-size:13.5px;padding:10px 0}
.cy-check input{width:19px;height:19px;accent-color:var(--orange)}
.cy-files.cy-over{border-color:#ea580c!important;background:#fff7ed;box-shadow:0 0 0 3px rgba(234,88,12,.18)}[data-theme=dark] .cy-files.cy-over{background:#2a1a0c}.cy-drop-hint{display:flex;align-items:center;gap:8px;color:#c2410c;font-weight:750;font-size:13px;margin:2px 0 6px}.cy-drop-hint .vi{width:18px;height:18px}.cy-chain{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:12px}.cy-chain b{font-size:13px;margin-right:2px}
.cy-files{border:1.5px dashed var(--line);border-radius:14px;padding:13px 15px;margin-bottom:12px;background:var(--card2)}
.cy-files .fn{display:flex;justify-content:space-between;gap:10px;font-size:13.5px;padding:4px 0;word-break:break-all}
.cy-files .fn small{color:var(--mute);white-space:nowrap}
#cyStageWrap{margin-top:16px;background:linear-gradient(145deg,#fff7ed,#ffedd5);border:1px solid #fed7aa;border-radius:18px;padding:18px;box-shadow:0 18px 40px rgba(234,88,12,.16)}#cyStageCap{font-weight:800;margin:0 0 12px;color:#9a3412}#cyNextBar{display:flex;justify-content:flex-end;margin-top:14px}#cyNextBtn{font-size:16px;padding:12px 28px;border-radius:12px}
#cyStage{position:relative;display:inline-block;max-width:100%;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:#fff}
#cyPreview{display:block;width:100%;max-height:74vh;object-fit:contain;background:#fff;border-radius:12px;box-shadow:0 10px 30px rgba(15,23,42,.22)}
#cyOverlay{position:absolute;inset:0}
.cy-word{position:absolute;border:1.5px solid rgba(234,88,12,.0);border-radius:3px;cursor:pointer;padding:0;background:transparent}
.cy-word:hover{border-color:rgba(234,88,12,.9);background:rgba(234,88,12,.14)}
.cy-word.edited{border-color:#15803d;background:rgba(21,128,61,.18)}
.cy-box{position:absolute;border:2px solid var(--orange);background:rgba(234,88,12,.14);border-radius:3px}
.cy-out{display:flex;gap:10px;align-items:center;flex-wrap:wrap;border:1.5px solid var(--line2);border-radius:13px;padding:11px 14px;margin-top:10px;font-size:13.5px}
.cy-out b{word-break:break-all}
.cy-out small{color:var(--mute)}
.cy-out .sp{flex:1}
.cy-items{width:100%;border-collapse:collapse;margin-bottom:10px}
.cy-items th{text-align:left;font-size:12px;color:var(--mute);padding:6px}
.cy-items td{padding:4px 6px}
.cy-items input{padding:9px 11px}
.cy-tpl{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
.cy-tpl button{width:44px;height:56px;border-radius:9px;border:2px solid var(--line);cursor:pointer;color:#fff;font-weight:800;font-size:13px}
.cy-tpl button.on{border-color:var(--ink);box-shadow:0 0 0 3px var(--orange-soft)}
.cy-indet{animation:cyIndet 1.1s ease-in-out infinite alternate}@keyframes cyIndet{from{margin-left:0}to{margin-left:65%}}
.cy-live{border:1px solid var(--line);border-radius:14px;overflow:hidden;background:#fff;color:#171410;margin-top:12px}
.cy-live .hd{padding:16px 20px;color:#fff}
.cy-live .bd{padding:14px 20px;font-size:13.5px;line-height:1.6;white-space:pre-wrap}
.cy-live h4{margin:12px 0 4px;font-size:12px;letter-spacing:.08em}
input[type=range]{accent-color:var(--orange);width:100%}
.bot-sect{display:flex;align-items:baseline;gap:12px;margin:20px 2px 12px}.bot-sect:first-of-type{margin-top:4px}.bot-sect h3{font-size:19px;margin:0}.bot-sect p{color:var(--mute);font-size:13px;margin:0}
.cy-wifi-head{display:flex;align-items:flex-start;gap:12px}.cy-wifi-head .pagehead{flex:1;margin-bottom:14px}
.cy-hero{display:flex;justify-content:space-between;gap:18px;align-items:center;padding:20px 22px;border-radius:20px;margin-bottom:14px;color:#fff;background:linear-gradient(120deg,#7c2d12,#ea580c 48%,#f59e0b);box-shadow:0 14px 34px rgba(234,88,12,.28);position:relative;overflow:hidden}
.cy-hero:after{content:"";position:absolute;inset:-60% -20%;background:linear-gradient(105deg,transparent 42%,rgba(255,255,255,.28) 50%,transparent 58%);transform:translateX(-35%);pointer-events:none}
.cy-hero h2{font-size:28px;margin:0 0 5px;letter-spacing:-.02em}.cy-hero p{margin:0;max-width:760px;line-height:1.55;color:#fff7ed;font-size:14px}
.cy-hero-badge{flex:none;text-align:center;font-size:28px;font-weight:900;line-height:1;background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.45);border-radius:16px;padding:13px 16px;backdrop-filter:blur(4px);z-index:1}.cy-hero-badge small{display:block;font-size:11px;font-weight:700;margin-top:5px;text-transform:uppercase;letter-spacing:.08em}
.cy-search{display:flex;align-items:center;gap:10px;background:var(--card);border:1.5px solid var(--line);border-radius:999px;padding:7px 8px 7px 16px;box-shadow:0 5px 18px rgba(0,0,0,.06);margin-bottom:12px}.cy-search .vi{width:20px;height:20px;color:var(--orange-d);flex:none}.cy-search input{flex:1;border:0!important;outline:0;background:transparent!important;font-size:15px;padding:8px 0!important}
.cy-cats{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}.cy-cat{border:1.5px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:8px 14px;font:inherit;font-weight:750;font-size:13px;cursor:pointer}.cy-cat:hover{border-color:var(--orange)}.cy-cat.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.cy-grid{grid-template-columns:repeat(auto-fill,minmax(218px,1fr));gap:13px}
.cy-tile{position:relative;overflow:hidden;padding:17px;border-radius:18px;box-shadow:0 4px 16px rgba(0,0,0,.05);transition:transform .16s,border-color .16s,box-shadow .16s}
.cy-tile:before{content:"";position:absolute;inset:0;background:linear-gradient(115deg,transparent 35%,rgba(255,255,255,.35) 50%,transparent 65%);transform:translateX(-120%);transition:transform .45s;pointer-events:none}
.cy-tile:hover{transform:translateY(-3px);box-shadow:0 13px 28px rgba(0,0,0,.12)}.cy-tile:hover:before{transform:translateX(120%)}
.cy-tile .ci{width:50px;height:50px;border-radius:15px;color:#fff;background:linear-gradient(135deg,var(--g1,#ea580c),var(--g2,#f59e0b));box-shadow:0 8px 18px rgba(0,0,0,.18)}.cy-tile .ci .vi{width:26px;height:26px}
.cy-tile b{font-size:15.5px}.cy-tile .cy-catlab{display:inline-block;margin-top:8px;font-size:10.5px;font-weight:850;letter-spacing:.06em;text-transform:uppercase;color:var(--orange-d);background:var(--orange-soft);padding:3px 7px;border-radius:999px}
.cy-fav{position:absolute;top:9px;right:9px;border:0;background:transparent;color:#c7bcae;font-size:19px;cursor:pointer;line-height:1;padding:4px}.cy-fav.on{color:#f59e0b}
@media(max-width:760px){.cy-hero{align-items:flex-start}.cy-hero-badge{display:none}}

/* ============================================================
   v2.64 PRO DESIGN LAYER — designer polish over the whole app
   Layered depth · gradient accents · glass sidebar · motion
   ============================================================ */
:root{
  --bg:#F4EFE6; --card:#FFFFFF; --card2:#FAF6EE; --line:#E7DCC8; --line2:#EFE6D6;
  --shadow:0 1px 2px rgba(60,40,10,.05),0 12px 32px -20px rgba(60,40,10,.35);
  --shadow-lg:0 4px 10px rgba(60,40,10,.07),0 32px 64px -28px rgba(60,40,10,.45);
  --grad:linear-gradient(120deg,#C2410C,#EA580C 55%,#F59E0B);
  --r:22px;
}
[data-theme=dark]{
  --bg:#100E0B; --card:#1C1813; --card2:#231E17; --line:#37301F; --line2:#2C261B;
  --grad:linear-gradient(120deg,#EA580C,#F97316 55%,#FBBF24);
}
body{
  background:
    radial-gradient(1100px 520px at 85% -10%,rgba(245,158,11,.16),transparent 60%),
    radial-gradient(900px 500px at -10% 110%,rgba(234,88,12,.10),transparent 60%),
    var(--bg);
}
[data-theme=dark] body{
  background:
    radial-gradient(1100px 520px at 85% -10%,rgba(249,115,22,.14),transparent 60%),
    radial-gradient(900px 500px at -10% 110%,rgba(234,88,12,.10),transparent 60%),
    var(--bg);
}
/* ---- sidebar: deep gradient, glow, glass bottom card ---- */
.side{
  width:272px;padding:20px 16px 16px;gap:8px;
  background:linear-gradient(178deg,#241B10 0%,#171208 46%,#100C07 100%);
  box-shadow:inset -1px 0 0 rgba(251,146,60,.14),12px 0 32px -24px rgba(0,0,0,.55);
  scrollbar-width:none;
}
.side::-webkit-scrollbar{width:0}
.brand{padding:4px 8px 18px;margin-bottom:14px;border-bottom:1px solid rgba(251,146,60,.16)}
.logo{border-radius:16px;box-shadow:0 12px 26px -10px rgba(234,88,12,.8),0 0 0 1px rgba(255,255,255,.08)}
.brand h1{font-size:17px}
.brand h1 .ver{background:rgba(251,146,60,.14);color:#FDBA74;border-color:rgba(251,146,60,.3)}
.navlabel{color:#8A7B63;padding:2px 12px 8px}
.tab{padding:13px 14px;border-radius:14px;font-size:14.5px;transition:background .18s,color .18s,transform .18s,box-shadow .18s}
.tab:hover{background:rgba(255,255,255,.055);transform:translateX(2px)}
.tab.on{background:var(--grad);box-shadow:0 14px 28px -12px rgba(234,88,12,.95),inset 0 1px 0 rgba(255,255,255,.35)}
.tab.on .vi{opacity:1}
.poster{
  margin-top:14px;border-radius:18px;padding:16px 12px 14px;
  background:linear-gradient(165deg,rgba(251,146,60,.14),rgba(255,255,255,.03) 55%);
  border:1px solid rgba(251,146,60,.28);border-top:3px solid var(--orange);
  box-shadow:0 18px 36px -24px rgba(0,0,0,.8);
  transition:transform .18s,border-color .18s;
}
.poster:hover{transform:translateY(-2px);border-color:rgba(251,146,60,.55)}
.poster img{border-radius:14px;box-shadow:0 10px 24px -12px rgba(0,0,0,.7)}
.sidecard{
  border-radius:18px;padding:16px;
  background:linear-gradient(170deg,rgba(255,255,255,.06),rgba(255,255,255,.02));
  border:1px solid rgba(251,146,60,.18);
  box-shadow:0 18px 36px -24px rgba(0,0,0,.85),inset 0 1px 0 rgba(255,255,255,.06);
}
.chip b{font-size:15px}
.kv{border-top-color:rgba(255,255,255,.09)}
.ib,.toolsbtn{background:rgba(255,255,255,.045);border-color:rgba(255,255,255,.10);border-radius:13px;transition:background .16s,border-color .16s,transform .16s}
.ib:hover,.toolsbtn:hover{background:rgba(251,146,60,.14);border-color:rgba(251,146,60,.45);transform:translateY(-1px)}
.syncbtn{background:var(--grad);box-shadow:0 8px 18px -8px rgba(234,88,12,.9)}
.side .pause{
  margin-top:12px;padding:15px 12px;border-radius:14px;font-size:15px;letter-spacing:.01em;
  background:linear-gradient(120deg,#B45309,#D97706 60%,#F59E0B);
  box-shadow:0 16px 30px -14px rgba(217,119,6,.95),inset 0 1px 0 rgba(255,255,255,.35);
  transition:transform .16s,box-shadow .16s,filter .16s;
}
.side .pause:hover{transform:translateY(-1px);filter:brightness(1.06)}
.side .pause.on{background:linear-gradient(120deg,#166534,#15803D 60%,#22C55E);box-shadow:0 16px 30px -14px rgba(21,128,61,.95),inset 0 1px 0 rgba(255,255,255,.35)}
/* ---- content frame ---- */
.page{padding:26px 30px 28px;scrollbar-width:thin}
.page::-webkit-scrollbar{width:10px}
.page::-webkit-scrollbar-thumb{background:#D8C9AC;border:3px solid transparent;background-clip:padding-box;border-radius:8px}
[data-theme=dark] .page::-webkit-scrollbar-thumb{background:#453B28;border:3px solid transparent;background-clip:padding-box}
.pagehead{margin-bottom:20px;position:relative;padding-left:18px}
.pagehead:before{content:"";position:absolute;left:0;top:4px;bottom:4px;width:5px;border-radius:99px;background:var(--grad);box-shadow:0 6px 14px -6px rgba(234,88,12,.8)}
.pagehead h2{font-size:30px;letter-spacing:-.03em}
.pagehead p{font-size:14.5px;margin-top:6px}
footer{
  padding:12px 30px;font-size:12.5px;
  background:linear-gradient(180deg,var(--card),var(--card2));
  border-top:1px solid var(--line);box-shadow:0 -12px 28px -24px rgba(60,40,10,.5);
}
footer .r{color:var(--orange-d)}
/* ---- cards & controls ---- */
.glass,.card{border-radius:var(--r);border-color:var(--line);box-shadow:var(--shadow)}
.card{padding:22px}
.ch .ci{
  width:50px;height:50px;border-radius:16px;color:#fff;background:var(--grad);
  box-shadow:0 12px 24px -12px rgba(234,88,12,.9),inset 0 1px 0 rgba(255,255,255,.4);
}
.ch h2{font-size:18.5px}
.btn{border-radius:14px;padding:12px 19px;transition:background .16s,border-color .16s,transform .14s,box-shadow .16s}
.btn:hover{transform:translateY(-1px);box-shadow:0 10px 22px -16px rgba(60,40,10,.55)}
.btn.pri{background:var(--grad);border-color:transparent;box-shadow:0 14px 28px -14px rgba(234,88,12,.95),inset 0 1px 0 rgba(255,255,255,.35)}
.btn.pri:hover{filter:brightness(1.05);background:var(--grad)}
.btn.go{background:linear-gradient(120deg,#166534,#15803D 60%,#22C55E);border-color:transparent;box-shadow:0 14px 28px -14px rgba(21,128,61,.9),inset 0 1px 0 rgba(255,255,255,.3)}
input[type=text],input[type=password],input[type=time],input[type=number],select,textarea{
  border-radius:14px;background:var(--card2);border:1.5px solid var(--line);padding:13px 15px;
}
input:focus,select:focus,textarea:focus{background:var(--card);border-color:var(--orange);box-shadow:0 0 0 4px rgba(234,88,12,.15)}
.sw{width:58px;height:33px;box-shadow:inset 0 2px 6px rgba(0,0,0,.18)}
.sw:after{width:25px;height:25px}
.sw.on{background:linear-gradient(120deg,#15803D,#22C55E)}
.sw.on:after{left:29px}
.seg{border-radius:15px;padding:5px}
.seg button{border-radius:11px;padding:10px 17px}
.seg button.on{background:var(--grad);color:#fff;box-shadow:0 8px 18px -10px rgba(234,88,12,.9)}
[data-theme=dark] .seg button.on{background:var(--grad);color:#fff}
.stat{border-radius:18px;background:linear-gradient(180deg,var(--card),var(--card2))}
.fl{padding:10px 18px;transition:all .16s}
.fl:hover{transform:translateY(-1px);border-color:var(--orange)}
.fl.on{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 10px 22px -12px rgba(234,88,12,.9)}
[data-theme=dark] .fl.on{background:var(--grad);border-color:transparent;color:#fff}
/* ---- queue ---- */
.statusstrip .b{border-radius:18px;padding:16px 18px;background:linear-gradient(180deg,var(--card),var(--card2))}
.kpi{border-radius:20px;padding:20px 22px;overflow:hidden;transition:transform .18s,box-shadow .18s}
.kpi:before{content:"";position:absolute;left:0;right:0;top:0;height:4px;background:var(--grad)}
.kpi.k2:before{background:linear-gradient(90deg,#15803D,#22C55E)}
.kpi.k3:before{background:linear-gradient(90deg,#57504A,#A79C8C)}
.kpi.k4:before{background:linear-gradient(90deg,#B45309,#F59E0B)}
.kpi:hover{transform:translateY(-2px);box-shadow:var(--shadow-lg)}
.kpi b{font-size:36px}
.kpi i{width:44px;height:44px;border-radius:15px;color:#fff;background:var(--grad);box-shadow:0 10px 20px -10px rgba(234,88,12,.85)}
.kpi.k2 i{background:linear-gradient(135deg,#15803D,#22C55E);color:#fff}
.kpi.k3 i{background:linear-gradient(135deg,#44403C,#78716C);color:#fff}
.kpi.k4 i{background:linear-gradient(135deg,#B45309,#F59E0B);color:#fff}
.job{border-radius:20px;padding:20px 22px 18px 28px}
.job:before{width:7px;background:linear-gradient(180deg,var(--ac,var(--orange)),transparent 160%)}
.job:hover{transform:translateY(-1px)}
.amt{font-size:33px}
.jthumb{border-radius:16px;box-shadow:0 12px 24px -16px rgba(60,40,10,.6)}
.empty{border-radius:22px}
.empty big{background:var(--grad);color:#fff;box-shadow:0 18px 34px -16px rgba(234,88,12,.9)}
/* ---- whatsapp / telegram ---- */
.bot-sect{margin:26px 2px 14px}
.bot-sect h3{font-size:22px;letter-spacing:-.02em;position:relative;padding-left:16px}
.bot-sect h3:before{content:"";position:absolute;left:0;top:3px;bottom:3px;width:5px;border-radius:99px;background:linear-gradient(180deg,#15803D,#22C55E)}
.bot-sect:last-of-type h3:before{background:linear-gradient(180deg,#0F766E,#2DD4BF)}
.flow li{border-radius:18px;background:linear-gradient(180deg,var(--card),var(--card2))}
.flow li::before{background:var(--grad);box-shadow:0 8px 16px -8px rgba(234,88,12,.9)}
.cmds div{border-radius:16px;background:linear-gradient(180deg,var(--card),var(--card2))}
#waLog,#log{border-radius:18px;background:linear-gradient(180deg,#1D1710,#14100B);box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 18px 36px -26px rgba(0,0,0,.8)}
.pinbox{background:linear-gradient(120deg,#171208,#2A1E0E);border:1px solid rgba(251,146,60,.35)}
/* ---- printers & rules ---- */
.rl,.pc{border-radius:20px;background:linear-gradient(180deg,var(--card),var(--card2))}
.rl:hover,.pc:hover{transform:translateY(-2px);box-shadow:var(--shadow-lg);border-color:#DCC9A3}
[data-theme=dark] .rl:hover,[data-theme=dark] .pc:hover{border-color:#55482C}
.ri,.pc .ic{color:#fff;background:var(--grad);box-shadow:0 10px 20px -10px rgba(234,88,12,.85)}
.pc:nth-child(2) .ic,.rl:nth-child(2) .ri{background:linear-gradient(135deg,#7C3AED,#DB2777)}
.pc:nth-child(3) .ic,.rl:nth-child(3) .ri{background:linear-gradient(135deg,#0F766E,#22C55E)}
.pc:nth-child(4) .ic{background:linear-gradient(135deg,#0369A1,#38BDF8)}
.pc:nth-child(5) .ic{background:linear-gradient(135deg,#B45309,#F59E0B)}
.pc:nth-child(6) .ic{background:linear-gradient(135deg,#44403C,#78716C)}
.mini{border-radius:13px;transition:all .15s}
.mini:hover{border-color:var(--orange);color:var(--orange-d);transform:translateY(-1px)}
/* ---- counter ---- */
.nc-kpi{border-radius:20px;padding:18px 20px;overflow:hidden;transition:transform .18s,box-shadow .18s}
.nc-kpi:before{width:5px;background:var(--grad)}
.nc-kpi:hover{transform:translateY(-2px);box-shadow:var(--shadow-lg)}
.nc-kpi b{font-size:30px}
.nc-refresh{border-radius:20px;transition:all .16s}
.nc-refresh:hover{background:var(--grad);color:#fff;transform:translateY(-2px)}
.nc-card{border-radius:20px;padding:20px}
.nc-ic{width:38px;height:38px;border-radius:13px;color:#fff;background:var(--grad);box-shadow:0 10px 20px -10px rgba(234,88,12,.85)}
.nc-card:nth-child(2) .nc-ic{background:linear-gradient(135deg,#15803D,#22C55E)}
.nc-card:nth-child(3) .nc-ic{background:linear-gradient(135deg,#0369A1,#38BDF8)}
.nc-prices .a3wrap{border-radius:14px}
/* ---- cyber tools ---- */
.cy-hero{
  padding:26px 28px;border-radius:24px;
  background:
    radial-gradient(420px 220px at 92% -30%,rgba(255,255,255,.35),transparent 60%),
    radial-gradient(300px 200px at 70% 130%,rgba(124,45,18,.55),transparent 60%),
    linear-gradient(118deg,#7C2D12,#C2410C 34%,#EA580C 62%,#F59E0B);
  box-shadow:0 24px 48px -22px rgba(194,65,12,.75),inset 0 1px 0 rgba(255,255,255,.35);
}
.cy-hero h2{font-size:32px;letter-spacing:-.025em}
.cy-hero-badge{border-radius:18px;background:rgba(255,255,255,.16);backdrop-filter:blur(6px)}
.cy-search{border-radius:18px;padding:9px 10px 9px 18px;box-shadow:var(--shadow)}
.cy-search:focus-within{border-color:var(--orange);box-shadow:0 0 0 4px rgba(234,88,12,.15),var(--shadow)}
.cy-cat{padding:10px 17px;transition:all .16s}
.cy-cat:hover{transform:translateY(-1px)}
.cy-cat.on{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 10px 22px -12px rgba(234,88,12,.9)}
.cy-tile{border-radius:20px;padding:19px;background:linear-gradient(180deg,var(--card),var(--card2))}
.cy-tile:hover{transform:translateY(-4px);border-color:#EBC9A0;box-shadow:0 22px 40px -24px rgba(60,40,10,.55)}
[data-theme=dark] .cy-tile:hover{border-color:#55482C}
.cy-tile .ci{width:54px;height:54px;border-radius:17px}
.cy-tile b{font-size:16px}
#cyStageWrap{border-radius:22px;padding:20px;background:linear-gradient(150deg,#FFF7ED,#FFE8D2);box-shadow:0 24px 48px -26px rgba(194,65,12,.55)}
[data-theme=dark] #cyStageWrap{background:linear-gradient(150deg,#2A1D10,#1E1509);border-color:#55482C}
[data-theme=dark] #cyStageCap{color:#FDBA74}
#cyNextBtn{border-radius:15px;padding:14px 32px;font-size:16.5px}
.cy-files{border-radius:18px}
.cy-out{border-radius:16px;background:linear-gradient(180deg,var(--card),var(--card2))}
/* ---- modal / toast / viewer ---- */
.ov{background:rgba(24,16,8,.58);backdrop-filter:blur(7px)}
.modal{border-radius:26px;padding:34px;box-shadow:var(--shadow-lg);animation:up .32s cubic-bezier(.16,1,.3,1)}
.modal h3{font-size:23px}
.toolrow{border-radius:17px;background:linear-gradient(180deg,var(--card),var(--card2))}
.toast{background:linear-gradient(120deg,#241B10,#171208);border:1px solid rgba(251,146,60,.4);box-shadow:0 24px 48px -20px rgba(0,0,0,.7)}
.alert{border-radius:18px;background:linear-gradient(120deg,#241B10,#171208);border:1px solid rgba(251,146,60,.35);border-left:6px solid var(--orange)}
.viewer{border-radius:26px}
/* ---- compact window (min size) ---- */
@media(max-width:1120px){
  .side{width:228px;padding:16px 12px 12px}
  .page{padding:20px 20px 22px}
  .pagehead h2{font-size:25px}
  .card{padding:18px}
  footer{padding:10px 20px}
}
@media(max-height:900px){
  .poster img{width:78px}
  .sidecard{padding:12px 13px}
  .side .pause{padding:12px;margin-top:9px}
}
@media(max-height:760px){.poster{display:none}}
@media(prefers-reduced-motion:reduce){
  *{transition:none!important;animation:none!important}
}

footer.glass{border-radius:0;border-left:0;border-right:0;border-bottom:0}
@media(max-width:1120px){
  .brand{gap:10px}.logo,.logo svg{width:44px;height:44px}
  .brand h1{font-size:15px}.brand h1 .ver{font-size:9.5px;padding:2px 6px;margin-left:4px}
  .tab{font-size:13.5px;padding:11px 11px;gap:9px}
  .tab .dot{width:8px;height:8px}
  .kv{gap:6px}.kv small{font-size:10px}
  .syncbtn{padding:5px 9px;font-size:12px}
}
@media(max-height:760px){
  .brand{padding-bottom:10px;margin-bottom:8px}
  .tab{padding-top:9px;padding-bottom:9px}
  .sidecard{padding:11px 12px}
  .kv{margin-top:8px;padding-top:8px}
  .siderow{margin-top:9px}.ib{height:38px}
  .toolsbtn{height:36px;margin-top:7px}
  .side .pause{padding:11px;margin-top:8px;font-size:14px}
}

@media(max-width:1120px){
  .side{width:244px}
  .kv small,.kv b{white-space:nowrap}
  .toolsbtn{white-space:nowrap;font-size:13px}
  #bUpdate{font-size:11px}
}

/* ============================================================
   v2.65 SaaS REDESIGN LAYER — UI only, logic untouched
   charcoal sidebar #18181b · orange #f97316 · workspace #f8fafc
   ============================================================ */
:root{--orange:#f97316;--orange-d:#ea580c;--orange-soft:#fff7ed;--bg:#f8fafc;--card:#ffffff;--card2:#f8fafc;
 --line:#e2e8f0;--line2:#eef2f7;--ink:#18181b;--ink2:#3f3f46;--mute:#64748b;--faint:#94a3b8;
 --side:#18181b;--side2:#27272a;--side-line:#3f3f46;--side-mute:#a1a1aa;--r:13px;
 --shadow:0 1px 2px rgba(15,23,42,.05),0 8px 24px -18px rgba(15,23,42,.25);
 --shadow-lg:0 2px 6px rgba(15,23,42,.06),0 24px 48px -24px rgba(15,23,42,.35)}
[data-theme=dark]{--bg:#111113;--card:#1c1c1f;--card2:#232327;--line:#333338;--line2:#2a2a2e;--ink:#fafafa;--ink2:#e4e4e7;--mute:#a1a1aa;--side:#18181b;--side2:#27272a;--side-line:#3f3f46}
body{font-family:Inter,"Segoe UI Variable Text","Segoe UI","Noto Sans Bengali",system-ui,sans-serif;font-size:14px}
b,strong,.kpi b,.nc-kpi b,.amt,.tok{font-variant-numeric:tabular-nums}
/* sidebar 240 */
.side{width:240px;padding:16px 14px 12px;background:#18181b}
.brand{padding:2px 6px 14px}.logo,.logo svg{width:44px;height:44px}.logo{border-radius:12px}
.brand h1{font-size:15px}.brandlive{display:flex;align-items:center;gap:6px;margin-top:3px;font-size:11px;color:#a1a1aa;font-weight:600}
.brandlive i{width:8px;height:8px;border-radius:50%;background:#22c55e;box-shadow:0 0 0 3px rgba(34,197,94,.2);flex:none}
.tab{padding:11px 10px;border-radius:10px;font-size:13px;gap:8px}.tab .vi{width:18px;height:18px}
.tab.on{background:#f97316;box-shadow:0 10px 22px -12px rgba(249,115,22,.9)}
.navpill{margin-left:auto;font-size:9.5px;font-weight:800;padding:2px 6px;letter-spacing:-.02em;border-radius:999px;background:#27272a;border:1px solid #3f3f46;color:#d4d4d8;white-space:nowrap}
.tab.on .navpill{background:rgba(255,255,255,.2);border-color:transparent;color:#fff}
.tab small{margin-left:auto}
.poster.compact{display:flex;align-items:center;gap:11px;text-align:left;padding:12px 13px;margin-top:12px;border:1px solid #3f3f46;border-top:1px solid #3f3f46;background:#27272a;border-radius:12px}
.poster.compact:hover{border-color:#f97316;background:#2e2e33}
.poster.compact .vi{width:24px;height:24px;color:#fb923c;flex:none}
.poster.compact b{display:block;font-size:13.5px;color:#fafafa;margin:0}
.poster.compact small{display:block;font-size:11px;color:#a1a1aa;margin-top:1px}
.poster-qr-src{display:none!important}
.sidecard{background:#1f1f22;border:1px solid #333338;border-radius:14px;padding:13px}
.chip b{font-size:13.5px}.chip span{font-size:11.5px}
.side .pause{width:100%;margin-top:11px;padding:12px;border-radius:10px;background:#f59e0b;color:#1c1005;font-weight:850;border:0}
.side .pause.on{background:#22c55e;color:#052e12}
.syncnow{width:100%;margin-top:9px;padding:10px;border-radius:10px;border:1px solid #3f3f46;background:#27272a;color:#fafafa;font-weight:750;display:flex;align-items:center;justify-content:center;gap:8px}
.syncnow:hover{border-color:#f97316}.syncnow .vi{width:17px;height:17px}
.syncnow.spin .vi{animation:spin 1s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}
.synclast{text-align:center;font-size:11px;color:#a1a1aa;margin-top:6px}.synclast b{color:#e4e4e7}
.toolsbtn{width:100%;margin-top:10px;padding:10px 6px;border-radius:10px;font-size:12.5px;white-space:nowrap}
.siderow{margin-top:9px}.ib{height:38px;border-radius:10px}
#bSettings{flex:none}
.sidefoot{margin-top:11px;padding-top:10px;border-top:1px solid #333338;font-size:10.5px;color:#a1a1aa;text-align:center;line-height:1.5}
/* top header */
.topbar{flex:none;position:sticky;top:0;z-index:30;display:flex;align-items:center;gap:16px;padding:11px 22px;background:var(--card);border-bottom:1px solid var(--line)}
.tb-title{min-width:150px}.tb-title h2{margin:0;font-size:18px;font-weight:850;letter-spacing:-.02em;white-space:nowrap}
.tb-title p{margin:1px 0 0;font-size:11.5px;color:var(--mute);white-space:nowrap}
.tb-search{flex:1;min-width:210px;max-width:520px;position:relative;display:flex;align-items:center}
.tb-search>.vi{position:absolute;left:12px;width:18px;height:18px;color:var(--faint);pointer-events:none}
.tb-search input{width:100%;padding:10px 14px 10px 38px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);font:inherit;font-size:13.5px;outline:none}
.tb-search input:focus{border-color:#f97316;box-shadow:0 0 0 3px rgba(249,115,22,.16);background:var(--card)}
.tb-results{position:absolute;top:calc(100% + 6px);left:0;right:0;background:var(--card);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow-lg);padding:6px;z-index:50;max-height:340px;overflow:auto}
.tb-results button{display:flex;width:100%;align-items:center;gap:10px;text-align:left;padding:9px 10px;border:0;border-radius:8px;background:none;color:var(--ink);font:inherit;font-size:13px}
.tb-results button:hover{background:var(--orange-soft)}
.tb-results small{margin-left:auto;color:var(--mute);font-size:11px;white-space:nowrap}
.tb-results .none{padding:10px;color:var(--mute);font-size:13px}
.tb-pills{margin-left:auto;display:flex;align-items:center;gap:8px;flex:none}
.tb-pill{display:inline-flex;align-items:center;gap:5px;padding:7px 9px;border:1px solid var(--line);border-radius:999px;background:var(--bg);color:var(--ink2);font:inherit;font-size:12px;font-weight:700;white-space:nowrap}
button.tb-pill:hover{border-color:#f97316}
.tb-pill b{color:var(--mute)}.tb-pill.on b{color:#16a34a}.tb-pill.shop.on{border-color:#bbf7d0;background:#f0fdf4}
.tb-pill.shop:not(.on) b{color:#dc2626}
[data-theme=dark] .tb-pill.shop.on{background:#12291a}
.tb-pill.printer{max-width:168px}.tb-pill.printer b{color:var(--ink);overflow:hidden;text-overflow:ellipsis}
/* workspace */
.page{padding:18px 22px 20px}
.page>.pagehead{display:none}
.glass,.card,.nc-card,.kpi,.nc-kpi,.job,.rl,.pc{border-radius:13px;border:1px solid var(--line);box-shadow:var(--shadow)}
.card{padding:18px}.btn{border-radius:10px;padding:10px 16px}
.btn.pri{background:#f97316;border-color:#f97316}.btn.pri:hover{background:#ea580c;border-color:#ea580c}
input,select,textarea{border-radius:10px!important}
input:focus,select:focus,textarea:focus{border-color:#f97316!important;box-shadow:0 0 0 3px rgba(249,115,22,.15);outline:none}
.ch .ci{width:42px;height:42px;border-radius:11px}.ch h2{font-size:16.5px}
/* counter */
.nc-subtabs{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 16px;background:var(--card);border:1px solid var(--line);border-radius:999px;padding:5px;width:fit-content;max-width:100%}
.nc-subtabs button{border:0;background:none;padding:9px 17px;border-radius:999px;font:inherit;font-size:13.5px;font-weight:750;color:var(--mute);white-space:nowrap}
.nc-subtabs button.on{background:#f97316;color:#fff;box-shadow:0 8px 18px -10px rgba(249,115,22,.9)}
.nc-hero{grid-template-columns:repeat(5,minmax(0,1fr)) 46px}.nc-kpi{min-width:0}.nc-kpi small,.nc-kpi em{overflow-wrap:anywhere}
.nc-kpi.clickable{cursor:pointer}.nc-kpi.clickable:hover{border-color:#f97316}
.nc-daily{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);gap:16px;align-items:start}
.nc-col{display:flex;flex-direction:column;gap:16px;min-width:0}
.nc-webgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;align-items:start}
.nc-single{max-width:760px}
.nc-drop{position:relative;border:1.8px dashed #cbd5e1;border-radius:13px;padding:20px 16px;text-align:center;background:var(--bg);cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:3px}
.nc-drop:hover,.nc-drop.over{border-color:#f97316;background:var(--orange-soft)}
.nc-drop .vi{width:26px;height:26px;color:#f97316}.nc-drop b{font-size:14px}.nc-drop span{font-size:12px;color:var(--mute)}
.nc-drop input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.nc-droplist{font-size:12.5px;color:var(--ink2);font-weight:650;word-break:break-all}
.nc-stepper{display:flex;align-items:stretch;gap:0}
.nc-stepper button{width:38px;border:1px solid var(--line);background:var(--bg);color:var(--ink);font-size:17px;font-weight:800}
.nc-stepper button:first-child{border-radius:10px 0 0 10px}.nc-stepper button:last-child{border-radius:0 10px 10px 0}
.nc-stepper input{flex:1;min-width:0;text-align:center;border-radius:0!important;border-left:0;border-right:0}
.nc-stfilters{display:flex;gap:6px;margin-top:14px;flex-wrap:wrap}
.nc-stfilters button{border:1px solid var(--line);background:var(--bg);color:var(--mute);padding:7px 13px;border-radius:999px;font:inherit;font-size:12.5px;font-weight:750}
.nc-stfilters button.on{background:#18181b;color:#fff;border-color:#18181b}
[data-theme=dark] .nc-stfilters button.on{background:#f97316;border-color:#f97316}
.nc-stsum{margin-top:10px;font-size:12.5px;color:var(--mute);font-weight:650}
.nc-danger{border-color:#fecaca;background:#fff7f7}[data-theme=dark] .nc-danger{background:#2a1515;border-color:#5b2626}
/* rules 3x2 compact */
.rules-wrap{max-width:none}
.rgrid{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.rl{padding:14px 15px}.rl p{margin:8px 0 0;font-size:12.5px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rl .seg{margin-top:10px}
.grid{grid-template-columns:repeat(3,minmax(0,1fr))}
.pc{padding:13px}.pc .ic{width:38px;height:38px;border-radius:10px;font-size:19px}
.pc h3{margin:8px 0 1px;font-size:15px}.pc .sub{font-size:12px}.pc .pl{margin:10px 0 5px}
.pc select{padding:8px 10px}.pc hr{margin:10px 0}.pc .mini{padding:7px 10px;margin-top:8px}
.pc .dup{margin-top:8px}.pc .dup label{font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pc .pill{margin-top:10px;padding:6px 10px}
/* cyber */
.cy-hero{padding:15px 19px;border-radius:14px;margin-bottom:13px;background:linear-gradient(120deg,#9a3412,#f97316 55%,#fb923c)}
.cy-hero h2{font-size:22px;margin:0 0 3px}.cy-hero p{font-size:13px}
.cy-hero-sub{font-size:11px;font-weight:800;letter-spacing:.06em;text-transform:uppercase;background:rgba(255,255,255,.22);padding:3px 9px;border-radius:999px;vertical-align:3px;margin-left:6px}
.cy-hero-badge{font-size:21px;padding:9px 14px;border-radius:12px}
.cy-grid{grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:13px}
.cy-tile{border-radius:13px;border:1px solid var(--line);padding:16px;align-items:flex-start}
.cy-tile b{font-size:15px;line-height:1.3}
.cy-cat.on{background:#f97316;border-color:#f97316;color:#fff}
#cyWork{border-radius:14px}
.cy-files{border:1.8px dashed #cbd5e1;border-radius:13px;background:var(--bg)}
.cy-files:hover{border-color:#f97316}
/* activity drawer */
.logdrawer{flex:none;background:#18181b;color:#e4e4e7;border-top:1px solid #27272a}
.ld-head{display:flex;align-items:center;gap:14px;padding:7px 22px;flex-wrap:wrap}
.ld-toggle{display:flex;align-items:center;gap:9px;background:none;border:0;color:#fafafa;font:inherit;font-size:13px;font-weight:800;padding:5px 0}
.ld-toggle .vi{width:17px;height:17px;color:#fb923c}
.ld-count{font-size:11px;color:#a1a1aa;font-weight:700}
.ld-chev{font-size:11.5px;color:#fb923c;font-weight:800;margin-left:4px}
.ld-filters{display:flex;gap:6px;margin-left:auto;flex-wrap:wrap}
.ld-filters button{border:1px solid #3f3f46;background:#27272a;color:#d4d4d8;padding:5px 12px;border-radius:999px;font:inherit;font-size:11.5px;font-weight:700}
.ld-filters button.on{background:#f97316;border-color:#f97316;color:#fff}
.ld-body{padding:0 22px 12px}
#log{height:170px;background:#101012;border:1px solid #27272a;border-radius:11px;padding:12px 14px;font-family:Consolas,"Cascadia Mono",monospace;font-size:12px;line-height:1.65;color:#d4d4d8;white-space:pre-wrap;overflow:auto}
footer{padding:8px 22px;font-size:11.5px;background:var(--card)}
/* unified settings modal */
.setmodal{width:min(680px,100%);max-height:88vh;overflow:auto;border-radius:16px}
.set-tabs{display:flex;gap:6px;background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:4px;width:fit-content;margin:14px 0 16px}
.set-tabs button{border:0;background:none;padding:8px 18px;border-radius:999px;font:inherit;font-size:13px;font-weight:750;color:var(--mute)}
.set-tabs button.on{background:#f97316;color:#fff}
.set-note{font-size:12.5px;color:var(--mute);margin:6px 0 10px;line-height:1.5}
.toolrow{border-radius:11px}
@media(max-width:1250px){.tb-pill.printer{display:none}.nc-hero{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:1080px){.tb-search{display:none}.nc-daily{grid-template-columns:1fr}.rgrid,.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-height:780px){.side{padding-top:11px}.brand{padding-bottom:9px;margin-bottom:7px}.tab{padding-top:8px;padding-bottom:8px}.poster.compact{padding:9px 11px;margin-top:8px}.sidecard{padding:10px}.side .pause{padding:10px;margin-top:8px}.syncnow,.toolsbtn{padding:8px}.ib{height:34px}.sidefoot{display:none}}

/* ===== v2.67 refine: de-duplicate, premium icons, subtabs, log drawer ===== */
.side{width:228px;padding:14px 11px 10px}
.brand h1{font-size:15px;white-space:nowrap}.brand .ver{font-size:10px;padding:1px 5px}.tab{gap:8px;padding:9px 10px;font-size:13.5px}.tab .vi{width:17px;height:17px;stroke-width:1.75}
.navpill{flex-shrink:0;margin-left:auto;min-width:22px;text-align:center;padding:2px 7px;border-radius:999px;background:rgba(249,115,22,.18);color:#fdba74;font-size:11px;font-weight:800}
#chip,.sidefoot{display:none!important}
.poster.compact{padding:9px 11px}.sidecard{padding:10px}
.syncnow{display:flex;align-items:center;gap:7px}.synclast{display:inline}
.topbar{height:52px;min-height:52px;padding:6px 14px}
footer.glass{height:28px;min-height:28px;padding:4px 14px;font-size:11px}
.page{padding:14px}.card{padding:16px 18px}.wa-grid,.rgrid,.grid{gap:14px}
.vi{stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.ch .ci{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,#fff7ed,#ffedd5);color:#c2410c;display:grid;place-items:center;flex:none}
[data-theme=dark] .ch .ci{background:linear-gradient(135deg,#431407,#7c2d12);color:#fdba74}
.cy-strip{font-size:12.5px;color:var(--mute);background:var(--card);border:1px solid #e2e8f0;border-radius:10px;padding:8px 12px;margin-bottom:10px}
[data-theme=dark] .cy-strip{border-color:var(--line)}
.cy-tile{padding:14px;border:1px solid #e2e8f0;border-radius:13px;min-height:104px}
.cy-tile:hover{transform:translateY(-1px);box-shadow:0 8px 20px -12px rgba(0,0,0,.25)}
.cy-tile b{padding-right:28px;font-size:14.5px}
.cy-tile .ci{width:40px;height:40px;border-radius:12px;color:var(--g2,#c2410c);background:color-mix(in srgb,var(--g1,#f97316) 14%,#fff);box-shadow:none}
.cy-tile .ci .vi{width:21px;height:21px}
.cy-fav{top:6px;right:6px;width:24px;height:24px;padding:2px}
.subtabs{display:flex;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px;width:fit-content;max-width:100%;overflow-x:auto;margin:0 0 12px}
.subtabs button{border:0;background:none;padding:7px 15px;border-radius:999px;font:inherit;font-size:12.5px;font-weight:750;color:var(--mute);white-space:nowrap;cursor:pointer}
.subtabs button.on{background:#f97316;color:#fff}
.subpanel.hidden{display:none!important}
.ld-body{height:205px;max-height:220px;overflow:auto}
#log{font-family:ui-monospace,Consolas,monospace;font-size:12px;line-height:1.55;white-space:pre-wrap}
.ld-filters button{white-space:nowrap}
#ldCopy{color:#c2410c;font-weight:800}
.hidden-card{display:none!important}

/* ===== v2.72 dark white-patch fix + Update button readable ===== */
[data-theme=dark]{--orange-soft:#33200F;--orange-d:#FB923C;--faint:#8B8172;--green-soft:#12291A;--amber-soft:#2E230C;--red-soft:#331414;--teal-soft:#0C2A27;color-scheme:dark}
[data-theme=dark] .cy-tile,[data-theme=dark] .cy-strip{border-color:var(--line)}
[data-theme=dark] .cy-tile .ci{background:color-mix(in srgb,var(--g1,#f97316) 22%,#1c1c1f);color:var(--g2,#fdba74)}
[data-theme=dark] #cyStageWrap{background:linear-gradient(145deg,#2a1a0d,#1c1c1f);border-color:#4a2c14}
[data-theme=dark] #cyStageCap{color:#fdba74}
[data-theme=dark] .cy-live{background:var(--card);color:var(--ink)}
[data-theme=dark] .wifi-qrow.complete{background:#12291a;color:#bbf7d0;border-color:#166534}
[data-theme=dark] .nc-drop,[data-theme=dark] .cy-files{border-color:#3f3f46}
[data-theme=dark] ::selection{background:#7c2d12;color:#fff}
.ib{color:#fafafa;background:#27272a;border-color:#3f3f46}
.ib:hover{background:#323238;border-color:#f97316;color:#fff}
#bUpdate{color:#fafafa!important;background:#27272a;font-weight:850}
#bUpdate:hover{color:#fff!important;border-color:#f97316}
#bUpdate .vi{color:#fdba74}



/* ===== v2.82 redesign: flat premium, quiet chrome, one orange accent =====
   Direction: calm, exact, warm counter tool. No gradients, glow, blur or
   emoji icons. 4px spacing, one radius family, visible keyboard focus. */
:root{--r:14px;--focus:#EA580C}
[data-theme=dark]{--focus:#FB923C}
body{background:var(--bg)!important}
.side{background:var(--side)!important;backdrop-filter:none!important}
.sidecard,.poster,.tab.on,.btn.pri,.btn.go,.btn.warn,.sw.on,.kpi i,.cy-hero,.cy-tile .ci,.job:before,.bot-sect h3:before{background-image:none!important}
.tab.on{background:#C2410C!important;box-shadow:none!important}
.btn.pri,.nc-subtabs button.on,.nc-stfilters button.on,.cy-cat.on,.ld-filters button.on,.vw-btn.pri{background:#C2410C!important;box-shadow:none!important;color:#fff!important}
.btn.go{background:var(--green)!important;box-shadow:none!important}
.btn.warn{background:var(--amber)!important;box-shadow:none!important}
.card,.glass,.stat,.statusstrip .b,.flow li,.cmds div,.rl,.pc{background:var(--card)!important;box-shadow:0 1px 2px rgba(0,0,0,.06)!important;border-radius:14px!important}
.cy-hero{background:#C2410C!important;box-shadow:none!important}
.cy-hero:after,.cy-tile:before{display:none!important}
.cy-tile .ci{background:var(--orange-soft)!important;color:var(--orange-d)!important;box-shadow:none!important}
.logo{box-shadow:none!important;border-radius:12px}
.tab{border-radius:10px;padding:11px 12px;min-height:44px}
.btn{border-radius:10px;min-height:40px;padding:10px 16px}
.btn.sm{min-height:36px;border-radius:9px}
.ib,.pause,.syncnow,.toolsbtn{border-radius:10px;min-height:42px}
input[type=text],input[type=password],input[type=time],select,textarea{border-radius:10px}
.navlabel,.kpi small{text-transform:none;letter-spacing:0}
button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,[tabindex]:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.kpi b,.kv b{font-variant-numeric:tabular-nums}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

/* ===== v2.83 icon fix: root cause of the blank slots =====
   v2.82 removed gradient background-images but left white icon colour on
   tiles whose only background was that gradient (KPI tiles, switches,
   accent bars), and stripped emoji from JS label strings leaving empty
   slots (empty queue, sound/theme buttons). Every icon tile now has an
   explicit flat background + a contrasting currentColor in both themes.
   One Lucide-style stroke set: 1.75 stroke, round caps, aria-hidden. */
.vi{stroke-width:1.75}
.kpi i,.nc-kpi i{background:#FFF1E7!important;color:#C2410C!important;box-shadow:none!important}
.kpi.k2 i{background:#E7F6EC!important;color:#15803D!important}
.kpi.k3 i{background:#F1EDE6!important;color:#44403C!important}
.kpi.k4 i{background:#FEF3D9!important;color:#B45309!important}
[data-theme=dark] .kpi i,[data-theme=dark] .nc-kpi i{background:#33200F!important;color:#FDBA74!important}
[data-theme=dark] .kpi.k2 i{background:#12291A!important;color:#4ADE80!important}
[data-theme=dark] .kpi.k3 i{background:#2A2A2E!important;color:#E4E4E7!important}
[data-theme=dark] .kpi.k4 i{background:#2E230C!important;color:#FBBF24!important}
.nc-kpi i{position:absolute;right:14px;top:14px;width:40px;height:40px;border-radius:12px;display:grid;place-items:center;font-style:normal}
.nc-kpi i .vi{width:21px;height:21px}
.nc-kpi small{padding-right:48px}
.nc-kpi:before,.pagehead:before{background:#C2410C!important}
.kpi:before{background:#C2410C!important}
.kpi.k2:before{background:#15803D!important}
.kpi.k3:before{background:#57504A!important}
.kpi.k4:before{background:#B45309!important}
.empty big{background:#C2410C!important;color:#FFFFFF!important;box-shadow:none!important;border-radius:24px}
.ch .ci,.ri,.pc .ic,.nc-ic,.cy-tile .ci,.vw-ico{background:#FFF1E7!important;color:#C2410C!important;box-shadow:none!important}
[data-theme=dark] .ch .ci,[data-theme=dark] .ri,[data-theme=dark] .pc .ic,[data-theme=dark] .nc-ic,[data-theme=dark] .cy-tile .ci,[data-theme=dark] .vw-ico{background:#33200F!important;color:#FDBA74!important}
.nc-card:nth-child(2) .nc-ic{background:#E7F6EC!important;color:#15803D!important}
.nc-card:nth-child(3) .nc-ic{background:#E0F2FE!important;color:#0369A1!important}
[data-theme=dark] .nc-card:nth-child(2) .nc-ic{background:#12291A!important;color:#4ADE80!important}
[data-theme=dark] .nc-card:nth-child(3) .nc-ic{background:#0C2A3A!important;color:#7DD3FC!important}
.sw.on{background:#15803D!important}
.job:before{background:var(--ac,#C2410C)!important}
.bot-sect h3:before{background:#15803D!important}
.fl.on,.seg button.on,.syncbtn,.set-tabs button.on,.subtabs button.on,.nc-subtabs button.on,.ld-filters button.on,.cy-cat.on{background:#C2410C!important;border-color:#C2410C!important;color:#FFFFFF!important;box-shadow:none!important}
[data-theme=dark] .fl.on,[data-theme=dark] .seg button.on{background:#C2410C!important;color:#FFFFFF!important}
.btn.warn{background:#B45309!important;border-color:#B45309!important;color:#FFFFFF!important}
.tb-pill .vi{width:15px;height:15px;color:#C2410C;flex:none}
[data-theme=dark] .tb-pill .vi{color:#FDBA74}
.pause .vi{width:17px;height:17px;flex:none}
.cy-fav{display:grid;place-items:center;color:#A8A29E}
.cy-fav .vi{width:17px;height:17px}
.cy-fav.on{color:#B45309}
.cy-fav.on .vi{fill:#F59E0B}
[data-theme=dark] .cy-fav.on{color:#FBBF24}
.vw-btn .vi{width:17px;height:17px;vertical-align:-3px}
.vw-ico .vi{width:22px;height:22px}
/* brand header: version badge must never clip at the sidebar edge */
.brand{gap:9px;padding:2px 2px 12px}
.brand .logo,.brand .logo svg{width:40px;height:40px}
.brand h1{display:flex;align-items:center;gap:6px;font-size:14.5px;white-space:nowrap}
.brand h1 .ver{flex:none;margin-left:0;padding:1px 6px;font-size:9.5px}
</style></head><body><svg width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false"><defs><symbol id="i-alert" viewBox="0 0 24 24"><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></symbol><symbol id="i-ban" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M5 5l14 14"/></symbol><symbol id="i-bell" viewBox="0 0 24 24"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></symbol><symbol id="i-bellx" viewBox="0 0 24 24"><path d="M8.7 3A6 6 0 0 1 18 8c0 2.7.4 4.7 1 6.2"/><path d="M17 17H3s3-2 3-9c0-.9.2-1.7.5-2.4"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/><path d="M2 2l20 20"/></symbol><symbol id="i-box" viewBox="0 0 24 24"><path d="M21 8 12 3 3 8v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/></symbol><symbol id="i-bulb" viewBox="0 0 24 24"><path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.3h6c0-1 .4-1.8 1-2.3A7 7 0 0 0 12 2z"/></symbol><symbol id="i-call" viewBox="0 0 24 24"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></symbol><symbol id="i-cash" viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 12h.01M18 12h.01"/></symbol><symbol id="i-chart" viewBox="0 0 24 24"><path d="M3 3v18h18"/><path d="M8 17v-5M13 17V8M18 17v-9"/></symbol><symbol id="i-chat" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></symbol><symbol id="i-check" viewBox="0 0 24 24"><path d="M5 12l5 5L20 7"/></symbol><symbol id="i-clip" viewBox="0 0 24 24"><rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/></symbol><symbol id="i-clock" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></symbol><symbol id="i-cloudsun" viewBox="0 0 24 24"><path d="M12 2v2M4.9 4.9l1.4 1.4M2 12h2M19.1 4.9l-1.4 1.4"/><path d="M16 12a4 4 0 0 0-7.5-2"/><path d="M7 20h9a4 4 0 0 0 0-8 5 5 0 0 0-9.5 1.5A3.3 3.3 0 0 0 7 20z"/></symbol><symbol id="i-coin" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 8h8M8 11.5h8M8 8c5.5 0 5.5 3.5 0 3.5L13.5 17"/></symbol><symbol id="i-compass" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="m16 8-2 6-6 2 2-6z"/></symbol><symbol id="i-crown" viewBox="0 0 24 24"><path d="M3 18h18l-1.5-10-4.5 4-3-7-3 7-4.5-4z"/></symbol><symbol id="i-doc" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h8M8 9h2"/></symbol><symbol id="i-dot" viewBox="0 0 24 24"><circle cx="12" cy="12" r="7" fill="currentColor" stroke="none"/></symbol><symbol id="i-dotw" viewBox="0 0 24 24"><circle cx="12" cy="12" r="6.5" fill="#fff" stroke="#94a3b8" stroke-width="2"/></symbol><symbol id="i-down" viewBox="0 0 24 24"><path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 21h16"/></symbol><symbol id="i-eraser" viewBox="0 0 24 24"><path d="m7 21-4.3-4.3a1 1 0 0 1 0-1.4l9.6-9.6a1 1 0 0 1 1.4 0l5.6 5.6a1 1 0 0 1 0 1.4L11 21z"/><path d="M22 21H7M5 11l9 9"/></symbol><symbol id="i-eye" viewBox="0 0 24 24"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></symbol><symbol id="i-file" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></symbol><symbol id="i-folder" viewBox="0 0 24 24"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1H3z"/><path d="M3 10h19l-2 9H5z"/></symbol><symbol id="i-gear" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></symbol><symbol id="i-gift" viewBox="0 0 24 24"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13M5 12v9h14v-9"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5C10 3 12 8 12 8s2-5 4.5-5a2.5 2.5 0 0 1 0 5"/></symbol><symbol id="i-globe" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20z"/></symbol><symbol id="i-hourglass" viewBox="0 0 24 24"><path d="M6 2h12M6 22h12"/><path d="M7 2v4.5a5 5 0 0 0 1.5 3.5L12 12l-3.5 2A5 5 0 0 0 7 17.5V22M17 2v4.5a5 5 0 0 1-1.5 3.5L12 12l3.5 2a5 5 0 0 1 1.5 3.5V22"/></symbol><symbol id="i-image" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/></symbol><symbol id="i-kbd" viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/></symbol><symbol id="i-key" viewBox="0 0 24 24"><circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M16 7l3 3M14 9l2 2"/></symbol><symbol id="i-link" viewBox="0 0 24 24"><path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/></symbol><symbol id="i-lock" viewBox="0 0 24 24"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></symbol><symbol id="i-logout" viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5M21 12H9"/></symbol><symbol id="i-mail" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m2 7 10 6 10-6"/></symbol><symbol id="i-monitor" viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/></symbol><symbol id="i-moon" viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></symbol><symbol id="i-okc" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="m8 12 3 3 5-6"/></symbol><symbol id="i-palette" viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3a2 2 0 0 1 2-2H18a4 4 0 0 0 4-4c0-5-4.5-9-10-9z"/><circle cx="7.5" cy="11" r="1"/><circle cx="12" cy="7" r="1"/><circle cx="16.5" cy="11" r="1"/></symbol><symbol id="i-pause" viewBox="0 0 24 24"><rect x="6" y="4" width="4" height="16" rx="1" fill="currentColor"/><rect x="14" y="4" width="4" height="16" rx="1" fill="currentColor"/></symbol><symbol id="i-pen" viewBox="0 0 24 24"><path d="M17 3l4 4L8 20l-5 1 1-5z"/><path d="M14 6l4 4"/></symbol><symbol id="i-phone" viewBox="0 0 24 24"><rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/></symbol><symbol id="i-play" viewBox="0 0 24 24"><path d="M7 4v16l13-8z" fill="currentColor"/></symbol><symbol id="i-power" viewBox="0 0 24 24"><path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/></symbol><symbol id="i-printer" viewBox="0 0 24 24"><path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></symbol><symbol id="i-radio" viewBox="0 0 24 24"><path d="M4.9 19.1a10 10 0 0 1 0-14.2M7.8 16.2a6 6 0 0 1 0-8.4M16.2 7.8a6 6 0 0 1 0 8.4M19.1 4.9a10 10 0 0 1 0 14.2"/><circle cx="12" cy="12" r="2"/></symbol><symbol id="i-receipt" viewBox="0 0 24 24"><path d="M4 2v20l3-2 2 2 3-2 3 2 2-2 3 2V2l-3 2-2-2-3 2-3-2-2 2z"/><path d="M8 8h8M8 12h8M8 16h5"/></symbol><symbol id="i-refresh" viewBox="0 0 24 24"><path d="M21 12a9 9 0 0 1-15.5 6.2L3 16"/><path d="M3 21v-5h5"/><path d="M3 12A9 9 0 0 1 18.5 5.8L21 8"/><path d="M21 3v5h-5"/></symbol><symbol id="i-save" viewBox="0 0 24 24"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/></symbol><symbol id="i-send" viewBox="0 0 24 24"><path d="M22 2 11 13"/><path d="M22 2l-7 20-4-9-9-4z"/></symbol><symbol id="i-smile" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2M9 9h.01M15 9h.01"/></symbol><symbol id="i-spark" viewBox="0 0 24 24"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 3v4M17 5h4M5 17v4M3 19h4"/></symbol><symbol id="i-stop" viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2" fill="currentColor"/></symbol><symbol id="i-store" viewBox="0 0 24 24"><path d="M3 9l2-5h14l2 5"/><path d="M3 9a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0"/><path d="M5 12v9h14v-9"/><path d="M10 21v-5h4v5"/></symbol><symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></symbol><symbol id="i-trash" viewBox="0 0 24 24"><path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v6M14 11v6"/></symbol><symbol id="i-unlock" viewBox="0 0 24 24"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.5-2"/></symbol><symbol id="i-wrench" viewBox="0 0 24 24"><path d="M14.7 6.3a4.5 4.5 0 0 0-6 6L3 18l3 3 5.7-5.7a4.5 4.5 0 0 0 6-6L14 13l-3-3z"/></symbol><symbol id="i-x" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></symbol><symbol id="i-xc" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M9 9l6 6M15 9l-6 6"/></symbol><symbol id="i-zap" viewBox="0 0 24 24"><path d="M13 2 3 14h9l-1 8 10-12h-9z" fill="currentColor"/></symbol><symbol id="i-wifi" viewBox="0 0 24 24"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><path d="M12 20h.01"/></symbol><symbol id="i-scan" viewBox="0 0 24 24"><path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M3 12h18"/></symbol><symbol id="i-card" viewBox="0 0 24 24"><rect x="2.5" y="5" width="19" height="14" rx="2.5"/><circle cx="8" cy="11" r="2.2"/><path d="M5.5 17c.6-1.6 1.5-2.4 2.5-2.4s1.9.8 2.5 2.4M14.5 9.5h4M14.5 13h4"/></symbol><symbol id="i-crop" viewBox="0 0 24 24"><path d="M6 2v14a2 2 0 0 0 2 2h14M2 6h14a2 2 0 0 1 2 2v14"/></symbol><symbol id="i-merge" viewBox="0 0 24 24"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M6 8.5v7M18 4v4a4 4 0 0 1-4 4H8.5M18 20v-4a4 4 0 0 0-4-4"/></symbol><symbol id="i-qr" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM21 14v.01M14 21v.01M18 18h3v3h-3z"/></symbol><symbol id="i-video" viewBox="0 0 24 24"><rect x="2.5" y="6" width="13" height="12" rx="2.5"/><path d="M15.5 10.5 21.5 7v10l-6-3.5"/></symbol><symbol id="i-up" viewBox="0 0 24 24"><path d="M12 21V9M7 14l5-5 5 5"/><path d="M4 3h16"/></symbol><symbol id="i-rotate" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.6-6.3"/><path d="M21 3v6h-6"/></symbol><symbol id="i-star" viewBox="0 0 24 24"><path d="m12 3 2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.9l-5.4 2.8 1.1-6.1L3.2 9.4l6.1-.8z"/></symbol><symbol id="i-chevl" viewBox="0 0 24 24"><path d="m14.5 5.5-6.5 6.5 6.5 6.5"/></symbol><symbol id="i-chevr" viewBox="0 0 24 24"><path d="m9.5 5.5 6.5 6.5-6.5 6.5"/></symbol><symbol id="i-plus" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol><symbol id="i-minus" viewBox="0 0 24 24"><path d="M5 12h14"/></symbol><symbol id="i-inbox" viewBox="0 0 24 24"><path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/></symbol><symbol id="i-wallet" viewBox="0 0 24 24"><path d="M20 7H5a2 2 0 0 1 0-4h13v4"/><path d="M3 5v13a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1V8a1 1 0 0 0-1-1"/><path d="M16.5 14h.01"/></symbol></defs></svg>
<div class="shell">
<aside class="side">
  <div class="brand"><div class="logo">%%LOGO_SVG%%</div><div><h1>Windows Agent<span class="ver">v%%APP_VERSION%%</span></h1><small><b>rajeshshop.in</b><span class="brandlive"><i></i>Connected &amp; Ready</span></small></div></div>
  <div class="navlabel">Menu</div>
  <nav class="tabs">
    <button class="tab on" data-t="queue"><svg class="vi"><use href="#i-clip"/></svg> Live Queue <span class="bd hidden" id="bdCash">0</span></button>
    <button class="tab" data-t="counter"><svg class="vi"><use href="#i-monitor"/></svg> Counter &amp; Dashboard</button>
    <button class="tab" data-t="wa" title="WhatsApp and Telegram in one place"><svg class="vi"><use href="#i-chat"/></svg> WhatsApp &amp; Telegram <span class="dot" id="waDot" title="WhatsApp"></span><span class="dot hidden" id="tgDot" title="Telegram"></span></button>
    <button class="tab" data-t="rules"><svg class="vi"><use href="#i-printer"/></svg> Printers &amp; Rules <span class="navpill" id="navPrinters">—</span></button>
    <button class="tab" data-t="cyber"><svg class="vi"><use href="#i-wrench"/></svg> Cyber Tools <small>27 Tools</small><span class="bd hidden" id="bdWifi">!</span></button>
  </nav>
  <button class="poster compact" id="sidePoster" title="Open the customer QR poster"><svg class="vi"><use href="#i-qr"/></svg><span><b>Scan to Print</b><small>Customer QR Poster</small></span><img class="poster-qr-src" aria-hidden="true" alt="QR code for rajeshshop.in" src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAASIAAAEiAQMAAABncE31AAAABlBMVEURERD///9gyqdOAAABWklEQVR42u2aQRLDIAhFmeYAHilXz5E8gDMWAVF37QIW7XfhNA6rH3x8SKl/sB5CFKJ+LaqSrbs33ss45m2eXvz4ok8Wor6LGtpf+h7o5l+sfSN+JfzrltMK7WO1l/SWvLeUL/Iqxl2A9mnaK2TsGkD7PO3reJzQh/apvO9eZksH71O0d59Tr75t8Dnx2h9Lz0by704UegXyXrNday2pxzTcFGgfmfdSXJvSx1Jeyix4n8J7p/yqurqB9/G8r+42+QYsxwPmhOc9S2xtlTa3i0MP8j4472c3207eNwLv43urx2cKm+IFvE/wOcZ7uQFCGoE+PGbOTEGa29J8vHNUYmgf39cqfVZvRai1afMc/ZJ1jDWhfTxztJkSyu8cAnPi5zme6Nvofk12oH289pu/N/Ibh6BXRt5PyznnmOitsnhvn6w23sPfJ/mclehk5Afvs/w9/kuGqD+JegN3YcvQkqG+KwAAAABJRU5ErkJggg=="></button>
  <div class="sp"></div>
  <div class="sidecard">
    <div class="chip" id="chip"><b id="chipT">● Starting…</b><span id="chipS">Please wait</span></div>
    <button class="syncnow" id="bSyncSide" title="Check for new orders and refresh status now"><svg class="vi"><use href="#i-refresh"/></svg> Sync Now</button>
    <button class="pause" id="bPause" title="Pause or resume all printing"><svg class="vi"><use href="#i-pause"/></svg>Pause Printing</button>
    <div class="synclast">Last sync: <b id="sync">—</b></div>
    <button class="toolsbtn" id="bSettings" title="Connection settings and dependencies"><svg class="vi"><use href="#i-gear"/></svg> Settings &amp; Dependencies</button>
    <div class="siderow">
      <button class="ib" id="bSound" aria-label="Sound alerts" title="Sound alerts"><svg class="vi"><use href="#i-bell"/></svg></button>
      <button class="ib" id="bTheme" aria-label="Dark or light theme" title="Dark / light"><svg class="vi"><use href="#i-moon"/></svg></button>
      <button class="ib" id="bUpdate" title="Download the latest Windows Agent EXE"><svg class="vi"><use href="#i-up"/></svg> Update</button>
    </div>
    <div class="sidefoot">Agent Live · 100% Offline Tools Available</div>
  </div>
</aside>
<div class="content">
 <header class="topbar">
  <div class="tb-title"><h2 id="tbTitle">Live Queue</h2><p>rajeshshop.in / Digital Seva Kendra</p></div>
  <div class="tb-search"><svg class="vi"><use href="#i-compass"/></svg><input id="hdrSearch" type="search" placeholder="Search tools, orders, or commands (Ctrl + F)" autocomplete="off"><div class="tb-results hidden" id="hdrResults"></div></div>
  <div class="tb-pills">
    <button class="tb-pill" id="hdrAuto" title="Auto-print paid orders — same rule as Printers &amp; Rules"><svg class="vi"><use href="#i-zap"/></svg>Auto-Print <b id="hdrAutoV">ON</b></button>
    <button class="tb-pill shop" id="hdrShop" title="Shop open / closed — same switch as WhatsApp tab"><svg class="vi"><use href="#i-store"/></svg>Shop <b id="hdrShopV">OPEN</b></button>
    <button class="tb-pill" id="hdrSound" title="Sound alerts on / off"><svg class="vi"><use href="#i-bell"/></svg>Sound <b id="hdrSoundV">ON</b></button>
    <span class="tb-pill printer" id="hdrPrinter" title="Default document printer"><svg class="vi"><use href="#i-printer"/></svg><b id="hdrPrinterV">—</b></span>
  </div>
 </header>
<main>
 <!-- ============ TAB 1: LIVE QUEUE ============ -->
 <div class="page" id="pQueue">
  <div class="pagehead"><h2>Live Queue</h2><p>Today's orders and collections — cash orders first; press <b>Cash Received</b> to start printing.</p></div>
  <div class="statusstrip" id="statusStrip"></div>
  <div class="kpis">
    <div class="kpi glass k1"><i><svg class="vi"><use href="#i-coin"/></svg></i><small>Today's UPI collection</small><b id="kUpi">₹0</b><em>Collected by UPI today</em></div>
    <div class="kpi glass k2"><i><svg class="vi"><use href="#i-cash"/></svg></i><small>Today's cash collection</small><b id="kCash">₹0</b><em>Cash collected today</em></div>
    <div class="kpi glass k3"><i><svg class="vi"><use href="#i-doc"/></svg></i><small>Pages printed today</small><b id="kPages">0</b><em>Pages printed today</em></div>
    <div class="kpi glass amber k4" id="kPendBox"><i><svg class="vi"><use href="#i-hourglass"/></svg></i><small>Cash waiting approval</small><b id="kPend">0</b><em>Waiting for your approval</em></div>
  </div>
  <div class="p2pbar" id="p2pBar"></div>
  <div class="filters" id="filters"></div>
  <div id="jobs"></div>
 </div>
 <!-- ============ TAB 2: WHATSAPP + TELEGRAM (v2.63 one place) ============ -->
 <div class="page hidden" id="pWa">
 <div class="pagehead"><h2>WhatsApp &amp; Telegram</h2><p>WhatsApp shop phone, Telegram bot, messages, alerts and the daily report — all in one place.</p></div>
 <div class="bot-sect"><h3>WhatsApp</h3></div>
 <div class="wa-grid">

  <div class="card glass fade s7">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-chat"/></svg></span><div><h2>WhatsApp Bot &amp; Connection</h2><p>Link the shop phone and control the bot</p></div></div>
   <div class="stat"><div class="led" id="waLed"></div><div><b id="waT">—</b><div id="waS" style="color:var(--mute);font-size:12px"></div></div></div>
     <div id="waQrWrap" class="hidden"><div class="qrbox"><div id="qrDraw"></div><b style="font-size:13px">Scan with the shop phone</b></div>
       <ol class="steps"><li>Open <b>WhatsApp</b> on the shop phone</li><li><b>Settings → Linked devices → Link a device</b></li><li>Point the camera at this QR code</li></ol></div>
     <div id="waProb" class="hidden"></div>
     <div class="row" style="margin-top:12px" id="waBtns"></div>
  </div>

  <div class="card glass fade s5">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-eye"/></svg></span><div><h2>Photo Preview to Customer</h2><p>Passport sheet preview on WhatsApp before payment</p></div></div>
   <div class="stat" style="flex:1"><div style="min-width:0"><b id="prevT" style="font-size:16px">Preview is OFF</b><div id="prevS" style="color:var(--mute);font-size:12.5px;margin-top:4px;line-height:1.5">OFF = customer selects size, then pays straight away. ON = final sheet preview goes to the customer first; reply 1 = confirm, 2 = change size.</div></div><div style="flex:1"></div><div class="sw" id="swPreview" title="Send photo preview to customer before payment (default OFF)"></div></div>
  </div>

  <div class="card glass fade s5">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-store"/></svg></span><div><h2>Shop Open / Closed</h2><p>Closed = customers get the automatic reply</p></div></div>
   <div class="stat" style="flex:1"><div style="min-width:0"><b id="shopT" style="font-size:16px">Shop is open</b><div id="shopS" style="color:var(--mute);font-size:12.5px;margin-top:4px;line-height:1.5"></div></div><div style="flex:1"></div><div class="sw" id="swShop" title="Shop open / closed"></div></div>
  </div>

  <div class="card glass fade s12">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-chart"/></svg></span><div><h2>Today's WhatsApp Orders</h2><p>Live numbers from the shop queue</p></div></div>
   <div class="wkpis">
    <div class="kpi glass k1"><i><svg class="vi"><use href="#i-chat"/></svg></i><small>Total orders</small><b id="wkAll">0</b><em id="wkAllS"></em></div>
    <div class="kpi glass k2"><i><svg class="vi"><use href="#i-okc"/></svg></i><small>Paid</small><b id="wkPaid">0</b><em id="wkPaidS"></em></div>
    <div class="kpi glass amber k3" id="wkCashBox"><i><svg class="vi"><use href="#i-cash"/></svg></i><small>Cash pending</small><b id="wkCash">0</b><em id="wkCashS"></em></div>
    <div class="kpi glass k4"><i><svg class="vi"><use href="#i-printer"/></svg></i><small>Printed</small><b id="wkDone">0</b><em id="wkDoneS"></em></div>
   </div>
  </div>

  <div class="card glass fade s8">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-mail"/></svg></span><div><h2>Messages Sent to Customers</h2><p>WhatsApp &amp; Telegram customers receive these in Bengali · placeholders: <code>{shop}</code> <code>{bw}</code> <code>{color}</code> <code>{passport}</code></p></div></div>
   <div class="mgrid">
    <div class="f"><label class="ml">When the shop is closed<small>Sent once per hour to each customer</small></label><textarea id="mClosed" rows="4"></textarea></div>
    <div class="f"><label class="ml">When a customer asks the price<small>"price / rate" — Bengali price words also work</small></label><textarea id="mPrice" rows="4"></textarea></div>
    <div class="f"><label class="ml">Welcome message<small>Empty = the website's own message</small></label><textarea id="mWelcome" rows="4"></textarea></div>
    <div class="f"><label class="ml">When printing is done<small>Use <code>{token}</code> <code>{amount}</code> · empty = website message</small></label><textarea id="mReady" rows="4"></textarea></div>
   </div>
   <div class="btnrow"><button class="btn pri" id="mSave">Save messages</button><button class="btn" id="mReset">Reset to default</button></div>
  </div>

  <div class="card glass fade s4">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-moon"/></svg></span><div><h2>End-of-Day Report</h2><p>Daily totals sent to your WhatsApp · and Telegram when you are linked</p></div></div>
   <div class="stat" style="margin-bottom:14px"><div><b>Send daily report</b></div><div style="flex:1"></div><div class="sw" id="swRep"></div></div>
   <div class="fld"><label class="ml">⏰ Send at</label><input type="time" id="rTime" value="21:30"></div>
   <div class="fld"><label class="ml">Send to<small>Country code first, e.g. 919876543210 · empty = shop's own number</small></label><input type="text" id="rTo" placeholder="919876543210" maxlength="15"></div>
   <div class="hint" id="rLast"></div>
   <div class="btnrow"><button class="btn pri" id="rSave">Save</button><button class="btn" id="rNow">Send now</button></div>
  </div>

  <div class="card glass fade s12">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-refresh"/></svg></span><div><h2>How a customer order flows</h2><p>What happens after a customer sends a file</p></div></div>
   <ol class="flow">
    <li>Customer sends a <b>PDF / photo</b> on WhatsApp</li>
    <li>Bot asks <b>1 B&amp;W</b> or <b>2 Color</b> (<b>1x3</b> = 3 copies)</li>
    <li>Bot asks <b>1 UPI QR</b> or <b>2 Cash</b></li>
    <li>UPI paid → <b>prints automatically</b> (if the rule is ON)</li>
    <li>Cash → waits for <b>Cash Received — Print Now</b></li>
   </ol>
  </div>

  <div class="card glass fade s12">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-receipt"/></svg></span><div><h2>Bot log</h2><p>Everything the bot did, newest at the bottom</p></div></div>
   <div class="lbar"><span class="seg" id="segLog"><button data-lf="all" class="on">All</button><button data-lf="bad">Problems only</button><button data-lf="msg">Messages</button></span><span class="row"><button class="btn sm" id="lgCopy">Copy</button><button class="btn sm red" id="lgClear">Clear</button></span></div>
   <div id="waLog"></div>
  </div>

 </div>
 <div class="bot-sect"><h3>Telegram</h3><p>Customers can order on Telegram too; you get alerts and commands.</p></div>
 <div class="wa-grid">

  <div class="card glass fade s7">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-send"/></svg></span><div><h2>Telegram Bot &amp; Connection</h2><p>Customers order on Telegram like on WhatsApp · you get alerts and commands</p></div></div>
   <div class="stat"><div class="led" id="tgLed"></div><div style="min-width:0"><b id="tgT">Telegram is off</b><div id="tgS" style="color:var(--mute);font-size:12px"></div></div><div style="flex:1"></div><div class="sw" id="swTg" title="Telegram bot on / off"></div></div>
   <div class="fld" style="margin-top:14px"><label class="ml">Bot token<small>From <b>@BotFather</b> · <span id="tgTokS"></span></small></label><input type="password" id="tgTok" placeholder="123456789:AAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" autocomplete="off"></div>
   <div class="hint" id="tgLink"></div>
   <div class="btnrow"><button class="btn pri" id="tgSave">Save &amp; connect</button><button class="btn hidden" id="tgCopy">Copy customer link</button></div>
  </div>

  <div class="card glass fade s5">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-key"/></svg></span><div><h2>Owner (You)</h2><p>Link your own Telegram for alerts and commands</p></div></div>
   <div class="stat"><div class="led" id="ownLed"></div><div style="min-width:0"><b id="ownT">Not linked yet</b><div id="ownS" style="color:var(--mute);font-size:12px;line-height:1.5"></div></div></div>
   <div class="fld" style="margin-top:14px"><label class="ml">Send this to your bot<small>Works once · a new PIN appears after linking</small></label><div class="pinbox" id="tgPin">—</div></div>
   <div class="stat" style="margin-bottom:6px"><div><b>Order alerts</b><div style="color:var(--mute);font-size:12px">Cash pending · UPI paid · print problems</div></div><div style="flex:1"></div><div class="sw" id="swTgAl"></div></div>
   <div class="btnrow"><button class="btn" id="tgTest">Send test</button><button class="btn" id="tgPinNew">New PIN</button><button class="btn red hidden" id="tgUnlink">Unlink</button></div>
  </div>

  <div class="card glass fade s12">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-clock"/></svg></span><div><h2>Set up in 2 minutes</h2><p>One-time steps</p></div></div>
   <ol class="flow">
    <li>In Telegram open <b>@BotFather</b> and send <b>/newbot</b></li>
    <li>Choose a name and a username that ends with <b>bot</b></li>
    <li>Copy the <b>token</b> it gives you, paste it above, press <b>Save &amp; connect</b></li>
    <li>Open <b>your new bot</b>, send the <b>/owner PIN</b> line shown above</li>
    <li>Share the <b>customer link</b> — customers send files exactly like on WhatsApp</li>
   </ol>
  </div>

  <div class="card glass fade s12">
   <div class="ch"><span class="ci"><svg class="vi"><use href="#i-kbd"/></svg></span><div><h2>Owner commands</h2><p>Type these in your bot (only you can use them)</p></div></div>
   <div class="cmds">
    <div><code>/status</code><br>Shop open/closed, cash pending, today's UPI &amp; cash</div>
    <div><code>/cash</code><br>List of cash-pending orders with tokens</div>
    <div><code>/cashok TOKEN</code><br>Cash received → printing starts</div>
    <div><code>/open</code> · <code>/close</code><br>Open or close the shop (customers get the closed message)</div>
    <div><code>/report</code><br>Today's report right now</div>
    <div><code>/help</code><br>This list</div>
   </div>
   <div class="hint" style="margin-top:12px">Customers should send files as <b>File / Document</b> (not as a compressed photo) for the best print quality. The shop messages, price reply and closed message you set above in WhatsApp work on Telegram too. The bot token is saved only on this PC.</div>
  </div>

 </div>
 </div>
 <!-- ============ TAB 3: PRINTERS & RULES ============ -->
 <div class="page hidden" id="pRules"><div class="pagehead"><h2>Printers &amp; Rules</h2><p>Choose which printer prints what, and what the agent does by itself.</p></div><div class="rules-wrap">
  <div class="card glass fade">
    <div class="ch"><span class="ci"><svg class="vi"><use href="#i-printer"/></svg></span><div><h2>Printer Profiles</h2><p>Set once — every job auto-uses its profile. Colour, photo, passport and ID each have their own setup.</p></div></div>
    <div class="grid" id="grid"></div>
    <div class="btnbar"><button class="btn pri" id="bSave">Save Settings</button><button class="btn" id="bAuto">Auto-detect Printers</button><button class="btn" id="bRef">Refresh Printer List</button></div>
  </div>
  <div class="card glass fade" style="margin-top:14px">
    <div class="ch"><span class="ci"><svg class="vi"><use href="#i-zap"/></svg></span><div><h2>Smart Auto-Print Rules</h2><p>Decide what the agent does by itself and what waits for you</p></div></div>
    <div class="rgrid">
     <div class="rl" style="--rc:#16a34a"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-zap"/></svg></span><div class="rt"><b>Auto-print paid online orders</b><span class="tg" id="stAuto">OFF</span></div><div class="sw" id="swAuto"></div></div>
       <p>UPI / Razorpay paid orders print at once.</p></div>
     <div class="rl lock" style="--rc:#f59e0b"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-lock"/></svg></span><div class="rt"><b>Cash orders never auto-print</b><span class="tg on">ALWAYS ON</span></div><div style="font-size:24px"><svg class="vi"><use href="#i-lock"/></svg></div></div>
       <p>Waits for Cash Received — never auto-prints.</p></div>
     <div class="rl" style="--rc:#EA580C"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-chat"/></svg></span><div class="rt"><b>WhatsApp bot mode</b><span class="tg on" id="stBot">ASK</span></div></div>
       <p>Ask B&amp;W / Color, or instant B&amp;W.</p>
       <div class="seg" id="segBot"><button data-v="ask">Ask B&amp;W / Color</button><button data-v="instant">Instant B&amp;W</button></div></div>

     <div class="rl" style="--rc:#44403C"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-clock"/></svg></span><div class="rt"><b>Keep files 1 hour for reprint</b><span class="tg" id="stKeep">OFF</span></div><div class="sw" id="swKeep"></div></div>
       <p>Reprint window: 60 minutes on this PC.</p></div>
     <div class="rl" style="--rc:#f59e0b"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-bell"/></svg></span><div class="rt"><b>Sound alerts</b><span class="tg" id="stSound">OFF</span></div><div class="sw" id="swSound"></div></div>
       <p>Beep for new files and cash requests.</p></div>
     <div class="rl" style="--rc:#B45309"><div class="rh"><span class="ri"><svg class="vi"><use href="#i-wifi"/></svg></span><div class="rt"><b>Receive P2P files on this PC</b><span class="tg" id="stP2p">OFF</span></div><div class="sw" id="swP2p"></div></div>
       <p>Files come straight to this PC (WebRTC).</p></div>
    </div>
  </div>
 </div></div>
 <!-- ============ COUNTER (native, v2.8) ============ -->
 <div class="page hidden" id="pCounter">
  <div class="nc-hero">
   <div class="nc-kpi"><i><svg class="vi"><use href="#i-coin"/></svg></i><small>Today's UPI collection</small><b id="ncKUpi">₹0</b><em id="ncKUpiS">Collected by UPI today</em></div>
   <div class="nc-kpi"><i><svg class="vi"><use href="#i-cash"/></svg></i><small>Today's cash collection</small><b id="ncKCash">₹0</b><em id="ncKCashS">Cash collected today</em></div>
   <div class="nc-kpi"><i><svg class="vi"><use href="#i-doc"/></svg></i><small>Pages printed today</small><b id="ncKPages">0</b><em id="ncKPagesS">Printed pages today</em></div>
   <div class="nc-kpi clickable" id="ncKPendBox" title="Open Live Queue filtered to cash pending"><i><svg class="vi"><use href="#i-hourglass"/></svg></i><small>Cash pending</small><b id="ncKPend">0</b><em id="ncKPendS">Waiting at the counter</em></div>
   <div class="nc-kpi" id="ncKVisBox"><i><svg class="vi"><use href="#i-eye"/></svg></i><small>Visitor stats</small><b id="ncKVToday">–</b><em id="ncKVSub">Today · 7 days – · Total –</em></div>
   <button class="nc-refresh" id="ncRefresh" aria-label="Refresh counter data" title="Refresh counter data"><svg class="vi"><use href="#i-refresh"/></svg></button>
  </div>
  <span class="nc-msg" id="ncMsg"></span>
  <div class="nc-subtabs" id="ncSubtabs" role="tablist">
   <button data-ncsub="daily" class="on">Daily Work</button><button data-ncsub="prices">Prices &amp; Rates</button><button data-ncsub="website">Website &amp; Announcements</button><button data-ncsub="danger">Danger Zone</button>
  </div>
  <div class="nc-panel" id="ncPanelDaily">
   <div class="nc-daily">
    <div class="nc-col"><div class="nc-card"><h3><span class="nc-ic"><svg class="vi"><use href="#i-printer"/></svg></span>Manual Print &amp; Order Entry</h3><p class="sub">Document / photo from this PC — goes straight to the Live Queue and prints.</p>
    <label>Customer Name</label><input type="text" id="ncName" placeholder="Counter customer">
    <label>Files (PDF / photo, max 20)</label><div class="nc-drop" id="ncDrop" tabindex="0" role="button" aria-label="Choose or drop files"><svg class="vi"><use href="#i-down"/></svg><b>Drag &amp; drop files here</b><span>PDF, Photos, Scans — max 20 · or click to choose</span><div class="nc-droplist" id="ncDropList"></div><input type="file" id="ncFiles" multiple accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx"></div>
    <div class="nc-prices" style="margin-top:6px">
     <label>Print Style<select id="ncColor"><option value="0">Black &amp; White</option><option value="1">Colour</option></select></label>
     <label>Paper Size<select id="ncPaper"><option>A4</option><option>A3</option><option value="4x6">4x6 photo</option></select></label>
     <label>Copies<span class="nc-stepper"><button type="button" id="ncCopMinus" aria-label="One copy less"><svg class="vi"><use href="#i-minus"/></svg></button><input type="number" id="ncCopies" value="1" min="1" max="100"><button type="button" id="ncCopPlus" aria-label="One copy more"><svg class="vi"><use href="#i-plus"/></svg></button></span></label>
     <label>Payment Method<select id="ncPay"><option value="cash">Cash received</option><option value="upi">UPI paid</option><option value="free">Free</option></select></label>
    </div>
    <div class="nc-row"><button class="btn pri" id="ncUpload">Add &amp; Print Order</button></div>
    <p class="sub" style="margin-top:10px">Passport sheets, ID cards and scanner: use the web counter (link below).</p></div></div>
    <div class="nc-col"><div class="nc-card"><h3><span class="nc-ic"><svg class="vi"><use href="#i-receipt"/></svg></span>Today's Statement &amp; Queue</h3><p class="sub">Orders, pages and collection for today (India time).</p>
    <div class="nc-stat"><div><b id="ncStOrders">–</b><span>ORDERS</span></div><div><b id="ncStPages">–</b><span>PAGES</span></div><div><b id="ncStAmt">–</b><span>TOTAL</span></div><div><b id="ncStAvg">–</b><span>PER ORDER</span></div></div>
    <div class="nc-stfilters" id="ncStFilters"><button data-stf="all" class="on">All Orders</button><button data-stf="pending">Pending</button><button data-stf="completed">Completed</button></div><div id="ncStRows" style="margin-top:10px"></div><div class="nc-stsum" id="ncStSum"></div></div><div class="nc-card nc-quickann"><h3><span class="nc-ic"><svg class="vi"><use href="#i-bell"/></svg></span>Announcement &amp; Notice Board</h3><div class="nc-cur" id="ncQuickAnn">Loading…</div><div class="nc-row"><button class="btn" id="ncGoAnn">Edit announcement</button></div></div></div>
   </div>
  </div>
  <div class="nc-panel hidden" id="ncPanelPrices"><div class="nc-single"><div class="nc-card"><h3><span class="nc-ic"><svg class="vi"><use href="#i-coin"/></svg></span>Prices &amp; Rates</h3><p class="sub">Same prices the website charges. Save updates the website at once.</p>
    <div class="nc-prices" id="ncPrices">Loading…</div>
    <div class="nc-row"><button class="btn pri" id="ncSavePrices">Save Prices</button></div></div></div></div>
  <div class="nc-panel hidden" id="ncPanelWebsite"><div class="nc-webgrid"><div class="nc-card"><h3><span class="nc-ic"><svg class="vi"><use href="#i-bell"/></svg></span>Announcement</h3><p class="sub">Shows on the website and pushes to subscribed phones.</p>
    <div class="nc-cur" id="ncCur">Loading…</div>
    <label>Title</label><input type="text" id="ncTitle" maxlength="90" placeholder="e.g. Shop open till 9 PM today">
    <label>Message</label><textarea id="ncBody" rows="2" maxlength="240" placeholder="Write the announcement…"></textarea>
    <div class="nc-row"><button class="btn pri" id="ncSend">Send announcement</button><button class="btn" id="ncClearAnn">Clear current announcement</button></div></div><div class="nc-card"><h3><span class="nc-ic"><svg class="vi"><use href="#i-chart"/></svg></span>Visitors</h3><p class="sub">Website visits (rajeshshop.in).</p>
    <div class="nc-stat"><div><b id="ncVToday">–</b><span>TODAY</span></div><div><b id="ncVWeek">–</b><span>7 DAYS</span></div><div><b id="ncVTotal">–</b><span>TOTAL</span></div><div><b id="ncVOnline">–</b><span>ONLINE</span></div></div>
    <div id="ncVPlaces" style="margin-top:10px"></div>
    <h3 style="margin-top:20px"><span class="nc-ic"><svg class="vi"><use href="#i-chat"/></svg></span>Suggestions <span id="ncSugN"></span></h3><div id="ncSug">Loading…</div></div></div></div>
  <div class="nc-panel hidden" id="ncPanelDanger"><div class="nc-single"><div class="nc-card nc-danger"><h3><span class="nc-ic"><svg class="vi"><use href="#i-alert"/></svg></span>Danger Zone</h3><p class="sub">Remove ALL orders and delete all uploaded files. Orders waiting or printing will be lost.</p>
    <div class="nc-row"><button class="btn red" id="ncClearAll">Remove ALL orders</button></div></div>
  </div></div>
  <div class="nc-foot"><span>Passport / ID / scanner studio lives in the web counter. Order preview opens inside this app (Live Queue).</span><button id="bBrowser">Open web counter</button></div>
 </div>


  <div class="page hidden" id="pCyber">
   <div class="cy-strip">100% Offline &nbsp;•&nbsp; Customer files stay on this PC &nbsp;•&nbsp; Output: <b>Downloads\RajeshCyberTools</b> &nbsp;•&nbsp; Search tools from the top search bar</div>
   <div id="cyHome">
    <div class="hidden"><input id="cySearch" type="search" autocomplete="off"><button class="hidden" id="cySearchClear">Clear</button></div>
    <div class="cy-cats" id="cyCats"></div>
    <div id="cyGrid" class="cy-grid"></div>
    <p class="hint hidden" id="cyNoResult">No tool found. Try “PDF”, “photo”, “card” or “print”.</p>
   </div>
   <div class="card glass fade hidden" id="cyWork" style="margin-top:0">
     <div class="ch"><button class="btn sm" id="cyBack">← All tools</button><span class="ci" id="cyIcon"></span><div><h2 id="cyTitle">Tool</h2><p id="cyDesc"></p></div></div>
     <div id="cyForm"></div>
     <div class="btnbar" id="cyActions"></div>
     <div id="cyProgWrap" class="hidden"><div class="wifi-barwrap"><div class="wifi-bar" id="cyProg"></div></div><button class="btn sm red" id="cyCancelBtn" type="button" style="margin-top:8px">Cancel</button></div>
     <p class="wifi-note" id="cyMsg"></p>
     <div id="cyStageWrap" class="hidden"><p id="cyStageCap">Preview — check it big before printing</p><div id="cyStage"><img id="cyPreview" alt=""><div id="cyOverlay"></div></div><div id="cyNextBar"><button class="btn pri" id="cyNextBtn" type="button">Next → Print</button></div></div>
     <div id="cyOutputs"></div>
     <div id="cyPrintRow" class="hidden">
       <div class="cy-row">
         <label class="cy-f">Printer<select id="cyPrinter"></select></label>
         <label class="cy-f">Colour<select id="cyColour"><option value="1">Colour</option><option value="0">B&amp;W</option></select></label>
         <label class="cy-f">Sides<select id="cyDuplex"><option value="0">One side</option><option value="1">Both sides</option></select></label>
         <label class="cy-f">Copies<input type="number" id="cyCopies" value="1" min="1" max="99"></label>
         <button class="btn pri" id="cyPrintBtn">Print result</button>
         <button class="btn" id="cyOpenBtn">Open folder</button>
       </div>
     </div>
   </div>
  <!-- Wi-Fi Share inside Cyber Tools (v2.63) -->
  <div class="hidden" id="cyWifi">
   <div class="cy-wifi-head"><button class="btn sm" id="cyWifiBack">← All tools</button><div class="pagehead"><h2>Wi-Fi Share</h2><p>Send files between this PC and the phone on the same Wi-Fi — no internet, no cable. Devices appear automatically.</p></div></div>
   <div class="card glass fade">
     <div class="ch"><span class="ci"><svg class="vi"><use href="#i-qr"/></svg></span><div><h2>Customer Wi-Fi Send — QR</h2><p>Customer scans this QR on the shop Wi-Fi and sends files straight to this PC. No internet, no app.</p></div></div>
     <div id="custReqs"></div>
     <div class="cust-wrap">
       <div class="cust-qr" id="custQr"><p class="wifi-note">Starting…</p></div>
       <div class="cust-side">
         <ol class="cust-steps">
           <li>Customer joins the <b>shop Wi-Fi</b> and scans this QR with the phone camera.</li>
           <li>They choose file(s), write their name (optional) and tap <b>Send</b> — an <b>Accept/Reject</b> request appears here. <b>Nothing transfers before you Accept.</b></li>
           <li>After <b>Accept</b>, files arrive here directly — <b>Complete 100%</b> — saved in <b>Downloads\RajeshShare\Customer</b>. <b>Reject</b> = no files, customer sees rejected.</li>
         </ol>
         <div class="cust-url" id="custUrl">Starting the local page…</div>
         <p class="wifi-note" id="custNote">No size limit. The QR/link changes every time the Agent restarts — press <b>New QR</b> to cancel the old one at once.</p>
         <div class="btnbar"><button class="btn pri" id="custOpenFolder">Open customer folder</button><button class="btn" id="custNewQr">New QR</button></div>
       </div>
     </div>
   </div>
   <div class="card glass fade" style="margin-top:14px">
     <div class="ch"><span class="ci"><svg class="vi"><use href="#i-wifi"/></svg></span><div><h2>Devices nearby</h2><p id="wifiMe">This PC is visible automatically while the Agent runs.</p></div></div>
     <div id="wifiDevices"><p class="wifi-note">Searching… open the Android Agent on the phone (same Wi-Fi) and it will appear here by itself.</p></div>
     <div class="btnbar"><button class="btn" id="wifiDiscover">Discover devices</button></div>
   </div>
   <div class="card glass fade" style="margin-top:14px">
     <div class="ch"><span class="ci"><svg class="vi"><use href="#i-send"/></svg></span><div><h2>Send files</h2><p>Pick file(s) — many at once is fine, they queue and send one by one. Choose the device above, then Send. No Accept press on the other side. If Wi-Fi drops, it resumes by itself.</p></div></div>
     <div id="wifiFiles"><p class="wifi-note">No files chosen yet.</p></div>
     <div class="btnbar"><button class="btn" id="wifiPick">Choose file(s)</button><button class="btn pri" id="wifiSend">Send to selected device</button></div>
     <div id="wifiSendBox" class="hidden">
       <div class="wifi-barwrap"><div class="wifi-bar" id="wifiSendBar"></div></div>
       <p class="wifi-status hidden" id="wifiSendStatus"></p>
       <p class="wifi-note" id="wifiSendMsg"></p>
       <div class="wifi-q" id="wifiSendQueue"></div>
     </div>
   </div>
   <div class="card glass fade" style="margin-top:14px">
     <div class="ch"><span class="ci"><svg class="vi"><use href="#i-down"/></svg></span><div><h2>Receiving</h2><p>Files arrive <b>directly (auto-accept)</b> — no Accept/Reject press needed. Saved in <b>Downloads\RajeshShare</b>.</p></div></div>
     <div id="wifiRecvBox" class="hidden">
       <div class="wifi-barwrap"><div class="wifi-bar" id="wifiRecvBar"></div></div>
       <p class="wifi-status hidden" id="wifiRecvStatus"></p>
       <p class="wifi-note" id="wifiRecvMsg"></p>
       <div class="wifi-q" id="wifiRecvQueue"></div>
     </div>
     <div class="btnbar"><button class="btn pri" id="wifiOpenFolder">Open received folder</button></div>
     <p class="wifi-note" id="wifiLast"></p>
     <p class="wifi-note">First time, Windows Firewall may ask (Wi-Fi Share + customer page) — press <b>Allow access</b> and tick <b>Private networks</b>. If no device appears: both devices must be on the same Wi-Fi, and the network should be set to <b>Private</b> (Windows Settings → Network), not Public.</p>
   </div>
  </div>

  </div>

</main>
<section class="logdrawer" id="logDrawer">
 <div class="ld-head">
  <button class="ld-toggle" id="ldToggle" aria-expanded="false"><svg class="vi"><use href="#i-receipt"/></svg> Activity Log <span class="ld-count" id="ldCount"></span><span class="ld-chev" id="ldChev">Expand ^</span></button>
  <div class="ld-filters" id="ldFilters"><button data-logf="all" class="on">All</button><button data-logf="print">Print Jobs</button><button data-logf="bot">Bot Logs</button><button data-logf="msg">Messages</button><button data-logf="error">Errors</button><button id="ldCopy" type="button">Copy Log</button><button id="ldClear" type="button">Clear</button></div>
 </div>
 <div class="ld-body hidden" id="ldBody"><div id="log"></div></div>
</section>
<footer class="glass"><b>Privacy by Design</b><span>Auto-delete after printing</span><span>· Minimizes to System Tray on close</span><span>· Connected to rajeshshop.in</span><span class="r">v%%APP_VERSION%% · rajeshshop.in</span></footer>
</div></div>

<div class="ov hidden" id="ov"><div class="modal setmodal">
  <h3>Settings &amp; Dependencies</h3><p>Connection for rajeshshop.in, and everything this agent needs on this PC.</p>
  <div class="set-tabs" id="setTabs"><button data-settab="conn" class="on">Connection</button><button data-settab="deps">Dependencies</button></div>
  <div id="setPanelConn">
  <label class="l">Website</label><input type="text" id="fSite">
  <label class="l">Agent key</label><input type="password" id="fKey">
  <p class="set-note">The agent key must match AGENT_KEY in Cloudflare.</p>
  <label class="l">Gemini AI key (optional - WhatsApp/Telegram help answers; free from aistudio.google.com/apikey)</label><input type="password" id="fGemini" placeholder="Leave empty to keep AI help off">
  <label class="l">Certificate OCR mode</label><select id="fOcrMode"><option value="auto">Auto - Gemini first, local OCR fallback</option><option value="gemini">Gemini only</option><option value="local">Local only - secure, nothing leaves this PC</option></select>
  <label class="chk"><input type="checkbox" id="fWa"> Start the WhatsApp bot automatically with this app</label>
  <label class="chk"><input type="checkbox" id="fOpen"> Show the Counter tab when the agent starts</label>
  <label class="chk"><input type="checkbox" id="fStart"> Start automatically with Windows (Auto-Startup)</label>
  <div class="row" style="justify-content:space-between;margin-top:16px"><button class="btn red" id="fQuit" title="Stops printing and the WhatsApp bot"><svg class="vi"><use href="#i-power"/></svg> Quit Agent Completely</button><span class="row"><button class="btn" id="fCancel">Cancel</button><button class="btn pri" id="fSaveBtn">Save</button></span></div>
  </div>
  <div id="setPanelDeps" class="hidden">
  <p class="set-note">Checking never interrupts printing, P2P or WhatsApp. Nothing is downloaded or installed without your confirmation.</p>
  <div id="toolsList"></div>
  <div id="toolsConfirm" class="toolconfirm hidden"></div>
  <div id="toolsMsg" class="toolsmsg"></div>
  <div class="row" style="justify-content:space-between;margin-top:18px"><button class="btn" id="toolsRecheck">Recheck</button><button class="btn pri" id="toolsClose">Close</button></div>
  </div>
</div></div>
<iframe id="p2pRx" title="P2P receiver" tabindex="-1" aria-hidden="true"></iframe>
<div class="ov hidden" id="updOv"><div class="modal" style="width:min(460px,100%)">
  <h3 id="updTitle">Update available</h3><p id="updText"></p>
  <div id="updBarWrap" class="hidden" style="height:10px;border-radius:999px;background:var(--line2);overflow:hidden;margin:4px 0 8px"><div id="updBar" style="height:100%;width:0;background:var(--orange);border-radius:999px;transition:width .3s"></div></div>
  <p id="updMsg" style="margin:0 0 6px;font-size:13px;color:var(--mute);font-weight:650"></p>
  <div class="row" style="justify-content:space-between;margin-top:14px"><button class="btn" id="updGithub" style="border:0;background:none;color:var(--orange-d);font-weight:800">Open GitHub</button><span class="row"><button class="btn" id="updLater">Later</button><button class="btn pri" id="updGo">Download &amp; Install</button></span></div>
</div></div>
<div class="ov hidden" id="viewerOv"><div class="viewer">
  <div class="vw-bar"><div class="vw-ico"><svg class="vi"><use href="#i-doc"/></svg></div>
  <div class="vw-title"><b id="vwName">Preview</b><div class="vw-chips" id="vwChips"></div></div>
  <div class="vw-group"><button class="vw-btn" id="vwFilePrev" title="Previous file"><svg class="vi"><use href="#i-chevl"/></svg> File</button><button class="vw-btn" id="vwFileNext" title="Next file">File <svg class="vi"><use href="#i-chevr"/></svg></button></div>
  <div class="vw-group"><button class="vw-btn" id="vwPrev" title="Previous page" aria-label="Previous page"><svg class="vi"><use href="#i-chevl"/></svg></button><span class="vw-page" id="vwPage">–</span><button class="vw-btn" id="vwNext" title="Next page" aria-label="Next page"><svg class="vi"><use href="#i-chevr"/></svg></button></div>
  <div class="vw-group"><button class="vw-btn" id="vwZoomOut" title="Zoom out" aria-label="Zoom out"><svg class="vi"><use href="#i-minus"/></svg></button><button class="vw-btn" id="vwFit" title="Fit">Fit</button><button class="vw-btn" id="vwZoomIn" title="Zoom in" aria-label="Zoom in"><svg class="vi"><use href="#i-plus"/></svg></button><button class="vw-btn" id="vwRotate" title="Rotate" aria-label="Rotate"><svg class="vi"><use href="#i-rotate"/></svg></button></div>
  <button class="vw-btn pri" id="vwPrint"><svg class="vi"><use href="#i-printer"/></svg> Print</button>
  <button class="vw-btn x" id="vwClose" title="Close" aria-label="Close"><svg class="vi"><use href="#i-x"/></svg></button></div>
  <div class="vw-stage" id="vwStage"><div class="vw-msg" id="vwMsg"><div class="vw-spin"></div><span>Loading…</span></div><img id="vwImg" class="hidden" alt=""><div class="vw-hint">← → page &nbsp;·&nbsp; + − zoom &nbsp;·&nbsp; Esc close</div></div>
</div></div>

<div class="toast hidden" id="toast"></div>
<div id="alerts"></div>

<script>
const $=id=>document.getElementById(id);
const A=()=>window.pywebview&&window.pywebview.api;
let S=null,tab="queue",filter="all",namesKey="",counterLoaded="",firstState=true,seen=null,lastHtml={},actx=null;
const esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function toast(m,ok){const t=$("toast");t.textContent=m;t.className="toast"+(ok?" toast-ok":"");clearTimeout(toast.t);toast.t=setTimeout(()=>t.classList.add("hidden"),ok?4500:2600)}
async function call(fn,...a){try{const r=await A()[fn](...a);await refresh();return r}catch(e){toast("Error: "+(e&&e.message||e));return{ok:false,error:String(e&&e.message||e)}}}
function setTxt(el,key,t){if(lastHtml[key]!==t){lastHtml[key]=t;el.textContent=t}}
let seenJobs=new Set();
function setHtml(el,key,html){if(lastHtml[key]!==html){lastHtml[key]=html;el.innerHTML=html}}
function animNum(el,to,fmt){const from=el._v==null?0:el._v;if(from===to){el.textContent=fmt(to);return}el._v=to;const t0=performance.now();
  (function s(t){const k=Math.min(1,(t-t0)/700),e=1-Math.pow(1-k,3);el.textContent=fmt(from+(to-from)*e);if(k<1)requestAnimationFrame(s)})(t0)}
const rs=n=>"₹"+Math.round(n).toLocaleString("en-IN");
function beep(){if(!S||!S.prefs.sound)return;try{actx=actx||new(window.AudioContext||window.webkitAudioContext)();if(actx.state==="suspended")actx.resume();
  [[880,0],[1175,.22],[1480,.44]].forEach(([f,t])=>{const o=actx.createOscillator(),g=actx.createGain();o.connect(g);g.connect(actx.destination);o.frequency.value=f;g.gain.value=.22;o.start(actx.currentTime+t);o.stop(actx.currentTime+t+.17)})}catch(e){}}
document.addEventListener("click",()=>{try{if(actx&&actx.state==="suspended")actx.resume()}catch(e){}},{once:true});
function popAlert(t,s){const d=document.createElement("div");d.className="alert";d.innerHTML=esc(t)+"<small>"+esc(s||"")+"</small>";$("alerts").appendChild(d);setTimeout(()=>d.remove(),6500)}

/* ---------- telegram tab ---------- */
function renderTg(){
  const t=S.tg||{},on=!!t.on,st=t.state;let cls="",T,Sb;
  if(!on){T="Telegram is off";Sb="Paste the bot token, then press Save & connect"}
  else if(!t.run){cls="warn";T="Waiting for the bot process";Sb="Press Reconnect in WhatsApp above - Telegram runs inside the same bot"}
  else if(st==="ready"){cls="ok";T="Online as @"+t.user;Sb="Customers can order · you receive alerts"}
  else if(st==="badtoken"){cls="bad";T="Wrong bot token";Sb="Copy the token again from @BotFather and save"}
  else if(st==="error"){cls="warn";T="Can't reach Telegram";Sb=(t.err||"Check the internet")+" · retrying every 30 s"}
  else{cls="warn";T="Connecting…";Sb="Just a moment"}
  $("swTg").classList.toggle("on",on);$("swTgAl").classList.toggle("on",!!t.alerts);
  $("tgLed").className="led "+cls;setTxt($("tgT"),"tgT",T);setTxt($("tgS"),"tgS",Sb);
  setTxt($("tgTokS"),"tgTokS",t.token_set?"saved · leave empty to keep it":"not saved yet");
  const link=st==="ready"&&t.user?"https://t.me/"+t.user:"";
  setTxt($("tgLink"),"tgLink",link?"Customer link: "+link:"");$("tgCopy").classList.toggle("hidden",!link);$("tgCopy").dataset.link=link;
  const lk=!!t.owner_set;$("ownLed").className="led "+(lk?"ok":"");
  setTxt($("ownT"),"ownT",lk?"Owner linked":"Not linked yet");
  setTxt($("ownS"),"ownS",lk?"Telegram account ending …"+t.owner_tail+" gets the alerts":"Open your bot in Telegram and send the line below");
  setTxt($("tgPin"),"tgPin",on&&t.pin?"/owner "+t.pin:"—");$("tgUnlink").classList.toggle("hidden",!lk)}
$("swTg").onclick=async()=>{const t=S.tg||{};const r=await call("tg_save",{on:!t.on,token:"",alerts:t.alerts});toast(r&&r.msg||"Error")};
$("tgSave").onclick=async()=>{const t=S.tg||{};const r=await call("tg_save",{on:true,token:$("tgTok").value,alerts:t.alerts});if(r&&r.ok)$("tgTok").value="";toast(r&&r.msg||"Error")};
$("swTgAl").onclick=()=>call("tg_set_alerts",!(S.tg&&S.tg.alerts));
$("tgPinNew").onclick=async()=>{await call("tg_new_pin");toast("New PIN ready")};
$("tgUnlink").onclick=async()=>{await call("tg_unlink");toast("Owner unlinked")};
$("tgTest").onclick=async()=>{const r=await call("tg_test");toast(r&&r.msg||"Error")};
$("tgCopy").onclick=()=>{const ta=document.createElement("textarea");ta.value=$("tgCopy").dataset.link||"";ta.style.cssText="position:fixed;left:-9999px";document.body.appendChild(ta);ta.select();
  try{document.execCommand("copy");toast("Link copied")}catch(e){toast("Copy failed")}ta.remove()};

/* ---------- tabs ---------- */
function showTab(t){if(t==="tg")t="wa";tab=t;["queue","wa","rules","counter","cyber"].forEach(k=>{$("p"+{queue:"Queue",wa:"Wa",rules:"Rules",counter:"Counter",cyber:"Cyber"}[k]).classList.toggle("hidden",k!==t)});
  document.querySelectorAll(".tab").forEach(b=>b.classList.toggle("on",b.dataset.t===t));
  if(t==="counter")loadNativeCounter();
  if(t==="cyber"){cyBuild();wifiPoll()}
  if(S)render()}
document.querySelectorAll(".tab").forEach(b=>b.onclick=()=>showTab(b.dataset.t));
/* ---------- native counter (v2.7) ---------- */
let ncBusy=false;
function ncSay(m){$("ncMsg").textContent=m||""}
async function ncCall(fn,...a){try{const r=await A()[fn](...a);ncSay(r&&r.msg||"");if(r&&r.msg)toast(r.msg);return r||{}}catch(e){ncSay("Error: "+(e&&e.message||e));return{ok:false}}}
async function loadNativeCounter(){
  if(ncBusy||!A())return;ncBusy=true;ncSay("Loading…");
  try{
    const d=await A().counter_state();ncSay("");
    const n=d.notify||{},last=n.last;
    $("ncCur").innerHTML=last?("<b>"+esc(last.title)+"</b><br>"+esc(last.body)+"<br><span style='color:var(--mute)'>"+new Date(last.ts).toLocaleString("en-IN")+" · "+(n.subscribers||0)+" phone(s) subscribed</span>")
      :("No announcement on the website now."+"<br><span style='color:var(--mute)'>"+(n.subscribers||0)+" phone(s) subscribed for push</span>");
    const pr=(d.prices&&d.prices.prices)||{},lb=(d.prices&&d.prices.labels)||{};
    $("ncPrices").innerHTML=Object.keys(lb).map(k=>'<label class="'+(k==="a3"?"a3wrap":"")+'">'+esc(lb[k])+(k==="a3"?' — keep 2 for double price':'')+'<input type="number" step="any" min="0" id="ncp_'+k+'" value="'+esc(pr[k]==null?"":pr[k])+'"></label>').join("")||"Could not load prices.";
    const f=d.flags||{};
    document.querySelectorAll("#ncSegAuto button").forEach(b=>b.classList.toggle("on",(b.dataset.v==="1")===(f.autoprint!==false)));
    document.querySelectorAll("#ncSegBot button").forEach(b=>b.classList.toggle("on",b.dataset.v===(f.wabot||"ask")));
    const v=d.visitors||{};
    $("ncVToday").textContent=(v.today&&v.today.v)||0;$("ncVWeek").textContent=(v.week&&v.week.v)||0;
    $("ncVTotal").textContent=(v.total&&v.total.v)||0;$("ncVOnline").textContent=(v.online&&v.online.u)||0;
    const sg=d.suggestions||{},list=(sg.suggestions||[]).slice(0,8);
    $("ncSugN").textContent=sg.unread?("("+sg.unread+" unread)"):"";
    $("ncSug").innerHTML=list.length?list.map(x=>'<div class="nc-sug">'+esc(x.message)+'<div class="who2">'+esc(x.name||"Customer")+(x.phone?" · "+esc(x.phone):"")+" · "+new Date(x.ts).toLocaleString("en-IN")+(x.read?"":" · <b>new</b>")+'</div><div class="nc-sugbtns">'+(x.read?"":'<button data-sug="read" data-id="'+x.id+'">Mark read</button>')+'<button data-sug="delete" data-id="'+x.id+'">Delete</button></div></div>').join(""):"No suggestions yet.";
    const st2=d.stats||{},cp=d.cash_pending||{};
    $("ncKUpi").textContent="₹"+((st2.upi&&st2.upi.amount)||0);$("ncKUpiS").textContent=((st2.upi&&st2.upi.orders)||0)+" UPI order(s) today";
    $("ncKCash").textContent="₹"+((st2.cash&&st2.cash.amount)||0);$("ncKCashS").textContent=((st2.cash&&st2.cash.orders)||0)+" cash order(s) today";
    $("ncKPages").textContent=st2.pages||0;$("ncKPagesS").textContent=(st2.orders||0)+" order(s) today";
    $("ncKPend").textContent=cp.n||0;$("ncKPendS").textContent=cp.n?("₹"+cp.amount+" to collect"):"Nothing waiting";
    $("ncKPendBox").classList.toggle("hot",!!cp.n);
    const stm=d.statement||{},tot=stm.totals||{};
    $("ncStOrders").textContent=tot.orders||0;$("ncStPages").textContent=tot.pages||0;
    $("ncStAmt").textContent="₹"+(tot.amount||0);$("ncStAvg").textContent=tot.orders?("₹"+Math.round(tot.amount/tot.orders)):"–";
    $("ncStRows").innerHTML=(stm.rows||[]).length?stm.rows.map(r=>'<div class="nc-mini"><b>#'+esc(r.order_id||"")+" · "+esc(r.kind||"doc")+" · "+(r.printed_pages||r.pages||0)+' pg</b><span>'+esc(String(r.pay_method||"").toUpperCase())+" · ₹"+(r.amount||0)+"</span></div>").join(""):'<div class="nc-mini"><span>No collection yet today.</span></div>';
    const tg=(d.tg&&d.tg.tg)||d.tg||{};
    if($("ncBotState"))$("ncBotState").innerHTML="<b>WhatsApp:</b> "+esc((S&&S.wa&&S.wa.state)||"—")+" &nbsp;·&nbsp; <b>Telegram:</b> "+esc(tg.state||(tg.configured?"configured":"not set up"))+(tg.username?" @"+esc(tg.username):"");
    $("ncVPlaces").innerHTML=((v.places||[]).slice(0,4).map(p=>'<div class="nc-mini"><b>'+esc([p.city,p.region,p.country].filter(Boolean).join(", ")||"Unknown")+"</b><span>"+(p.v||0)+" visits</span></div>").join(""))+((v.recent||[]).slice(0,3).map(r=>'<div class="nc-mini"><span>'+esc(r.path||"/")+"</span><span>"+new Date(r.ts).toLocaleTimeString("en-IN")+"</span></div>").join(""));
  }catch(e){ncSay("Could not load counter data - check internet / agent key.")}
  ncBusy=false;
}
$("ncRefresh").onclick=loadNativeCounter;
$("ncSug").onclick=async e=>{const b=e.target.closest("[data-sug]");if(!b)return;if(b.dataset.sug==="delete"&&!confirm("Delete this suggestion?"))return;const r=await ncCall("nc_suggestion_action",Number(b.dataset.id),b.dataset.sug);if(r.ok)loadNativeCounter()};
let updLatest="",updDismissed="";
function showUpdate(r){updLatest=r.latest||"";$("updTitle").textContent="Update available — v"+updLatest;
  $("updText").textContent="A new Windows Agent is ready. You have v"+(r.current||"")+". Downloading takes a minute; your settings, WhatsApp login and orders stay untouched.";
  $("updMsg").textContent="";$("updBarWrap").classList.add("hidden");$("updGo").textContent="Download & Install";$("updGo").disabled=false;$("updLater").textContent="Later";
  $("updOv").classList.remove("hidden")}
async function checkUpdate(manual){const r=await call("nc_check_update",!!manual);
  if(r&&r.state==="available"){if(manual||updDismissed!==r.latest)showUpdate(r)}
  else if(manual)toast((r&&r.msg)||"Could not check for updates.")}
$("bUpdate").onclick=async()=>{if(S.update&&S.update.state==="ready"){showUpdate({latest:S.update.latest||"",current:""});$("updTitle").textContent="Update downloaded";$("updText").textContent="Restart the Agent to finish updating. Printing pauses for a few seconds.";$("updGo").textContent="Restart now";return}
  if(S.update&&S.update.state==="downloading"){$("updOv").classList.remove("hidden");return}
  $("bUpdate").textContent="Checking…";await checkUpdate(true);$("bUpdate").innerHTML='<svg class="vi"><use href="#i-up"/></svg> Update'};
$("updLater").onclick=()=>{updDismissed=updLatest;$("updOv").classList.add("hidden")};
$("updGithub").onclick=()=>call("nc_update_agent");
$("updGo").onclick=async()=>{if(S.update&&S.update.state==="ready"){const r=await call("nc_restart_for_update");toast(r&&r.msg||"Restarting…");return}
  $("updGo").disabled=true;$("updGo").textContent="Downloading…";$("updBarWrap").classList.remove("hidden");
  const r=await call("nc_download_update");if(r&&r.ok===false){$("updMsg").textContent=r.msg||"Download failed.";$("updGo").disabled=false;$("updGo").textContent="Try again"}};
setInterval(()=>{const u=S&&S.update;if(!u)return;
  if(u.state==="downloading"){$("updBarWrap").classList.remove("hidden");$("updBar").style.width=(u.progress||0)+"%";$("updMsg").textContent="Downloading update v"+(u.latest||"")+"… "+(u.progress||0)+"%";$("bUpdate").innerHTML='<svg class="vi"><use href="#i-up"/></svg> '+(u.progress||0)+"%"}
  else if(u.state==="ready"){$("bUpdate").innerHTML='<svg class="vi"><use href="#i-up"/></svg> Restart';
    if(!$("updOv").classList.contains("hidden")){$("updBar").style.width="100%";$("updMsg").textContent="Downloaded. Restart to finish.";$("updGo").disabled=false;$("updGo").textContent="Restart now";$("updTitle").textContent="Update downloaded — v"+(u.latest||"")}
    else if(!window.__updToast){window.__updToast=1;toast("Update downloaded - tap Update to restart and apply")}}
  else if(u.state==="error"&&!$("updOv").classList.contains("hidden")){$("updMsg").textContent=u.msg||"Update failed.";$("updGo").disabled=false;$("updGo").textContent="Try again"}},1500);
setTimeout(()=>checkUpdate(false),8000);
$("bBrowser").onclick=()=>call("open_counter_browser");
$("ncSend").onclick=async()=>{const r=await ncCall("nc_send_announce",$("ncTitle").value,$("ncBody").value);if(r.ok){$("ncTitle").value="";$("ncBody").value="";loadNativeCounter()}};
$("ncClearAnn").onclick=async()=>{if(!confirm("Clear the current announcement from the website?"))return;const r=await ncCall("nc_clear_announce");if(r.ok)loadNativeCounter()};
$("ncSavePrices").onclick=async()=>{const p={};["bw","color","a3","photo4x6","passport4x6","passportA4"].forEach(k=>{const e=$("ncp_"+k);p[k]=e?e.value:""});
  if(Number(p.a3)>10&&!confirm("A3 multiplier is "+p.a3+" - that makes A3 "+p.a3+"x the A4 price. Normally it should be 2. Save anyway?"))return;
  const r=await ncCall("nc_save_prices",p);if(r.ok)loadNativeCounter()};
if($("ncSegAuto"))$("ncSegAuto").onclick=async e=>{const b=e.target.closest("[data-v]");if(b){await call("set_flag","autoprint",b.dataset.v==="1");loadNativeCounter()}};
if($("ncSegBot"))$("ncSegBot").onclick=async e=>{const b=e.target.closest("[data-v]");if(b){await call("set_flag","wabot",b.dataset.v);loadNativeCounter()}};
if($("ncWaRestart"))$("ncWaRestart").onclick=()=>ncCall("nc_wa_restart");
$("ncClearAll").onclick=async()=>{if(!confirm("Remove ALL orders and delete all uploaded files?\nOrders waiting or printing right now will be lost."))return;await ncCall("nc_clear_orders")};
$("ncUpload").onclick=async()=>{
  const inp=$("ncFiles"),fs=[...inp.files];
  if(!fs.length){ncSay("Choose at least one file first.");return}
  if(fs.length>20){ncSay("Max 20 files.");return}
  ncSay("Uploading "+fs.length+" file(s)…");
  const files=[];
  for(const f of fs){const buf=await f.arrayBuffer();let bin="";const u=new Uint8Array(buf);
    for(let i=0;i<u.length;i+=32768)bin+=String.fromCharCode.apply(null,u.subarray(i,i+32768));
    files.push({name:f.name,type:f.type,data:btoa(bin)})}
  const r=await ncCall("nc_manual_upload",{name:$("ncName").value,color:$("ncColor").value==="1",paper:$("ncPaper").value,copies:Number($("ncCopies").value)||1,pay:$("ncPay").value},files);
  if(r.ok)inp.value="";
};

/* ---------- native viewer (v2.27): in-app image/PDF preview, no external app ---------- */
let VW=null;
function vwTransform(){const im=$("vwImg");if(!VW)return;im.style.transform=`rotate(${VW.rot}deg) scale(${VW.zoom})`}
const VW_STAT={cash_wait:"Cash pending",pay_wait:"⏳ Waiting UPI",pay_choose:"Choosing payment",wa_wait:"Choosing B&W / Color",pp_preview:"Waiting confirm",pending:"Waiting approval",approved:"Printing…",printing:"Printing…",printed:"Printed",error:"Failed",rejected:"Cancelled"};
function vwShow(r){VW.page=r.page;VW.pages=r.pages;VW.file_idx=r.file_idx;VW.files=r.files;VW.status=r.status;
  $("vwName").textContent=r.name;
  $("vwChips").innerHTML=(r.token?`<span class="vw-chip tok">#${esc(r.token)}</span>`:"")
    +(VW_STAT[r.status]?`<span class="vw-chip st${r.status==="printed"?" ok":""}">${VW_STAT[r.status]}</span>`:"")
    +(r.files.length>1?`<span class="vw-chip">File ${r.file_idx+1} of ${r.files.length}</span>`:"")
    +(r.pages>1?`<span class="vw-chip">${r.pages} pages</span>`:"");
  $("vwPage").textContent=(r.page+1)+" / "+r.pages;
  $("vwPrev").disabled=r.page<=0;$("vwNext").disabled=r.page>=r.pages-1;
  $("vwFilePrev").disabled=r.file_idx<=0;$("vwFileNext").disabled=r.file_idx>=r.files.length-1;
  const act={cash_wait:"cash",pay_wait:"cash",wa_wait:"cash",pay_choose:"cash",pending:"approve",error:"approve",printed:"reprint"}[r.status];
  VW.printAct=act||"";$("vwPrint").disabled=!act;
  $("vwPrint").textContent=r.status==="printed"?"Reprint":r.status==="cash_wait"?"Cash Received — Print":"Print";
  const im=$("vwImg");im.src=r.img;im.classList.remove("hidden");$("vwMsg").classList.add("hidden");vwTransform()}
async function vwLoad(file_idx,page){if(!VW)return;const key=file_idx+":"+page;
  const hit=VW.cache[key];
  if(hit){vwShow(hit);return}                                   // instant back/forward
  if($("vwImg").classList.contains("hidden")){$("vwMsg").innerHTML='<div class="vw-spin"></div><span>Loading…</span>';$("vwMsg").classList.remove("hidden")}
  const r=await A().viewer_open(VW.id,VW.p2p,file_idx,page,false).catch(e=>({ok:false,error:String(e&&e.message||e)}));
  if(!VW)return;
  if(r&&r.ok){VW.cache[key]=r;if(VW.file_idx===file_idx||page===0)vwShow(r);
    /* sharpen in background, swap only if still on this page */
    A().viewer_open(VW.id,VW.p2p,file_idx,r.page,true).then(h=>{if(h&&h.ok){VW.cache[key]=h;
      if(VW&&VW.file_idx===file_idx&&VW.page===r.page)$("vwImg").src=h.img}}).catch(()=>{});
    /* prefetch next page into JS cache */
    if(r.page+1<r.pages&&!VW.cache[file_idx+":"+(r.page+1)])
      A().viewer_open(VW.id,VW.p2p,file_idx,r.page+1,true).then(h=>{if(h&&h.ok&&VW)VW.cache[file_idx+":"+(r.page+1)]=h}).catch(()=>{});
  }else{$("vwImg").classList.add("hidden");$("vwMsg").innerHTML=""+esc((r&&r.error)||"Could not preview this file");$("vwMsg").classList.remove("hidden")}}
function openViewer(id,p2p){VW={id,p2p:!!p2p,page:0,pages:1,file_idx:0,files:[],zoom:1,rot:0,status:"",printAct:"",cache:{}};
  $("viewerOv").classList.remove("hidden");$("vwImg").classList.add("hidden");$("vwChips").innerHTML="";vwLoad(0,0)}
function closeViewer(){if(VW&&A())A().viewer_close(VW.id).catch(()=>{});VW=null;$("viewerOv").classList.add("hidden");$("vwImg").src=""}
$("vwClose").onclick=closeViewer;
$("viewerOv").addEventListener("click",e=>{if(e.target.id==="viewerOv")closeViewer()});
$("vwPrev").onclick=()=>VW&&vwLoad(VW.file_idx,VW.page-1);
$("vwNext").onclick=()=>VW&&vwLoad(VW.file_idx,VW.page+1);
$("vwFilePrev").onclick=()=>VW&&(VW.rot=0,VW.zoom=1,vwLoad(VW.file_idx-1,0));
$("vwFileNext").onclick=()=>VW&&(VW.rot=0,VW.zoom=1,vwLoad(VW.file_idx+1,0));
$("vwZoomIn").onclick=()=>{if(VW){VW.zoom=Math.min(4,VW.zoom*1.25);vwTransform()}};
$("vwZoomOut").onclick=()=>{if(VW){VW.zoom=Math.max(.25,VW.zoom/1.25);vwTransform()}};
$("vwFit").onclick=()=>{if(VW){VW.zoom=1;VW.rot=0;vwTransform()}};
$("vwRotate").onclick=()=>{if(VW){VW.rot=(VW.rot+90)%360;vwTransform()}};
$("vwPrint").onclick=async()=>{if(!VW||!VW.printAct)return;const id=VW.id,p2p=VW.p2p,act=VW.printAct;closeViewer();
  const r=await call(p2p?"p2p_action":"order_action",id,act);
  if(r&&r.ok===false)toast(""+(r.error||"Failed"));else toast({cash:"Cash received – printing",approve:"Sent to printer",reprint:"Reprint started"}[act]||"Sent to printer")};
document.addEventListener("keydown",e=>{if(!VW)return;
  if(e.key==="Escape")closeViewer();
  else if(e.key==="ArrowRight")vwLoad(VW.file_idx,VW.page+1);
  else if(e.key==="ArrowLeft")vwLoad(VW.file_idx,VW.page-1);
  else if(e.key==="+"||e.key==="=")$("vwZoomIn").click();
  else if(e.key==="-")$("vwZoomOut").click()});


/* ---------- live queue ---------- */
const FIN=["printed","rejected","error"];let cleared=new Set();try{cleared=new Set(JSON.parse(localStorage.getItem("clrIds")||"[]"))}catch(e){}
const isHidden=o=>cleared.has(o.id)&&FIN.includes(o.status);
function clearBtn(n){return `<button class="fl clr" data-clear="1" title="Hide finished jobs from this list">Clear${n?` (${n})`:""}</button>`}
function doClear(){if(!S)return;const ids=S.queue.filter(o=>FIN.includes(o.status)&&!cleared.has(o.id)).map(o=>o.id);if(!ids.length){toast("Nothing to clear");return}ids.forEach(i=>cleared.add(i));try{localStorage.setItem("clrIds",JSON.stringify([...cleared].slice(-500)))}catch(e){}toast("Cleared "+ids.length+" finished job"+(ids.length>1?"s":""));renderQueue()}
const FILTERS=[["all","All"],["web","Web"],["p2p","P2P"],["whatsapp","WhatsApp"],["telegram","Telegram"],["cash","Cash pending"],["active","Printing"]];
$("filters").innerHTML=clearBtn(0)+FILTERS.map(([k,l])=>`<button class="fl" data-f="${k}">${l}</button>`).join("");
$("filters").onclick=e=>{if(e.target.closest("[data-clear]")){doClear();return}const b=e.target.closest("[data-f]");if(b){filter=b.dataset.f;if(S)renderQueue()}};
const STAT={wa_wait:["Choosing B&W / Color","info"],pay_choose:["Choosing payment","info"],pay_wait:["Waiting for UPI","info pulse"],cash_wait:["Cash Pending","amber pulse"],pp_preview:["Preview sent — waiting confirm","info pulse"],pending:["Waiting approval","amber"],approved:["Printing…","blue pulse"],printing:["Printing…","blue pulse"],printed:["Printed","ok"],error:["Failed","bad"],rejected:["Cancelled","mute"]};
function payBadge(o){if(o.pay_status==="paid")return["Paid via UPI","ok"];if(o.status==="cash_wait")return["Cash - Waiting Approval","amber pulse"];
  if(o.pay_status==="cash_received")return["Cash received","ok"];if(o.pay_status==="free")return["No charge","info"];if(o.status==="pay_wait")return['<svg class="vi"><use href="#i-hourglass"/></svg> Unpaid',"mute"];return['<svg class="vi"><use href="#i-hourglass"/></svg> Unpaid',"mute"]}
function actions(o){const a=[],f=o.has_files;
  if(o.status==="cash_wait")a.push(["Cash Received — Print Now","cash","go cashbtn"]);
  else if(o.status==="pay_wait")a.push(["Took cash instead — Print","cash","warn"]);
  else if(o.status==="wa_wait"){const ws=o.wa_state||{};if(ws.size_pending){[["1 · 3×3.5cm (12)","choice1"],["2 · 35×45 (8)","choice2"],["3 · 2×2in (2)","choice3"],["4 · 25×35 (12)","choice4"],["5 · 4×6 Full (original bg)","choice5"]].forEach(x=>a.push([x[0],x[1],"warn"]))}else{[["1 · B&W Document","choice1"],["2 · Color Document","choice2"],["3 · Passport Photo","choice3"]].forEach(x=>a.push([x[0],x[1],"warn"]))}a.push([o.kind==="passport"?"Print 12-Photo Sheet":"Cash Received — Print Now","cash","go cashbtn"])}
  else if(o.status==="pay_choose")a.push(["Cash Received — Print Now","cash","go cashbtn"]);
  else if(["pending","error"].includes(o.status))a.push([o.status==="error"?"Retry Print":"Approve & Print","approve","go"]);
  if(f&&!["rejected"].includes(o.status))a.push(["Preview","preview",""]);
  if(["printed","error"].includes(o.status)&&f)a.push(["Reprint","reprint",""]);
  if(["wa_wait","pay_choose","pay_wait","cash_wait","pending","error","approved"].includes(o.status))a.push(["Cancel","reject","red"]);
  return a}
const ago=ms=>{const s=Math.max(0,(Date.now()-ms)/1000);return s<60?"just now":s<3600?Math.floor(s/60)+" min ago":Math.floor(s/3600)+" h ago"};
const P2P_TXT={online:["ok","P2P first priority · Receiver online","direct orders print before Web / WhatsApp / Telegram · no Cloudflare requests"],connecting:["warn","⏳ P2P Receiver: Connecting…",""],reconnecting:["warn","P2P Receiver: Reconnecting…",""],
  offline:["bad","P2P Receiver: Offline","check the internet connection"],busy:["bad","P2P Receiver: ID in use","another counter (browser tab / other PC) already receives P2P files – close it"],
  outdated:["bad","P2P Receiver: website out of date","deploy the new p2p-counter.js / counter.js to Cloudflare"],off:["","P2P Receiver: Off","turn it on in Printers & Rules"]};
let p2pLoaded="";
function syncStatus(){const el=$("statusStrip");if(!el)return;
  const conn={ok:["ok","● Agent live"],badkey:["bad","● Wrong Agent Key"],offline:["bad","● Agent offline"],paused:["warn","● Paused"]}[S.conn]||["warn","● Agent starting…"];
  const w=S.wa||{},wa=w.state==="ready"?["ok","WhatsApp connected"]:w.state==="qr"?["warn","WhatsApp: scan QR"]:["bad","WhatsApp offline"];
  const p=S.p2p||{},p2=!p.enabled?["mute","P2P off"]:p.state==="online"?["ok","P2P live · receiving files"]:["warn","P2P "+(p.state||"connecting")];
  const pr=(S.printers||[]),on=pr.filter(x=>x.state==="Online"||x.state==="Printing").length;
  const prt=pr.length?(on?["ok","Printer ready ("+on+"/"+pr.length+")"]:["bad","Printer offline"]):["warn","No printer found"];
  setHtml(el,"statusstrip",[p2,conn,wa,prt].map(x=>`<span class="b ${x[0]}">${x[1]}</span>`).join(""))}
let p2pReloadAt=0;
function syncP2p(){const p=S.p2p||{};const want=p.enabled&&p.url?p.url:"";if(want!==p2pLoaded){p2pLoaded=want;$("p2pRx").src=want||"about:blank"}
  /* fast reconnect: receiver stale/offline/busy -> reload it (max once per 20 s), P2P must come back first */
  if(want&&["offline","busy","reconnecting","connecting"].includes(p.state)&&Date.now()-p2pReloadAt>20000){p2pReloadAt=Date.now();$("p2pRx").src="about:blank";setTimeout(()=>{if(p2pLoaded)$("p2pRx").src=p2pLoaded},350)}
  const x=P2P_TXT[p.state]||P2P_TXT.off;setHtml($("p2pBar"),"p2pbar",`<span class="b ${x[0]}">${x[1]}</span>${x[2]?`<span>${x[2]}</span>`:""}`)}
function renderQueue(){
  const q=S.queue.slice();
  /* newest active order first; print-complete at the very bottom */
  const done=o=>o.status==="printed"||o.status==="rejected";q.sort((a,b)=>(done(a)?1:0)-(done(b)?1:0)||b.created_at-a.created_at);
  const pend=q.filter(o=>o.status==="cash_wait").length,st=S.stats||{};
  animNum($("kUpi"),(st.upi&&st.upi.amount)||0,rs);animNum($("kCash"),(st.cash&&st.cash.amount)||0,rs);animNum($("kPages"),st.pages||0,n=>Math.round(n).toLocaleString("en-IN"));animNum($("kPend"),pend,n=>Math.round(n));
  $("kPendBox").classList.toggle("hot",pend>0);
  const bd=$("bdCash");bd.textContent=pend;bd.classList.toggle("hidden",!pend);
  setHtml($("filters"),"flt",clearBtn(q.filter(o=>FIN.includes(o.status)&&!cleared.has(o.id)).length)+FILTERS.map(([k,l])=>`<button class="fl ${filter===k?"on":""}" data-f="${k}">${l}${k==="cash"&&pend?` (${pend})`:""}</button>`).join(""));
  const list=q.filter(o=>!isHidden(o)).filter(o=>filter==="all"||(filter==="web"&&o.source==="web"&&!o.p2p)||(filter==="p2p"&&o.p2p)||(filter==="whatsapp"&&o.source==="whatsapp")||(filter==="telegram"&&o.source==="telegram")||(filter==="cash"&&o.status==="cash_wait")||(filter==="active"&&["approved","printing"].includes(o.status)));
  if(!S.has_key)return setHtml($("jobs"),"jobs",`<div class="empty glass"><big><svg class="vi"><use href="#i-key"/></svg></big>Enter your Agent key in Settings to start.</div>`);
  if(!list.length)return setHtml($("jobs"),"jobs",`<div class="empty glass"><big><svg class="vi"><use href="#i-${S.server_ok?"inbox":"alert"}"/></svg></big>${S.server_ok?"No print jobs here yet. New website, WhatsApp and cash orders appear instantly.":esc(S.server_err||"Connecting…")}</div>`);
  setHtml($("jobs"),"jobs",list.map(o=>{const src=o.p2p?["P2P Direct","p2p"]:o.source==="whatsapp"?["WhatsApp","wa"]:o.source==="telegram"?["Telegram","tg"]:o.source==="counter"?["Counter","ct"]:["Web","web"],sb=STAT[o.status]||[o.status,"mute"],pb=payBadge(o);
    const ext=((o.file_name||"").split(".").pop()||"").toUpperCase().slice(0,4),kindT={passport:"PASSPORT",id:"ID CARD",photo:"PHOTO"}[o.kind]||"FILE";
    const thumbs=o.thumbs&&o.thumbs.length?o.thumbs:(o.thumb?[o.thumb]:[]),exts=o.file_exts||[ext];
    const cell=(t,i,more)=>`<span class="cell${more?" more":""}"${more?` data-more="+${o.file_count-3}"`:""}>${t?`<img src="${t}" alt="">`:`<span class="tile"><b>${esc(exts[i]||kindT)}</b>${kindT}</span>`}</span>`;
    const thumbInner=o.file_count>1?`<span class="grid g${Math.min(o.file_count,4)}">${Array.from({length:Math.min(o.file_count,4)},(_,i)=>cell(thumbs[i]||"",i,false)).join("")}</span>`:(thumbs[0]?`<img src="${thumbs[0]}" alt="">`:`<span class="tile"><b>${esc(ext||kindT)}</b>${kindT}</span>`);
    const thumb=o.has_files?`<button class="jthumb${o.file_count>1?" multi":""}" data-a="preview" data-id="${esc(o.id)}" data-p2p="${o.p2p?1:0}" title="Preview${o.file_count>1?" · "+o.file_count+" files":""}">${thumbInner}${o.file_count>1?`<span class="cnt">+${o.file_count-1}</span>`:""}</button>`:"";
    return `<div class="job glass a-${o.status==="cash_wait"?"cash":src[1]} ${seenJobs.has(o.id)?"still":"fade"} ${o.status==="cash_wait"?"cash":""}">
      ${thumb}
      <div class="jh"><span class="src ${src[1]}">${src[0]}</span><div class="amt">${rs(o.amount)}</div></div>
      <div class="tok">${o.token?"#"+esc(o.token):esc(o.id)}</div>
      <div class="who">${esc(o.name||"Customer")}${o.phone?" · +"+esc(o.phone.replace(/^\+/,"")):""} · ${ago(o.created_at)}</div>
      <div class="meta"><span class="b">${o.kind==="passport"?""+(o.photos?o.photos+" photos · ":"")+(o.sheets||o.copies)+" sheet(s)":""+(o.pages||"–")+" pg × "+o.copies}</span>${o.file_count>1?`<span class="b">${o.file_count} files</span>`:""}<span class="b ${o.color?"col":"bw"}">${o.color?"Color":"B&W"}</span><span class="b">${esc(o.paper)}</span><span class="b ${pb[1]}">${pb[0]}</span><span class="b ${sb[1]}">${o.status==="cash_wait"?"Cash Pending: "+rs(o.amount):sb[0]}</span>${o.local&&!["approved","printing"].includes(o.status)?`<span class="b mute">${esc(o.local)}</span>`:""}${o.note?`<span class="b bad">${esc(o.note)}</span>`:""}</div>
      <div class="acts">${actions(o).map(([l,a,c])=>`<button class="btn ${c}" data-a="${a}" data-id="${esc(o.id)}" data-p2p="${o.p2p?1:0}">${l}</button>`).join("")}</div></div>`}).join(""));
}
$("jobs").onclick=async e=>{const b=e.target.closest("[data-a]");if(!b)return;const id=b.dataset.id,a=b.dataset.a;
  if(a==="preview"){openViewer(id,b.dataset.p2p==="1");return}
  if(a==="reject"&&!confirm("Cancel this order and delete the file?"))return;
  const p2p=b.dataset.p2p==="1";b.disabled=true;const r=a.startsWith("choice")?await call("wa_choice",id,a.slice(6)):await call(p2p?"p2p_action":"order_action",id,a);
  if(r&&r.ok===false){toast(""+(r.error||"Failed"));b.disabled=false}else toast(a.startsWith("choice")?"Selected for customer":({cash:"Cash received – printing",approve:"Sent to printer",reject:"Cancelled",reprint:"Reprint started"}[a]||"Done"))};
function notifyNew(){
  const cur={};S.queue.forEach(o=>cur[o.id]=o.status);
  if(seen){let hit=null;S.queue.forEach(o=>{const was=seen[o.id];
    if(was===undefined&&["wa_wait","pay_choose","cash_wait","pending","approved"].includes(o.status)&&o.source!=="counter")hit=hit||[o.p2p?"New P2P file":o.source==="whatsapp"?"New WhatsApp file":o.source==="telegram"?"New Telegram file":"New print job",(o.name||"Customer")];
    if(o.status==="cash_wait"&&was!==undefined&&was!=="cash_wait")hit=["Cash Pending: "+rs(o.amount),"Token #"+o.token+" is waiting for you"];
    if(o.status==="cash_wait"&&was===undefined)hit=["Cash Pending: "+rs(o.amount),"Token #"+o.token+" is waiting for you"]});
    if(hit){beep();popAlert(hit[0],hit[1])}}
  seen=cur}

/* ---------- whatsapp tab ---------- */
const WA_TXT={ready:["ok","Connected"],qr:["warn","Scan the QR code"],authenticated:["warn","Logging in…"],starting:["warn","Starting…"],disconnected:["bad","Disconnected – reconnecting"],error:["bad","Problem – see the log"],stopped:["bad","Stopped"],link:["warn","Not linked yet – QR coming"]};
function renderWa(){
  const w=S.wa,p=w.problem;let cls="bad",t="Stopped",sub="";
  if(w.installing){cls="warn";t="Installing WhatsApp parts…";sub="This takes a few minutes. Keep the window open."}
  else if(p){t={no_node:"Node.js is not installed",no_modules:"WhatsApp parts are not installed yet",no_script:"local-print-server.js is missing",no_key:"Enter the Agent key first"}[p];}
  else{const x=WA_TXT[w.state]||WA_TXT.stopped;cls=x[0];t=x[1];if(w.state==="ready")sub=w.number?"Connected: +"+w.number:"";if(w.state==="qr")sub="Open WhatsApp ▸ Linked devices ▸ Link a device"}
  $("waLed").className="led "+cls;$("waT").textContent=t;$("waS").textContent=sub;
  $("waDot").className="dot "+(w.state==="ready"?"ok":["qr","authenticated","starting","link"].includes(w.state)||w.installing?"warn":"bad");
  const showQr=!p&&w.state==="qr";$("waQrWrap").classList.toggle("hidden",!showQr);
  if(showQr&&$("qrDraw")._q!==w.qr){$("qrDraw")._q=w.qr;const d=$("qrDraw");d.innerHTML="";
    if(w.qr_img){const i=document.createElement("img");i.src=w.qr_img;i.width=260;i.height=260;d.appendChild(i)}else if(window.QRCode)new QRCode(d,{text:w.qr,width:260,height:260,correctLevel:QRCode.CorrectLevel.L});else d.textContent="QR library could not load (internet?)"}
  const pr=$("waProb");pr.classList.toggle("hidden",!p);
  if(p)pr.innerHTML={no_node:`<p>The WhatsApp bot needs <b>Node.js</b> (free).</p><button class="btn pri" data-w="node"><svg class="vi"><use href="#i-down"/></svg> Download Node.js</button>`,
    no_modules:`<p>One-time setup: install the WhatsApp parts (needs internet and Google Chrome or Microsoft Edge on this PC).</p><button class="btn pri" data-w="install">Install WhatsApp parts</button>`,
    no_script:`<p>Put <b>local-print-server.js</b> and <b>package.json</b> in the same folder as this app.</p><button class="btn" data-w="folder">Open app folder</button>`,no_key:`<p>Open Settings and enter the Agent key.</p>`}[p]||"";
  setHtml($("waBtns"),"wab",p?"":(w.running?`<button class="btn" data-w="reconnect">Reconnect</button><button class="btn red" data-w="logout">Logout / Unlink</button><button class="btn" data-w="stop"><svg class="vi"><use href="#i-stop"/></svg> Stop</button>`:`<button class="btn go" data-w="start"><svg class="vi"><use href="#i-play"/></svg> Start WhatsApp bot</button>`));
  renderWaLog();renderWaExtra()}
/* ---------- whatsapp: coloured log, today's cards, shop switch, messages, daily report ---------- */
let waLogFilter="all",waCfgInit=false;
function waCls(l){
  if(/❌|⚠️|FAILED|failed|error|could not|Could not|problem|disconnected|stopped|keeps stopping/i.test(l))return"bad";
  if(/💬/.test(l))return"msg";
  if(/🌙|💰|📨|🏪/.test(l))return"warn";
  if(/✅|🎉|🖨|🔐|📊|WhatsApp connected|printed|authenticated/i.test(l))return"ok";
  return"dim"}
function renderWaLog(){
  const lg=$("waLog"),end=lg.scrollTop+lg.clientHeight>=lg.scrollHeight-30,all=(S.wa&&S.wa.log)||[];
  let last=-1;all.forEach((l,i)=>{if(/WhatsApp connected \+\d+\s*$/.test(l))last=i});          /* the repeated "connected" lines: keep only the newest */
  const rows=all.map((l,i)=>[l,i]).filter(([l,i])=>!(/WhatsApp connected \+\d+\s*$/.test(l)&&i!==last)).map(([l])=>[l,waCls(l)])
    .filter(([l,c])=>waLogFilter==="all"||(waLogFilter==="bad"&&c==="bad")||(waLogFilter==="msg"&&(c==="msg"||c==="warn")));
  const html=rows.map(([l,c])=>{const m=/^(\d\d:\d\d:\d\d) (.*)$/.exec(l);return`<div class="ll ${c}">${m?`<span class="lt">${m[1]}</span> ${esc(m[2])}`:esc(l)}</div>`}).join("");
  setHtml(lg,"waLog",html||`<div class="ll dim">${waLogFilter==="bad"?"No problems":"Nothing yet."}</div>`);if(end)lg.scrollTop=1e9;
  document.querySelectorAll("#segLog button").forEach(b=>b.classList.toggle("on",b.dataset.lf===waLogFilter))}
$("segLog").onclick=e=>{const b=e.target.closest("[data-lf]");if(b){waLogFilter=b.dataset.lf;renderWaLog()}};
$("lgClear").onclick=()=>call("wa_log_clear");
$("lgCopy").onclick=()=>{const ta=document.createElement("textarea");ta.value=window.plainText($("waLog"));ta.style.cssText="position:fixed;left:-9999px";document.body.appendChild(ta);ta.select();
  try{document.execCommand("copy");toast("Log copied")}catch(e){toast("Copy failed")}ta.remove()};
function renderWaExtra(){
  const w=S.wa_cfg||{},t0=new Date().setHours(0,0,0,0),q=(S.queue||[]).filter(o=>o.source==="whatsapp"&&(o.created_at||0)>=t0);
  const sum=a=>a.reduce((s,o)=>s+(Number(o.amount)||0),0),paid=q.filter(o=>["approved","printing","printed"].includes(o.status)),cash=q.filter(o=>o.status==="cash_wait"),done=q.filter(o=>o.status==="printed");
  animNum($("wkAll"),q.length,n=>Math.round(n));animNum($("wkPaid"),paid.length,n=>Math.round(n));animNum($("wkCash"),cash.length,n=>Math.round(n));animNum($("wkDone"),done.length,n=>Math.round(n));
  setTxt($("wkAllS"),"wkAllS",q.length?"received today":"nothing yet");setTxt($("wkPaidS"),"wkPaidS",paid.length?rs(sum(paid)):"—");
  setTxt($("wkCashS"),"wkCashS",cash.length?rs(sum(cash))+" to collect":"nothing pending");setTxt($("wkDoneS"),"wkDoneS",done.length?"handed to customers":"—");
  $("wkCashBox").classList.toggle("hot",cash.length>0);
  const closed=!!w.closed;$("swShop").classList.toggle("on",!closed);
  setTxt($("shopT"),"shopT",closed?"Shop is closed":"Shop is open");
  setTxt($("shopS"),"shopS",closed?"Customers who message get the automatic 'closed' reply (once per hour per customer). Running prints are not stopped.":"The bot is answering customers normally.");
  setTxt($("rLast"),"rLast",w.report_last?"Last report sent: "+w.report_last:"");
  if(S.wa_cfg&&!waCfgInit){waCfgInit=true;$("mClosed").value=w.msg_closed;$("mWelcome").value=w.msg_welcome;$("mPrice").value=w.msg_price;$("mReady").value=w.msg_ready;
    $("swRep").classList.toggle("on",!!w.report_on);$("rTime").value=w.report_time;$("rTo").value=w.report_to}}
$("swShop").onclick=()=>call("wa_set_closed",!(S.wa_cfg&&S.wa_cfg.closed));
$("mSave").onclick=async()=>{const r=await call("wa_save_msgs",{closed:$("mClosed").value,welcome:$("mWelcome").value,price:$("mPrice").value,ready:$("mReady").value});toast(r&&r.ok?"Messages saved":"Could not save")};
$("mReset").onclick=()=>{const w=S.wa_cfg||{};$("mClosed").value=w.default_closed||"";$("mWelcome").value="";$("mPrice").value=w.default_price||"";$("mReady").value="";toast("Default restored – press Save")};
$("swRep").onclick=()=>$("swRep").classList.toggle("on");
$("rSave").onclick=async()=>{const r=await call("wa_save_report",{on:$("swRep").classList.contains("on"),time:$("rTime").value,to:$("rTo").value});toast(r&&r.msg||"Could not save")};
$("rNow").onclick=async()=>{toast("Sending…");const r=await call("wa_report_now");toast(r&&r.msg||"Error")};
$("pWa").onclick=async e=>{const b=e.target.closest("[data-w]");if(!b)return;const k=b.dataset.w;
  if(k==="logout"&&!confirm("Unlink this WhatsApp number from the shop PC?\nYou will have to scan a new QR code."))return;
  const fn={node:()=>call("open_url","https://nodejs.org/en/download"),install:()=>call("wa_install"),folder:()=>call("wa_folder"),reconnect:()=>call("wa_reconnect"),logout:()=>call("wa_logout"),stop:()=>call("wa_stop"),start:()=>call("wa_start")}[k];if(fn)fn()};

/* ---------- printers & rules ---------- */
const ROLES=[["bw","1","printer","Document B&W","A4 black & white"],["color","2","palette","Document Colour","A4 colour prints"],["photo","3","image","Photo 4×6","Photo prints, high quality"],["passport","4","scan","Passport","Passport photo sheets"],["id","5","card","ID Card","ID / PVC card sheets"],["a3","6","doc","A3","Large A3 prints"]];
const PAPERS=["A4","A3","A5","letter","legal"],PAPERS_PP=["4x6","A4"],PAPERS_ID=["A4","4x6"];
ROLES.forEach(([k,n,ic,t,sub])=>{const d=document.createElement("div");d.className="pc";
  const papers=k==="passport"?PAPERS_PP:k==="id"?PAPERS_ID:PAPERS;
  const extra=k==="photo"?`<label><input type="radio" name="fit" value="contain"> Whole photo (no crop)</label><label><input type="radio" name="fit" value="cover"> Fill 4×6 (crop edges)</label><button class="mini" data-act="prefs">Photo quality…</button><button class="mini" data-act="queue">+ Create photo queue</button>`
   :k==="a3"?`<button class="mini" data-act="prefs">Printer preferences…</button>`
   :`<div class="pl">Paper &amp; tray</div><div class="two"><select id="pap_${k}">${papers.map(p=>`<option>${p}</option>`).join("")}</select><input type="text" id="bin_${k}" placeholder="Tray" maxlength="2" title="Paper tray number (optional)"></div><button class="mini" data-act="prefs">${k==="passport"||k==="id"?"Photo quality…":"Printer preferences…"}</button>`;
  const dup=(k==="photo"||k==="passport")?"":`<div class="dup"><label for="dup_${k}">Default print side — customer choice on the order wins</label><select id="dup_${k}"><option value="single">Single-Sided (1-Side)</option><option value="duplex">Duplex (Both Sides)</option></select></div>`;
  d.innerHTML=`<div class="ic"><svg class="vi"><use href="#i-${ic}"/></svg></div><h3>${t}<span class="autob hidden" id="auto_${k}">AUTO</span></h3><div class="sub">${sub}</div><div class="pl">Printer</div><select id="sel_${k}"></select><hr>${extra}${dup}<div class="pill" id="pill_${k}">Select a printer</div>`;
  $("grid").appendChild(d);d.querySelector("select").onchange=e=>call("set_role",k,e.target.value);
  d.querySelectorAll("[data-act]").forEach(b=>b.onclick=async()=>{const r=await call(b.dataset.act==="prefs"?"printer_prefs":"make_queue",k);if(r&&r.msg)toast(r.msg)});
  const pp=d.querySelector("#pap_"+k);if(pp)pp.onchange=e=>call("set_pref","paper_"+k,e.target.value);
  const bb=d.querySelector("#bin_"+k);if(bb)bb.onchange=e=>call("set_pref","bin_"+k,e.target.value);
  const dd=d.querySelector("#dup_"+k);if(dd)dd.onchange=e=>{call("set_pref","duplex_"+k,e.target.value);toast(e.target.value==="duplex"?"Duplex ON – prints on both sides (printer must support auto-duplex)":"Single-sided printing")}});
document.querySelectorAll("input[name=fit]").forEach(r=>r.onchange=e=>call("set_photo_fit",e.target.value));
$("swAuto").onclick=()=>call("set_flag","autoprint",!(S.flags&&S.flags.autoprint));
$("swKeep").onclick=()=>call("set_flag","keepfiles",!(S.flags&&S.flags.keepfiles));
$("swSound").onclick=()=>call("set_pref","sound",!S.prefs.sound);
$("swPreview").onclick=()=>call("set_pref","preview_on",S.prefs.preview_on!==true);
$("swP2p").onclick=()=>call("set_pref","p2p_receiver",S.prefs.p2p_receiver===false);
$("segBot").onclick=e=>{const b=e.target.closest("[data-v]");if(b)call("set_flag","wabot",b.dataset.v)};
$("bSave").onclick=async()=>{await call("save_all");toast("Settings saved")};
let wasSyncing=false;async function doSync(){const b=$("bSyncSide");if(b.disabled)return;b.disabled=true;b.classList.add("spin");b.lastChild.textContent=" Syncing…";const r=await call("sync_now");if(r&&r.syncing===false){b.disabled=false;b.classList.remove("spin");b.lastChild.textContent=" Sync Now"}}
if($("bSync"))$("bSync").onclick=doSync;$("bSyncSide").onclick=doSync;
$("bRef").onclick=async()=>{await call("refresh_printers");toast("Printer list refreshed")};
$("bAuto").onclick=async()=>{toast("Reading printer capabilities from Windows…");const r=await call("auto_detect");toast(r&&r.msg||"Auto-detect finished")};
if($("bPoster"))$("bPoster").onclick=()=>call("open_poster");
$("sidePoster").onclick=()=>{const d=document.createElement("div");d.className="ov";d.innerHTML='<div class="modal posterbig"><h3>Scan to Print</h3><p>Upload from your phone \u00b7 Pay UPI or cash \u00b7 Collect your print at the counter</p><img alt="QR code for rajeshshop.in" src="'+$("sidePoster").querySelector("img").src+'"><b style="font-size:19px">rajeshshop.in</b><p style="margin-top:2px">Digital Seva Kendra</p><div class="btnbar" style="justify-content:center"><button class="btn pri" id="posterOpen">Open / Print poster</button><button class="btn" id="posterClose">Close</button></div></div>';document.body.appendChild(d);d.onclick=e=>{if(e.target===d)d.remove()};d.querySelector("#posterClose").onclick=()=>d.remove();d.querySelector("#posterOpen").onclick=()=>call("open_poster")};
$("bPause").onclick=()=>call("toggle_pause");
const STATE_UI={Online:["● Printer Ready","ok"],Printing:["● Printing…","info"],Offline:["● Printer Offline","bad"],Error:["● Printer Error","warn"]};
function renderRules(){
  const f=S.flags||{};$("swAuto").classList.toggle("on",f.autoprint!==false);$("swKeep").classList.toggle("on",!!f.keepfiles);$("swSound").classList.toggle("on",!!S.prefs.sound);$("swPreview").classList.toggle("on",S.prefs.preview_on===true);$("prevT").textContent=S.prefs.preview_on===true?"Preview is ON":"Preview is OFF";$("swP2p").classList.toggle("on",S.prefs.p2p_receiver!==false);
  document.querySelectorAll("#segBot button").forEach(b=>b.classList.toggle("on",b.dataset.v===(f.wabot||"ask")));
  [["stAuto",f.autoprint!==false],["stKeep",!!f.keepfiles],["stSound",!!S.prefs.sound],["stP2p",S.prefs.p2p_receiver!==false]].forEach(([id,on])=>{const e=$(id);e.textContent=on?"ON":"OFF";e.classList.toggle("on",on)});
  $("stBot").textContent=(f.wabot||"ask")==="instant"?"INSTANT B&W":"ASK FIRST";
  const nk=S.printers.map(p=>p.name).join("|"),by={};S.printers.forEach(p=>by[p.name]=p.state);
  ROLES.forEach(([k])=>{const sel=$("sel_"+k);
    if(nk!==namesKey||sel.options.length===0)sel.innerHTML='<option value=""></option>'+S.printers.map(p=>`<option>${esc(p.name)}</option>`).join("");
    const ab=$("auto_"+k);if(ab)ab.classList.toggle("hidden",!(S.profiles_auto&&S.profiles_auto[k]));
    if(document.activeElement!==sel)sel.value=S.roles[k]||"";
    const pp=$("pap_"+k);if(pp&&document.activeElement!==pp)pp.value=S.prefs["paper_"+k]||"A4";const bb=$("bin_"+k);if(bb&&document.activeElement!==bb)bb.value=S.prefs["bin_"+k]||"";const dd=$("dup_"+k);if(dd&&document.activeElement!==dd)dd.value=S.prefs["duplex_"+k]||"single";
    const name=S.roles[k],st=by[name],pill=$("pill_"+k);
    if(!name){pill.textContent="Select a printer";pill.className="pill"}else if(!st){pill.textContent="● Printer not found";pill.className="pill bad"}else{const u=STATE_UI[st]||["● "+st,""];pill.textContent=u[0];pill.className="pill "+u[1]}});
  namesKey=nk;document.querySelectorAll("input[name=fit]").forEach(r=>r.checked=(r.value===S.photo_fit));
  const lg=$("log"),end=lg.scrollTop+lg.clientHeight>=lg.scrollHeight-30;setTxt(lg,"log",window.filterLogLines?window.filterLogLines(S.log.slice(-100)):S.log.slice(-100).join("\n"));if(end)lg.scrollTop=1e9}

/* ---------- header / theme / settings ---------- */
$("bTheme").onclick=()=>call("set_pref","theme",S.prefs.theme==="dark"?"light":"dark");
$("bSound").onclick=()=>call("set_pref","sound",!S.prefs.sound);
$("bSettings").onclick=()=>{$("fSite").value=S.site_full;$("fKey").value=S.key;$("fGemini").value=S.gemini_key||"";$("fOcrMode").value=S.ocr_mode||"auto";$("fOpen").checked=S.open_counter;$("fStart").checked=S.startup;$("fWa").checked=S.prefs.wa_auto!==false;openSettings("conn")};
/* ---------- Tools / Dependencies check (v2.1) ---------- */
let toolsTimer=null,toolsPending=null;
function renderTools(st){
  const busy=st.checking||st.installing;
  $("toolsRecheck").disabled=!!busy;$("toolsRecheck").textContent=st.checking?"Checking…":"Recheck";
  if(!st.items||!st.items.length){$("toolsList").innerHTML='<div class="toolrow"><div class="tm"><b>Checking this PC…</b><p>Looking for every tool the agent needs.</p></div><span class="tstat chk">Checking</span></div>'}
  else $("toolsList").innerHTML=st.items.map(i=>{
    const installing=st.installing===i.id;
    const stat=installing?'<span class="tstat chk">Installing…</span>':i.status==="installed"?'<span class="tstat ok">Installed</span>':'<span class="tstat bad">Missing</span>';
    const btn=i.action?`<button class="btn sm ${i.level==="Required"?"pri":""}" data-tool="${esc(i.id)}" ${busy?"disabled":""}>${esc(i.action_label||"Download / Install")}</button>`:"";
    return `<div class="toolrow"><div class="tm"><b>${esc(i.name)}</b><span class="lvl ${i.level==="Optional"?"opt":""}">${esc(i.level)}</span><p>${esc(i.purpose)}</p>${i.detail?`<div class="det">${esc(i.detail)}</div>`:""}</div><div class="tr">${stat}${btn}</div></div>`}).join("");
  document.querySelectorAll("[data-tool]").forEach(b=>b.onclick=()=>askToolInstall(b.dataset.tool,st));
  const m=$("toolsMsg");m.textContent=st.error||st.msg||"";m.className="toolsmsg"+(st.error?" err":"");
  if(busy&&!toolsTimer)toolsTimer=setInterval(pollTools,1200);
  if(!busy&&toolsTimer){clearInterval(toolsTimer);toolsTimer=null}
}
async function pollTools(){try{renderTools(await A().tools_state())}catch(e){}}
function askToolInstall(id,st){
  const i=(st.items||[]).find(x=>x.id===id);if(!i)return;toolsPending=id;
  const c=$("toolsConfirm");c.classList.remove("hidden");
  c.innerHTML=`<b>${esc(i.action_label||"Install")} — ${esc(i.name)}?</b><div style="margin:6px 0 12px">${esc(i.confirm||"")}</div><span class="row"><button class="btn" id="toolNo">Cancel</button><button class="btn pri" id="toolYes">Yes, continue</button></span>`;
  c.scrollIntoView({behavior:"smooth",block:"nearest"});
  $("toolNo").onclick=()=>{toolsPending=null;c.classList.add("hidden")};
  $("toolYes").onclick=async()=>{c.classList.add("hidden");try{renderTools(await A().tools_install(toolsPending))}catch(e){toast("Error: "+(e&&e.message||e))}toolsPending=null};
}
window.loadDeps=async()=>{$("toolsConfirm").classList.add("hidden");
  renderTools({checking:true,installing:"",items:[],msg:"",error:""});
  try{renderTools(await A().tools_check())}catch(e){renderTools({checking:false,installing:"",items:[],msg:"",error:"Check failed: "+(e&&e.message||e)})}};
$("toolsRecheck").onclick=async()=>{try{renderTools(await A().tools_check())}catch(e){}};
$("toolsClose").onclick=()=>{$("ov").classList.add("hidden");if(toolsTimer){clearInterval(toolsTimer);toolsTimer=null}};
$("ov").onclick=e=>{if(e.target===$("ov"))$("toolsClose").click()};
$("fCancel").onclick=()=>$("ov").classList.add("hidden");
$("fQuit").onclick=()=>{if(confirm("Quit completely?\nPrinting and the WhatsApp bot will stop."))A().quit_app()};
$("fSaveBtn").onclick=async()=>{const r=await call("save_settings",{site:$("fSite").value,key:$("fKey").value,gemini_key:$("fGemini").value,ocr_mode:$("fOcrMode").value,open_counter:$("fOpen").checked,startup:$("fStart").checked,wa_auto:$("fWa").checked,preview_on:S.prefs.preview_on===true});$("ov").classList.add("hidden");if(tab==="counter")loadNativeCounter();
  const p=r&&r.pin;toast(p==="wrong"?"Saved, but the website REJECTED this Agent key – it must equal AGENT_KEY in Cloudflare":p==="ok"?"Saved – Agent key is correct":p==="offline"?"Saved (website unreachable, key not checked)":"Connection saved")};
function render(){
  if(document.documentElement.dataset.theme!==(S.prefs.theme||"light")){document.documentElement.dataset.theme=S.prefs.theme||"light";/* theme applied above */}else document.documentElement.dataset.theme=S.prefs.theme||"light";$("bTheme").innerHTML='<svg class="vi"><use href="#i-'+(S.prefs.theme==="dark"?"sun":"moon")+'"/></svg>';$("bSound").innerHTML='<svg class="vi"><use href="#i-'+(S.prefs.sound?"bell":"bellx")+'"/></svg>';
  const c=S.conn,m={ok:["● Agent live","Connected & ready","ok"],badkey:["● Wrong Agent Key","Open Settings and fix the key","bad"],offline:["● Offline","No internet / website unreachable","bad"],paused:["● Paused","Printing is on hold","warn"]}[c]||["● Starting…","Please wait",""];
  $("chip").className="chip "+m[2];$("chipT").textContent=m[0];$("chipS").textContent=m[1];$("sync").textContent=S.syncing?"Syncing…":S.sync_text;{const b=$("bSyncSide");b.disabled=!!S.syncing;b.classList.toggle("spin",!!S.syncing);b.lastChild.textContent=S.syncing?" Syncing…":" Sync Now";if(wasSyncing&&!S.syncing)toast(S.sync_err?"Sync failed: "+S.sync_err:"Synced — up to date");wasSyncing=!!S.syncing}
  $("bPause").innerHTML='<svg class="vi"><use href="#i-'+(S.paused?"play":"pause")+'"/></svg>'+(S.paused?"Resume Printing":"Pause Printing");$("bPause").classList.toggle("on",S.paused);
  const cashN=S.queue.filter(o=>o.status==="cash_wait").length;$("bdCash").textContent=cashN;$("bdCash").classList.toggle("hidden",!cashN);
  $("waDot").className="dot "+(S.wa.state==="ready"?"ok":["qr","authenticated","starting","link"].includes(S.wa.state)||S.wa.installing?"warn":"bad");
  {const t=S.tg||{};$("tgDot").className="dot "+(!t.on?"hidden":t.state==="ready"?"ok":t.state==="badtoken"?"bad":"warn")}
  try{syncStatus()}catch(e){} try{syncP2p()}catch(e){}                        /* the hidden P2P receiver keeps running on every tab */
  try{notifyNew()}catch(e){}                                   /* sound + alerts always run; only the visible tab is drawn */
  if(tab==="wa"){try{renderTg()}catch(e){}} try{if(tab==="queue")renderQueue();else if(tab==="wa")renderWa();else if(tab==="rules")renderRules()}catch(e){} }
let active=true,tick=null,busy=false;

/* ---------- Wi-Fi Share (v2.35) ---------- */
let wifiSel="",wifiSig="",wifiMsgSeq=0,wifiBusy=false,custSig="",custReqSig="";
function fmtSize(n){n=+n||0;if(n<1024)return n+" B";if(n<1048576)return (n/1024).toFixed(1)+" KB";if(n<1073741824)return (n/1048576).toFixed(1)+" MB";return (n/1073741824).toFixed(2)+" GB"}
let _wifiTick=0;async function wifiPoll(){if(document.hidden)return;if(typeof tab!=="undefined"&&tab!=="cyber"&&(++_wifiTick%10))return;if(!A()||!A().wifi_state)return;try{renderWifi(await A().wifi_state())}catch(e){}}
function wifiQueueHtml(q,kind){
  return (q||[]).map(it=>{
    const done=it.status==="complete",pct=done?100:(it.percent||0);
    const st=done?"Complete":it.status==="sending"?"Sending…":it.status==="receiving"?"Receiving…":
      it.status==="queued"?"Queued":it.status==="paused"?"Paused - will resume":
      it.status==="rejected"?"Rejected":it.status==="failed"?"Failed":"";
    const bytes=kind==="send"?fmtSize(it.sent)+" / "+fmtSize(it.size):fmtSize(it.received)+" / "+fmtSize(it.size);
    return '<div class="wifi-qrow'+(done?" complete":"")+'"><span class="qn">'+esc(it.file)+
      (it.from?' <small>· from '+esc(it.from)+"</small>":"")+'</span><span class="qs">'+st+" · "+bytes+
      '</span><span class="qp">'+pct+"%</span></div>"}).join("");
}
function renderWifi(w){
  if(!w)return;
  const rcv=w.recv||{},snd=w.send||{};
  const pendReqs=(w.customer&&w.customer.requests)||[];
  $("bdWifi").classList.toggle("hidden",!(rcv.active||snd.active||pendReqs.length));
  $("bdWifi").textContent=pendReqs.length?String(pendReqs.length):"!";
  if(w.msg_seq&&w.msg_seq!==wifiMsgSeq){const first=wifiMsgSeq===0;wifiMsgSeq=w.msg_seq;
    if(!first&&w.last_msg){const ok=w.last_msg.indexOf("Complete")>=0;toast(w.last_msg,ok);if(ok||w.last_msg.indexOf("wants to send")>=0)try{beep()}catch(e){}}}
  if(tab!=="cyber"||$("cyWifi").classList.contains("hidden"))return;  /* v2.66 Wi-Fi is inside Cyber Tools (tab=cyber) - old tab==="wifi" guard made QR/devices/Accept never render */
  {const c=w.customer||{},sig=(c.url||"")+"|"+(c.qr_img?"img":"")+"|"+(c.error||"");
   if(sig!==custSig){custSig=sig;
     $("custUrl").textContent=c.url||c.error||"No Wi-Fi/LAN address yet — connect this PC to the shop Wi-Fi.";
     const q=$("custQr");q.innerHTML="";
     if(c.qr_img){const i=document.createElement("img");i.src=c.qr_img;i.alt="Customer Wi-Fi Send QR";q.appendChild(i)}
     else if(c.url&&window.QRCode){try{new QRCode(q,{text:c.url,width:210,height:210,correctLevel:QRCode.CorrectLevel.M})}catch(e){q.innerHTML='<p class="wifi-note">QR could not be drawn — customer can type the link below.</p>'}}
     else q.innerHTML='<p class="wifi-note">'+(c.url?"QR library could not load (internet?) — customer can type the link below.":"Waiting for Wi-Fi…")+"</p>";
   }
   const rsig=JSON.stringify(pendReqs.map(r=>[r.id,r.wait_s>60]));
   if(rsig!==custReqSig){custReqSig=rsig;
     $("custReqs").innerHTML=pendReqs.map(r=>
       '<div class="cust-req"><h4>Customer wants to send files — '+esc(r.name)+'</h4>'
       +'<div class="rf">'+(r.files||[]).map(f=>esc(f.name)+' <small>('+fmtSize(f.size)+')</small>').join('<br>')+'</div>'
       +'<div class="rmeta">'+(r.files||[]).length+' file(s) · '+fmtSize(r.total)+' total · from '+esc(r.ip)+' · waiting for your decision</div>'
       +'<div class="btnbar"><button class="btn green" data-cust-accept="'+esc(r.id)+'">Accept — receive files</button>'
       +'<button class="btn red" data-cust-reject="'+esc(r.id)+'">Reject</button></div></div>').join("");
     document.querySelectorAll("[data-cust-accept]").forEach(b=>b.onclick=async()=>{try{custReqSig="";renderWifi(await A().wifi_customer_decide(b.dataset.custAccept,true));toast("Accepted — files are coming",true)}catch(e){}});
     document.querySelectorAll("[data-cust-reject]").forEach(b=>b.onclick=async()=>{try{custReqSig="";renderWifi(await A().wifi_customer_decide(b.dataset.custReject,false));toast("Rejected — no files will be sent")}catch(e){}});
   }
   $("custNote").textContent=(c.last_folder?("Last customer folder: "+c.last_folder+" · "):"")+"No size limit. The QR/link changes every time the Agent restarts — press New QR to cancel the old one at once.";
  }
  $("wifiMe").textContent="This PC: "+w.name+" · visible automatically while the Agent runs · saves to "+w.save_dir;
  const devs=w.devices||[];
  if(!devs.some(d=>d.ip+"|"+d.port===wifiSel))wifiSel=devs.length?devs[0].ip+"|"+devs[0].port:"";
  const sig=JSON.stringify([devs.map(d=>[d.ip,d.port,d.name,d.platform]),wifiSel,w.files,w.send.active]);
  if(sig!==wifiSig){
    wifiSig=sig;
    $("wifiDevices").innerHTML=devs.length?devs.map(d=>'<button class="wifi-dev'+(d.ip+"|"+d.port===wifiSel?" on":"")+'" data-wifi-dev="'+esc(d.ip)+"|"+d.port+'"><span><b>'+esc(d.name)+'</b><small>'+esc(d.platform||"device")+" · "+esc(d.ip)+'</small></span><span class="dot2"></span></button>').join("")
      :'<p class="wifi-note">Searching… open the Android Agent on the phone (same Wi-Fi) and it will appear here by itself.</p>';
    document.querySelectorAll("[data-wifi-dev]").forEach(b=>b.onclick=()=>{wifiSel=b.dataset.wifiDev;wifiSig="";wifiPoll()});
    $("wifiFiles").innerHTML=(w.files&&w.files.length)?w.files.map(f=>'<div class="wifi-file"><span>'+esc(f.name)+'</span><small>'+fmtSize(f.size)+"</small></div>").join("")
      :'<p class="wifi-note">No files chosen yet.</p>';
    $("wifiSend").disabled=!wifiSel||!(w.files&&w.files.length)||w.send.active;
  }
  const sd=w.send||{},rc=w.recv||{};
  $("wifiSendBox").classList.toggle("hidden",!(sd.active||sd.msg||(w.send_queue||[]).length));
  $("wifiSendBar").style.width=(sd.done?100:(sd.percent||0))+"%";
  $("wifiSendBar").classList.toggle("done",!!sd.done);
  $("wifiSendStatus").classList.toggle("hidden",!sd.done);
  $("wifiSendStatus").textContent=sd.done?"Complete — 100%":"";
  $("wifiSendMsg").textContent=sd.msg?((sd.file?sd.file+" · ":"")+(sd.done?100:(sd.percent||0))+"%"+(sd.size?" · "+fmtSize(sd.sent)+" / "+fmtSize(sd.size):"")+" — "+sd.msg):"";
  $("wifiSendQueue").innerHTML=wifiQueueHtml(w.send_queue,"send");
  $("wifiRecvBox").classList.toggle("hidden",!(rc.active||rc.msg||(w.recv_queue||[]).length));
  $("wifiRecvBar").style.width=(rc.done?100:(rc.percent||0))+"%";
  $("wifiRecvBar").classList.toggle("done",!!rc.done);
  $("wifiRecvStatus").classList.toggle("hidden",!rc.done);
  $("wifiRecvStatus").textContent=rc.done?"Complete — 100%":"";
  $("wifiRecvMsg").textContent=rc.msg?((rc.done?100:(rc.percent||0))+"%"+(rc.size?" · "+fmtSize(rc.received)+" / "+fmtSize(rc.size):"")+" — "+rc.msg):"";
  $("wifiRecvQueue").innerHTML=wifiQueueHtml(w.recv_queue,"recv");
  $("wifiLast").textContent=w.error?(""+w.error):(w.last_msg||"");
}
$("wifiDiscover").onclick=async()=>{if(wifiBusy||!A())return;wifiBusy=true;$("wifiDiscover").textContent="Searching…";try{renderWifi(await A().wifi_discover())}catch(e){}wifiBusy=false;$("wifiDiscover").textContent="Discover devices"};
$("wifiPick").onclick=async()=>{if(!A())return;try{wifiSig="";renderWifi(await A().wifi_pick_files())}catch(e){}};
$("wifiSend").onclick=async()=>{if(!A()||!wifiSel)return;const p=wifiSel.split("|");try{const r=await A().wifi_send(p[0],+p[1]||47832);if(r&&r.msg)toast(r.msg);wifiPoll()}catch(e){}};
$("custOpenFolder").onclick=async()=>{if(!A()||!A().wifi_open_customer_folder)return;try{const r=await A().wifi_open_customer_folder();if(r&&r.msg)toast(r.msg,!!r.ok)}catch(e){toast("Could not open folder")}};
$("custNewQr").onclick=async()=>{if(!A()||!A().wifi_customer_new_qr)return;try{custSig="";renderWifi(await A().wifi_customer_new_qr());toast("New QR made — old QR/link stopped",true)}catch(e){}};
$("wifiOpenFolder").onclick=async()=>{if(!A()||!A().wifi_open_folder)return;try{const r=await A().wifi_open_folder();if(r&&r.msg)toast(r.msg,!!r.ok)}catch(e){toast("Could not open folder")}};
setInterval(wifiPoll,900);wifiPoll();

async function refresh(){if(!A()||busy)return;busy=true;try{S=await A().get_state();render();  if(firstState){firstState=false;if(S.open_counter&&S.has_key)showTab("counter");if(!S.has_key){$("bSettings").click();toast("Enter your Agent key to start")}}}catch(e){}busy=false}
function schedule(){clearInterval(tick);tick=setInterval(refresh,active?2000:10000)} /* V2.61 hidden/minimized: slow refresh, never stop (P2P/live) */
window.__setActive=function(on){active=!!on;document.documentElement.classList.toggle("paused",!active);if(active)refresh();schedule()};   /* called by the app when the window is hidden / shown */
document.addEventListener("visibilitychange",()=>window.__setActive(!document.hidden));

/* ---------- Cyber Tools (v2.42): 20 offline counter tools, lazy-built on first open ---------- */
const CY_TOOLS=[
 ["wifi","Wi-Fi Share","Customer QR · phone ⇄ PC files","wifi","Daily","#0284c7","#22c55e","customer qr send receive phone"],
 ["print","Print","B&W / Colour / Duplex","printer","Daily","#ea580c","#f59e0b","xerox copy"],
 ["scan","Scan","Any scanner, multi-page PDF / JPEG","scan","Daily","#7c3aed","#ec4899","scanner jpeg jpg"],
 ["photoprint","Photo Print","Passport sheets, AI background","image","Photo & Card","#db2777","#f59e0b","passport photo"],
 ["pvc","PVC Tool","Auto-crop ID cards for PVC","card","Photo & Card","#0891b2","#2563eb","aadhaar pan voter card"],
 ["autoid","Auto ID Card","Front + back on A4","card","Photo & Card","#059669","#84cc16","aadhaar pan voter a4"],
 ["photosign","Photo & Sign","Exact pixel & KB","palette","Photo & Card","#9333ea","#db2777","resize kb signature"],
 ["joiner","Photo + Sign Joiner","Photo and signature in one image","merge","Photo & Card","#c026d3","#fb7185","join combine signature"],
 ["pan","PAN Tool","Photo, sign & form","file","Photo & Card","#b45309","#ea580c","pan form"],
 ["autocrop","Auto Crop","Photos to clean PDF","crop","PDF","#0f766e","#22c55e","document clean straighten"],
 ["portalpdf","Portal PDF — Under 500 KB","One PDF under the limit","doc","PDF","#dc2626","#f97316","upload size kb"],
 ["merge","Merge Tool","Anything to one PDF","merge","PDF","#2563eb","#06b6d4","join combine"],
 ["pdfsplit","Split PDF","Extract pages / one PDF per page","clip","PDF","#4f46e5","#06b6d4","separate extract pages"],
 ["pdfrotate","Rotate PDF","Fix sideways pages","refresh","PDF","#0891b2","#22c55e","turn sideways"],
 ["compress","Compress","PDF & image to a size","box","PDF","#ea580c","#dc2626","kb size small"],
 ["convert","Convert","JPG · PNG · PDF · Word · Excel","refresh","PDF","#7c3aed","#2563eb","jpg png word excel"],
 ["pdfeditor","PDF Editor","Click text & change it","pen","PDF","#be123c","#f97316","edit text"],
 ["pdflock","Lock / Unlock PDF","Password protect or remove","lock","PDF","#334155","#ea580c","password protect unlock"],
 ["watermark","Watermark","Name / COPY text on PDF","spark","PDF","#9333ea","#f59e0b","copy stamp name"],
 ["esign","E Sign","Verify signed PDFs","check","PDF","#15803d","#65a30d","digital signature verify"],
 ["miniprint","Mini Print","2–16 pages per sheet","clip","Daily","#0369a1","#38bdf8","n-up sheet"],
 ["screenshot","Edit Screenshot","Change words in a picture","image","More","#db2777","#7c3aed","ocr picture text"],
 ["qr","QR Generator","PNG · JPG · SVG","qr","Business","#111827","#ea580c","upi link code"],
 ["resume","Resume Maker","Templates, PDF + Word","doc","Business","#2563eb","#7c3aed","cv biodata job"],
 ["bill","Bill Maker","Invoices with UPI QR","receipt","Business","#059669","#f59e0b","invoice cash memo"],
 ["visiting","Visiting Card","10 cards on one A4 sheet","card","Business","#b45309","#db2777","business card"],
 ["record","Screen Recording","Hide private areas","video","More","#dc2626","#7c3aed","video record"]];
let cyBuilt=false,cyTool=null,cyFiles={},cyJob=null,cyPoll=null,cyOutputs=[],cyEdits=[],cyBoxes=[],cyWords=null,cyScanPages=[],cyTpl=1,cyShop=null,cyRates={};
const cyIcon=n=>'<svg class="vi"><use href="#i-'+n+'"/></svg>';
function cySay(m){$("cyMsg").textContent=m||""}
function cyProgress(on,pct){const w=$("cyProgWrap"),b=$("cyProg");if(!w||!b)return;
  if(on){w.classList.remove("hidden");b.style.width=(pct||35)+"%";b.classList.toggle("cy-indet",!pct)}
  else{w.classList.add("hidden");b.classList.remove("cy-indet");b.style.width="0%"}}
let cyCat="All",cyQuery="";
const CY_CATS=["All","Daily","Photo & Card","PDF","Business","More","Favourites"];
function cyStore(k,v){try{if(v===undefined)return JSON.parse(localStorage.getItem(k)||"[]");localStorage.setItem(k,JSON.stringify(v))}catch(e){return[]}}
function cyBuild(){
  if(cyBuilt){cyRenderGrid();return}cyBuilt=true;
  $("cyCats").innerHTML=CY_CATS.map(c=>'<button class="cy-cat'+(c===cyCat?" on":"")+'" data-cat="'+esc(c)+'">'+esc(c)+'</button>').join("");
  document.querySelectorAll("[data-cat]").forEach(b=>b.onclick=()=>{cyCat=b.dataset.cat;document.querySelectorAll("[data-cat]").forEach(x=>x.classList.toggle("on",x.dataset.cat===cyCat));cyRenderGrid()});
  $("cySearch").oninput=e=>{cyQuery=e.target.value.trim().toLowerCase();$("cySearchClear").classList.toggle("hidden",!cyQuery);cyRenderGrid()};
  $("cySearchClear").onclick=()=>{$("cySearch").value="";cyQuery="";$("cySearchClear").classList.add("hidden");cyRenderGrid();$("cySearch").focus()};
  cyRenderGrid();
}
function cyRenderGrid(){
  const favs=cyStore("cyFavs"),recent=cyStore("cyRecent");
  let list=CY_TOOLS.filter(t=>{
    const catOk=cyCat==="All"||(cyCat==="Favourites"?favs.includes(t[0]):t[4]===cyCat);
    const qOk=!cyQuery||(t[1]+" "+t[2]+" "+t[4]+" "+(t[7]||"")).toLowerCase().includes(cyQuery);
    return catOk&&qOk});
  list.sort((a,b)=>((favs.includes(b[0])-favs.includes(a[0]))||(recent.indexOf(a[0])<0?99:recent.indexOf(a[0]))-(recent.indexOf(b[0])<0?99:recent.indexOf(b[0]))));
  $("cyGrid").innerHTML=list.map(t=>
    '<div class="cy-tile" role="button" tabindex="0" data-cy="'+t[0]+'" style="--g1:'+t[5]+';--g2:'+t[6]+'"><span class="ci">'+cyIcon(t[3])+'</span><span><b>'+esc(t[1])+'</b><small>'+esc(t[2])+'</small><span class="cy-catlab">'+esc(t[4])+'</span></span><button class="cy-fav'+(favs.includes(t[0])?" on":"")+'" data-fav="'+t[0]+'" title="Favourite" aria-label="Favourite"><svg class="vi"><use href="#i-star"/></svg></button></div>').join("");
  $("cyNoResult").classList.toggle("hidden",!!list.length);
  document.querySelectorAll("[data-cy]").forEach(b=>{
    b.onclick=e=>{if(e.target.closest("[data-fav]"))return;cyOpen(b.dataset.cy)};
    b.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();cyOpen(b.dataset.cy)}}});
  document.querySelectorAll("[data-fav]").forEach(b=>b.onclick=e=>{e.stopPropagation();let f=cyStore("cyFavs");f=f.includes(b.dataset.fav)?f.filter(x=>x!==b.dataset.fav):[b.dataset.fav,...f];cyStore("cyFavs",f);cyRenderGrid()});
}
function cyHome(){cyTool=null;$("cyWork").classList.add("hidden");$("cyWifi").classList.add("hidden");$("cyHome").classList.remove("hidden");if(cyPoll){clearInterval(cyPoll);cyPoll=null}cyRenderGrid();window.scrollTo({top:0})}
function cyFileBox(key,label,multiple,hint){
  return '<div class="cy-files" data-dropkey="'+key+'" data-dropmulti="'+(multiple?1:0)+'"><div class="row" style="justify-content:space-between"><b>'+esc(label)+'</b>'+
    '<button class="btn sm" data-pick="'+key+'" data-multi="'+(multiple?1:0)+'">Choose file'+(multiple?"(s)":"")+'</button></div>'+
    '<p class="cy-drop-hint">'+cyIcon("down")+'Drag &amp; drop file'+(multiple?"s":"")+' here — or Choose</p>'+(hint?'<p class="hint">'+esc(hint)+'</p>':"")+'<div id="cyFiles_'+key+'"><p class="hint">No file chosen yet.</p></div></div>';
}
function cyRenderFiles(key){
  const el=$("cyFiles_"+key);if(!el)return;
  const list=cyFiles[key]||[];
  el.innerHTML=list.length?list.map((f,i)=>'<div class="fn"><span>'+(i+1)+'. '+esc(f.name)+'</span><small>'+Math.max(1,Math.round(f.size/1024))+' KB '
      +'<a href="#" data-prev="'+key+':'+i+'">Preview</a> · <a href="#" data-fopen="'+key+':'+i+'">Open</a>'
      +(list.length>1?' · <a href="#" data-up="'+key+':'+i+'">↑</a> <a href="#" data-down="'+key+':'+i+'">↓</a>':"")
      +' · <a href="#" data-rm="'+key+':'+i+'">remove</a></small></div>').join("")
      +'<p class="hint">Order matters for Merge / Print — use ↑ ↓ to change it. <a href="#" data-clearfiles="'+key+'">Clear all files</a></p>'
    :'<p class="hint">No file chosen yet.</p>';
  el.querySelectorAll("[data-rm]").forEach(a=>a.onclick=e=>{e.preventDefault();const p=a.dataset.rm.split(":");cyFiles[p[0]].splice(+p[1],1);cyRenderFiles(p[0])});
  el.querySelectorAll("[data-clearfiles]").forEach(a=>a.onclick=e=>{e.preventDefault();cyFiles[a.dataset.clearfiles]=[];cyRenderFiles(a.dataset.clearfiles)});
  el.querySelectorAll("[data-prev]").forEach(a=>a.onclick=e=>{e.preventDefault();const p=a.dataset.prev.split(":");cyPreviewFile(cyFiles[p[0]][+p[1]].path)});
  el.querySelectorAll("[data-fopen]").forEach(a=>a.onclick=e=>{e.preventDefault();const p=a.dataset.fopen.split(":");if(A())A().cyber_open(cyFiles[p[0]][+p[1]].path)});
  el.querySelectorAll("[data-up],[data-down]").forEach(a=>a.onclick=e=>{e.preventDefault();const v=a.dataset.up||a.dataset.down,p=v.split(":"),l=cyFiles[p[0]],i=+p[1],j=a.dataset.up?i-1:i+1;
    if(j<0||j>=l.length)return;[l[i],l[j]]=[l[j],l[i]];cyRenderFiles(p[0])});
}
async function cyPick(key,multi){
  if(!A()||!A().cyber_pick)return;
  cyProgress(true);const r=await A().cyber_pick(!!multi);cyProgress(false);
  if(r&&r.files&&r.files.length){cyFiles[key]=(multi?(cyFiles[key]||[]):[]).concat(r.files);cyRenderFiles(key);cyAfterPick(key)}
}
function cyF(id,label,inner,hint){return '<label class="cy-f">'+esc(label)+(hint?'<small>'+esc(hint)+'</small>':"")+inner+'</label>'}
function cySel(id,opts,val){return '<select id="'+id+'">'+opts.map(o=>'<option value="'+o[0]+'"'+(String(o[0])===String(val)?" selected":"")+'>'+esc(o[1])+'</option>').join("")+'</select>'}
function cyNum(id,val,min,max){return '<input type="number" id="'+id+'" value="'+val+'" min="'+(min||0)+'" max="'+(max||99999)+'">'}
function cyTxt(id,val,ph){return '<input type="text" id="'+id+'" value="'+esc(val||"")+'" placeholder="'+esc(ph||"")+'">'}
function cyChk(id,label,on){return '<label class="cy-check"><input type="checkbox" id="'+id+'"'+(on?" checked":"")+'> '+esc(label)+'</label>'}
const cyVal=id=>{const e=$(id);return e?e.value:""};
const cyChecked=id=>{const e=$(id);return !!(e&&e.checked)};
const cyPaths=key=>(cyFiles[key]||[]).map(f=>f.path);
function cyPrinterOptions(sel){
  if(!(S&&S.printers&&S.printers.length)&&typeof refresh==="function")refresh().then(()=>{if(sel.isConnected)cyPrinterOptions(sel)});
  const list=(S&&S.printers)||[];
  sel.innerHTML=list.length?list.map(p=>'<option value="'+esc(p.name)+'">'+esc(p.name)+(p.state?" — "+esc(p.state):"")+'</option>').join("")
    :'<option value="">No printer found</option>';
  const role=S&&S.roles&&(S.roles.color||S.roles.bw);
  if(role)sel.value=role;
}
function cyOpen(tool){
  let recent=cyStore("cyRecent");recent=[tool,...recent.filter(x=>x!==tool)].slice(0,8);cyStore("cyRecent",recent);
  if(tool==="wifi"){cyTool="wifi";wifiSig="";custSig="";custReqSig="";$("cyHome").classList.add("hidden");$("cyWork").classList.add("hidden");$("cyWifi").classList.remove("hidden");wifiPoll();window.scrollTo({top:0});return}
  cyTool=tool;cyFiles={};cyEdits=[];cyBoxes=[];cyWords=null;cyOutputs=[];cyTpl=1;
  const t=CY_TOOLS.find(x=>x[0]===tool);
  $("cyHome").classList.add("hidden");$("cyWifi").classList.add("hidden");$("cyWork").classList.remove("hidden");
  $("cyIcon").innerHTML=cyIcon(t[3]);$("cyIcon").style.background="";$("cyIcon").style.color="";
  $("cyTitle").textContent=t[1];$("cyDesc").textContent=t[2]+" · Works offline on this PC.";
  $("cyOutputs").innerHTML="";$("cyPrintRow").classList.add("hidden");
  $("cyStageWrap").classList.add("hidden");$("cyOverlay").innerHTML="";cySay("");
  cyForm(tool);
  window.scrollTo({top:0});$("cyWork").scrollIntoView({block:"start"});
}
$("cyBack").onclick=cyHome;
$("cyWifiBack").onclick=cyHome;
async function cyPreviewFile(path){
  if(!path){cySay("Choose a file first, then press Preview.");return}
  if(!A()||!A().cyber_preview){cySay("Preview is not available in this build.");return}
  cySay("Making preview…");cyProgress(true);
  const r=await A().cyber_preview(path,cyVal("cyPw"));cyProgress(false);
  if(r&&r.ok){$("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");$("cyOverlay").innerHTML="";cySay(r.msg||"Preview");
    $("cyStageWrap").scrollIntoView({behavior:"smooth",block:"center"})}
  else cySay((r&&r.msg)||"Preview failed.");
}
function cyFirstFile(){for(const k of ["files","photo","sign","form","photo2","extra"]){const l=cyFiles[k]||[];if(l.length)return l[0].path}return ""}
function cyActions(buttons){
  const noPrev=["scan","record","qr","resume","bill","visiting","pdfeditor","screenshot","photoprint","photosign"];
  if(!noPrev.includes(cyTool))buttons=buttons.concat([{label:"Preview",fn:()=>cyPreviewFile(cyFirstFile())}]);
  buttons=buttons.concat([{label:"Clear / Reset",fn:()=>{if(cyTool)cyOpen(cyTool)}}]);
  $("cyActions").innerHTML=buttons.map((b,i)=>'<button class="btn '+(b.cls||"")+'" id="cyAct'+i+'">'+esc(b.label)+'</button>').join("");
  buttons.forEach((b,i)=>$("cyAct"+i).onclick=b.fn);
}
async function cyRun(tool,opts){
  if(!A()||!A().cyber_start)return;
  cySay("Working…");$("cyProgWrap").classList.remove("hidden");$("cyProg").style.width="4%";
  $("cyOutputs").innerHTML="";$("cyPrintRow").classList.add("hidden");
  const r=await A().cyber_start(tool,opts);
  if(!r||!r.ok){cySay((r&&r.msg)||"Could not start.");$("cyProgWrap").classList.add("hidden");return}
  cyJob=r.job;
  if(cyPoll)clearInterval(cyPoll);
  cyPoll=setInterval(cyPollJob,650);cyPollJob();
}
async function cyPollJob(){
  if(!cyJob||!A())return;
  let j;try{j=await A().cyber_job(cyJob)}catch(e){return}
  if(!j)return;
  $("cyProg").classList.remove("cy-indet");$("cyProg").style.width=Math.max(4,j.pct||0)+"%";
  if(j.state==="running"){cySay(j.msg||"Working…");return}
  clearInterval(cyPoll);cyPoll=null;
  $("cyProgWrap").classList.add("hidden");
  cySay(j.msg||"");
  if(j.detail){const d=document.createElement("p");d.className="hint";d.textContent=j.detail;$("cyMsg").appendChild(d)}
  if(j.preview){$("cyPreview").src=j.preview;$("cyStageWrap").classList.remove("hidden");$("cyOverlay").innerHTML=""}
  cyOutputs=j.outputs||[];
  cyRenderOutputs();
  if(cyOutputs.length){$("cyPrintRow").classList.remove("hidden");cyPrinterOptions($("cyPrinter"))}
  if(j.state==="done")toast("Cyber Tools: done",true);
}
function cyRenderOutputs(){
  if(!cyOutputs.length){$("cyOutputs").innerHTML="";return}
  const folder=cyOutputs[0].path.replace(/\\[^\\]*$/,"");
  $("cyOutputs").innerHTML=
    '<div class="cy-row" style="margin-top:14px"><b>Result — saved in '+esc(folder)+'</b><span class="sp" style="flex:1"></span>'+
    (cyOutputs.length>1?'<button class="btn sm pri" id="cySaveAll">⬇ Download all…</button>':"")+
    '<button class="btn sm" id="cyOutFolder">Open folder</button></div>'+
    cyOutputs.map((o,i)=>
    '<div class="cy-out"><b>'+esc(o.name)+'</b><small>'+Math.max(1,Math.round(o.size/1024))+' KB</small><span class="sp"></span>'+
    '<button class="btn sm" data-preview="'+i+'">Preview</button>'+
    '<button class="btn sm" data-open="'+i+'">Open</button>'+
    '<button class="btn sm pri" data-save="'+i+'">⬇ Download / Save as…</button>'+
    '<button class="btn sm" data-print="'+i+'">Print</button></div>').join("");
  if(cyOutputs.some(o=>/\.(pdf|jpe?g|png|webp)$/i.test(o.name))){
    const chain=document.createElement("div");chain.className="cy-chain";
    chain.innerHTML="<b>Use this result in next tool (no re-upload):</b>"+CY_CHAIN.filter(c=>c[0]!==cyTool).map(c=>'<button class="btn sm" data-chain="'+c[0]+'">'+c[1]+" →</button>").join("");
    $("cyOutputs").appendChild(chain);
    chain.querySelectorAll("[data-chain]").forEach(b=>b.onclick=()=>cyChainTo(b.dataset.chain));
  }
  $("cyOutputs").querySelectorAll("[data-preview]").forEach(b=>b.onclick=()=>cyPreviewFile(cyOutputs[+b.dataset.preview].path));
  $("cyOutputs").querySelectorAll("[data-open]").forEach(b=>b.onclick=async()=>{
    const o=cyOutputs[+b.dataset.open];if(A()&&A().cyber_open)await A().cyber_open(o.path)});
  $("cyOutputs").querySelectorAll("[data-save]").forEach(b=>b.onclick=async()=>{
    const o=cyOutputs[+b.dataset.save];if(!A()||!A().cyber_save_as)return;
    const r=await A().cyber_save_as(o.path);cySay((r&&r.msg)||"");if(r&&r.ok)toast("Saved",true)});
  $("cyOutputs").querySelectorAll("[data-print]").forEach(b=>b.onclick=async()=>{
    const o=cyOutputs[+b.dataset.print];if(!A())return;
    cySay("Printing "+o.name+"…");
    const r=await A().cyber_print(o.path,$("cyPrinter").value,$("cyColour").value==="1",$("cyDuplex").value==="1",+$("cyCopies").value||1);
    cySay((r&&r.msg)||"Sent to printer.")});
  const sa=$("cySaveAll");if(sa)sa.onclick=async()=>{
    if(!A()||!A().cyber_save_all)return;
    const r=await A().cyber_save_all(cyOutputs.map(o=>o.path));cySay((r&&r.msg)||"");if(r&&r.ok)toast("Saved",true)};
  $("cyOutFolder").onclick=async()=>{if(A())await A().cyber_open_folder(cyOutputs[0].path)};
}
$("cyNextBtn").onclick=()=>{$("cyPrintRow").scrollIntoView({behavior:"smooth",block:"center"});
  setTimeout(()=>$("cyPrintBtn").focus(),350)};
$("cyPrintBtn").onclick=async()=>{
  const o=cyOutputs.find(x=>/\.pdf$/i.test(x.name))||cyOutputs[0];
  if(!o||!A())return;
  cySay("Printing "+o.name+"…");cyProgress(true);
  const r=await A().cyber_print(o.path,$("cyPrinter").value,$("cyColour").value==="1",$("cyDuplex").value==="1",+$("cyCopies").value||1);
  cyProgress(false);cySay((r&&r.msg)||"Sent to printer.");
};
$("cyOpenBtn").onclick=async()=>{if(cyOutputs[0]&&A())await A().cyber_open_folder(cyOutputs[0].path)};
$("cyCancelBtn").onclick=async()=>{if(cyJob&&A()&&A().cyber_cancel){await A().cyber_cancel(cyJob);cySay("Cancelling…")}};

async function cyFindScanners(){
  if(!$("cyScanner")||!A()||!A().cyber_scanners)return;
  cySay("Searching for scanners…");cyProgress(true);
  try{const r=await A().cyber_scanners();cyProgress(false);
    if(r&&r.ok&&r.scanners&&r.scanners.length){$("cyScanner").innerHTML=r.scanners.map(s=>'<option value="'+s.index+'">'+esc(s.name)+'</option>').join("");cySay(r.scanners.length+" scanner(s) found — put the paper in and press Scan page.")}
    else cySay((r&&r.msg)||"No scanner found. Turn the printer/scanner ON, check its USB/Wi-Fi, then press Find scanners again.")}
  catch(e){cyProgress(false);cySay("Scanner search failed: "+e.message)}
}
function cyAdjustBox(prefix,label){
  const p=prefix||"";
  return '<div class="cy-files"><b>'+esc(label||"Rotate / Crop")+'</b>'+
    '<div class="cy-row" style="margin-top:10px">'+
    cyF(p+"cyRotate","Rotate",cySel(p+"cyRotate",[[0,"No turn"],[90,"90° right"],[180,"180°"],[270,"90° left"]],0))+
    cyF(p+"cyStraighten","Straighten (degrees)",'<input type="range" id="'+p+'cyStraighten" min="-10" max="10" step="0.5" value="0">')+
    cyF(p+"cyZoom","Crop zoom",'<input type="range" id="'+p+'cyZoom" min="100" max="200" step="5" value="100">')+
    cyF(p+"cyMoveX","Move left / right",'<input type="range" id="'+p+'cyMoveX" min="-50" max="50" step="5" value="0">')+
    cyF(p+"cyMoveY","Move up / down",'<input type="range" id="'+p+'cyMoveY" min="-50" max="50" step="5" value="0">')+
    '</div><p class="hint">Zoom crops closer (face bigger). Press Preview photo to check before making the sheet.</p></div>';
}
function cyAdjustOpts(prefix){
  const p=prefix||"",o={};
  o[p+"rotate"]=+cyVal(p+"cyRotate")||0;
  o[p+"straighten"]=+cyVal(p+"cyStraighten")||0;
  o[p+"zoom"]=+cyVal(p+"cyZoom")||100;
  o[p+"move_x"]=+cyVal(p+"cyMoveX")||0;
  o[p+"move_y"]=+cyVal(p+"cyMoveY")||0;
  return o;
}
async function cyPhotoPreview(key,prefix){
  const path=cyPaths(key)[0];
  if(!path){cySay("Choose the photo first.");return}
  if(!A()||!A().cyber_photo_preview)return;
  const r=await A().cyber_photo_preview(path,cyAdjustOpts(prefix));
  if(r&&r.ok){$("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");$("cyOverlay").innerHTML="";cySay("Preview with rotate/crop — adjust and preview again, or make the sheet.")}
  else cySay((r&&r.msg)||"Preview failed.");
}

/* v2.86 Stirling-style: drag & drop into any file box + send result to next tool */
function cyBindDrops(){
  document.querySelectorAll("[data-dropkey]").forEach(box=>{
    if(box.dataset.dropBound)return;box.dataset.dropBound="1";
    ["dragenter","dragover"].forEach(ev=>box.addEventListener(ev,e=>{e.preventDefault();e.stopPropagation();box.classList.add("cy-over")}));
    ["dragleave","drop"].forEach(ev=>box.addEventListener(ev,e=>{e.preventDefault();e.stopPropagation();box.classList.remove("cy-over")}));
    box.addEventListener("drop",async e=>{
      const key=box.dataset.dropkey,multi=box.dataset.dropmulti==="1";
      const files=[...(e.dataTransfer?e.dataTransfer.files:[])];
      if(!files.length)return;
      if(!A()||!A().cyber_drop){cySay("Drag & drop is not available in this build — use Choose file(s).");return}
      cySay("Adding dropped file(s)…");cyProgress(true);
      const added=[];
      for(const f of (multi?files:files.slice(0,1))){
        if(f.size>60*1024*1024){cySay(f.name+" is over 60 MB — use Choose file(s) for big files.");continue}
        const b64=await new Promise(res=>{const r=new FileReader();r.onload=()=>res(String(r.result).split(",")[1]||"");r.onerror=()=>res("");r.readAsDataURL(f)});
        const r=await A().cyber_drop(f.name,b64);
        if(r&&r.ok&&r.file)added.push(r.file);else cySay((r&&r.msg)||"Drop failed.");
      }
      cyProgress(false);
      if(added.length){cyFiles[key]=(multi?(cyFiles[key]||[]):[]).concat(added);cyRenderFiles(key);cyAfterPick(key);
        cySay(added.length+" file(s) added — check Preview, then run the tool.")}
    });
  });
}
const CY_CHAIN=[["compress","Compress"],["merge","Merge"],["pdfsplit","Split"],["pdfrotate","Rotate"],["convert","Convert"],["watermark","Watermark"],["pdflock","Lock / Unlock"],["portalpdf","Portal PDF"],["miniprint","Mini Print"],["print","Print"]];
function cyChainTo(tool){
  const outs=cyOutputs.filter(o=>/\.(pdf|jpe?g|png|webp)$/i.test(o.name));
  if(!outs.length)return;
  cyOpen(tool);
  cyFiles["files"]=outs.map(o=>({path:o.path,name:o.name,size:o.size}));
  cyRenderFiles("files");cyAfterPick("files");
  cySay("Result file carried here — no need to choose it again. Check Preview, set options, run.");
}
function cyForm(tool){
  const F=$("cyForm");let h="";
  const run=(label,optsFn)=>cyActions([{label:label,cls:"pri",fn:()=>cyRun(tool,optsFn())}]);
  if(tool==="print"){
    h=cyFileBox("files","Files to print",true,"PDF, photo, Word, Excel — many at once is fine.")
      +'<div class="cy-row">'+cyF("cyPPrinter","Printer",'<select id="cyPPrinter"></select>')
      +cyF("cyPColour","Colour",cySel("cyPColour",[[1,"Colour"],[0,"B&W"]],1))
      +cyF("cyPDuplex","Sides",cySel("cyPDuplex",[[0,"One side"],[1,"Both sides"]],0))
      +cyF("cyPCopies","Copies",cyNum("cyPCopies",1,1,99))
      +cyF("cyPPages","Pages (PDF only)",cyTxt("cyPPages","","All — or 1-3,5"))+'</div>'
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">');
    F.innerHTML=h;cyPrinterOptions($("cyPPrinter"));
    run("Print now",()=>({files:cyPaths("files"),printer:cyVal("cyPPrinter"),colour:cyVal("cyPColour")==="1",
      duplex:cyVal("cyPDuplex")==="1",copies:+cyVal("cyPCopies")||1,pages:cyVal("cyPPages"),password:cyVal("cyPw")}));
  }
  else if(tool==="scan"){
    h='<div class="cy-row">'+cyF("cyScanner","Scanner",'<select id="cyScanner"><option value="0">First scanner found</option></select>')
      +cyF("cyDpi","Quality",cySel("cyDpi",[[200,"200 dpi — fast"],[300,"300 dpi — best"],[150,"150 dpi — small file"]],300))
      +cyF("cyIntent","Type",cySel("cyIntent",[[1,"Colour"],[2,"Grey"],[4,"Black & white"]],1))
      +cyF("cySource","Paper from",cySel("cySource",[["flatbed","Flatbed (glass)"],["feeder","Feeder (ADF)"],["duplex","Feeder both sides"]],"flatbed"))+'</div>'
      +'<div id="cyScanList"><p class="hint">No pages scanned yet. Put the paper on the scanner and press Scan page.</p></div>'
      +cyF("cyScanName","File name",cyTxt("cyScanName","scanned"));
    F.innerHTML=h;cyScanPages=[];setTimeout(()=>cyFindScanners(),50); /* V2.61 auto-find, no manual press needed */
    cyActions([
      {label:"Find scanners",fn:()=>cyFindScanners()},
      {label:"Scan page",cls:"pri",fn:async()=>{cySay("Scanning… keep the lid closed.");cyProgress(true);
        const r=await A().cyber_scan_page({index:+cyVal("cyScanner")||0,dpi:+cyVal("cyDpi")||300,intent:+cyVal("cyIntent")||1,source:cyVal("cySource")});
        cyProgress(false);if(r&&r.ok){cyScanPages.push(r);cyRenderScan();$("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");cySay("Page "+cyScanPages.length+" scanned. Scan more, make the PDF, or Save as JPEG.")}
        else cySay((r&&r.msg)||"Scan failed — check paper and scanner.")}},
      {label:"Make PDF of scanned pages",cls:"go",fn:()=>cyRun("scan",{files:cyScanPages.map(p=>p.path),name:cyVal("cyScanName")})},
      {label:"Save as JPEG",cls:"pri",fn:()=>cyRun("scan",{files:cyScanPages.map(p=>p.path),name:cyVal("cyScanName"),format:"jpeg"})},
      {label:"Clear pages",fn:()=>{cyScanPages=[];cyRenderScan();$("cyStageWrap").classList.add("hidden");cySay("Scanned pages cleared.")}}]);
  }
  else if(tool==="pvc"||tool==="autoid"||tool==="autocrop"){
    h=cyFileBox("files","Card / document file(s)",true,
      tool==="autocrop"?"Photo or PDF — front and back are found and straightened automatically."
      :"Aadhaar / PAN / voter — one file with front+back, or two files. Edges are found automatically.")
      +(tool!=="autocrop"?'<div class="cy-row">'+cyF("cyCardType","Card type (same as website)",
        '<select id="cyCardType"><option value="auto">Auto — find front / back</option>'
        +'<option value="aadhaar">Aadhaar Card</option><option value="ration">Ration Card</option>'
        +'<option value="pan">PAN / Others</option><option value="voter">Voter Card</option>'
        +'<option value="ayushman">Ayushman (2-page PDF)</option><option value="abha">ABHA Card</option>'
        +'<option value="eshram">e-Shram Card</option><option value="abc">ABC / APAAR (front only)</option></select>',
        "Pick the card type for exact website front/back crop")
        +(tool==="autoid"?cyF("cySheet","Sheet",'<select id="cySheet"><option value="a4">A4 — front + back side by side</option><option value="46">4×6 photo paper</option></select>'):"")
        +'</div>':"")
      +(tool==="autoid"?cyChk("cySmall","Also add small copies below (70% size)",false):"")
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw" placeholder="Only for locked PDFs">');
    F.innerHTML=h;
    run(tool==="pvc"?"Make PVC card":tool==="autoid"?"Make ID sheet":"Clean & make PDF",
      ()=>({files:cyPaths("files"),small:cyChecked("cySmall"),password:cyVal("cyPw"),
            cardtype:cyVal("cyCardType"),sheet:cyVal("cySheet")}));
  }
  else if(tool==="esign"){
    h=cyFileBox("files","Signed PDF",false,"e-Aadhaar, signed agreement — the original file is never changed.");
    F.innerHTML=h;run("Verify signature",()=>({files:cyPaths("files")}));
  }
  else if(tool==="portalpdf"||tool==="merge"){
    h=cyFileBox("files","Files (photo / PDF / Word / Excel)",true,"Any mix — they become one PDF in this order.")
      +(tool==="portalpdf"?'<div class="cy-row">'+cyF("cyTarget","Size limit (KB)",cyNum("cyTarget",500,50,10000),"500 KB fits most government portals")+'</div>':"")
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">');
    F.innerHTML=h;
    run(tool==="portalpdf"?"Make one small PDF":"Merge into one PDF",
      ()=>({files:cyPaths("files"),target_kb:+cyVal("cyTarget")||500,password:cyVal("cyPw")}));
  }
  else if(tool==="compress"){
    h=cyFileBox("files","PDF or photo",false)
      +'<div class="cy-row">'+cyF("cyTarget","Make it under (KB)",cyNum("cyTarget",200,10,10000))+'</div>'
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">');
    F.innerHTML=h;run("Compress",()=>({files:cyPaths("files"),target_kb:+cyVal("cyTarget")||200,password:cyVal("cyPw")}));
  }
  else if(tool==="convert"){
    h=cyFileBox("files","File to convert",false,"PDF, photo, Word (.docx), Excel (.xlsx), text. Old .doc/.xls need LibreOffice on this PC.")
      +'<div class="cy-row">'+cyF("cyTo","Convert to",cySel("cyTo",[["pdf","PDF"],["jpg","JPG photo"],["png","PNG photo"],["docx","Word (.docx)"],["xlsx","Excel (.xlsx)"],["txt","Text (.txt)"]],"pdf"))+'</div>'
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">');
    F.innerHTML=h;run("Convert",()=>({files:cyPaths("files"),to:cyVal("cyTo"),password:cyVal("cyPw")}));
  }
  else if(tool==="miniprint"){
    h=cyFileBox("files","Files",true)
      +'<div class="cy-row">'+cyF("cyPer","Pages on one A4 sheet",cySel("cyPer",[[2,"2"],[4,"4"],[6,"6"],[8,"8"],[9,"9"],[12,"12"],[16,"16"]],4))+'</div>'
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">');
    F.innerHTML=h;run("Make mini-print PDF",()=>({files:cyPaths("files"),per:+cyVal("cyPer")||4,password:cyVal("cyPw")}));
  }
  else if(tool==="pdfeditor"){
    h=cyFileBox("files","PDF to correct",false,"Then click the wrong word in the preview below.")
      +'<div class="cy-row">'+cyF("cyPage","Page",cyNum("cyPage",1,1,9999))
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">')+'</div>'
      +'<div id="cyEditBox"></div>';
    F.innerHTML=h;
    cyActions([
      {label:"← Previous page",fn:()=>{const e=$("cyPage");e.value=Math.max(1,(+e.value||1)-1);cyPdfShow()}},
      {label:"Show page & words",cls:"pri",fn:cyPdfShow},
      {label:"Next page →",fn:()=>{const e=$("cyPage");e.value=(+e.value||1)+1;cyPdfShow()}},
      {label:"Clear corrections",fn:()=>{cyEdits=[];$("cyEditBox").innerHTML="";cySay("Corrections cleared — click a word to start again.")}},
      {label:"Apply corrections & Save",cls:"go",fn:()=>cyRun("pdfeditor",{files:cyPaths("files"),edits:cyEdits,password:cyVal("cyPw")})}]);
  }
  else if(tool==="screenshot"){
    h=cyFileBox("files","Picture / screenshot",false,"Drag a box over the words to change, or press Find text (English).")
      +'<div id="cyEditBox"></div>';
    F.innerHTML=h;
    cyActions([
      {label:"Show picture",cls:"pri",fn:cyShotShow},
      {label:"Find text (OCR)",fn:cyShotOcr},
      {label:"Apply changes",cls:"go",fn:()=>cyRun("screenshot",{files:cyPaths("files"),boxes:cyBoxes})}]);
  }
  else if(tool==="photoprint"){
    h='<div class="cy-row">'+cyF("cyMode","Photo type",cySel("cyMode",[["single","Single photo"],["joint","Joint photo — two people together"]],"single"))+'</div>'
      +cyFileBox("files","Photo",false,"Background is removed automatically and the face is framed — same as the website passport maker.")
      +'<div id="cyJointBox" class="hidden">'+cyFileBox("photo2","Second person photo",false,"Joint photo: both people side by side in one passport photo.")
      +cyAdjustBox("p2_","Rotate / Crop — second person")+'</div>'
      +cyAdjustBox("","Rotate / Crop — photo")
      +'<div class="cy-row">'+cyF("cySize","Photo size",cySel("cySize",[["35x45","35×45 mm (passport)"],["30x35","3×3.5 cm"],["25x35","25×35 mm"],["2x2","2×2 inch"],["4x6","4×6 full photo"]],"35x45"))
      +cyF("cyCount","How many photos",cyNum("cyCount",8,1,60))
      +cyF("cyBg","Background",cySel("cyBg",[["white","White"],["blue","Light blue"],["none","Keep original"]],"white"))
      +cyF("cySheet","Sheet",cySel("cySheet",[["4x6","4×6 photo paper"],["a4","A4 paper"]],"4x6"))+'</div>';
    F.innerHTML=h;
    $("cyMode").onchange=()=>$("cyJointBox").classList.toggle("hidden",cyVal("cyMode")!=="joint");
    cyActions([
      {label:"Preview photo",fn:()=>cyPhotoPreview("files","")},
      {label:"Make photo sheet",cls:"pri",fn:()=>cyRun("photoprint",Object.assign(
        {files:cyPaths("files"),photo2:cyPaths("photo2"),mode:cyVal("cyMode"),
         size:cyVal("cySize"),count:+cyVal("cyCount")||8,bg:cyVal("cyBg"),sheet:cyVal("cySheet")},
        cyAdjustOpts(""),cyAdjustOpts("p2_")))}]);
  }
  else if(tool==="photosign"){
    h=cyFileBox("files","Photo or signature",false)
      +'<div class="cy-row">'+cyF("cyKind","This is a",cySel("cyKind",[["photo","Photo"],["sign","Signature"]],"photo"))
      +cyF("cyPreset","Ready size",cySel("cyPreset",[["custom","Custom below"],["panphoto","PAN photo 197×276 · 20 KB"],["pansign","PAN sign 354×157 · 10 KB"],["passport","Passport 413×531 · 50 KB"],["sign140","Signature 1654×709 · 50 KB"]],"custom"))
      +cyF("cyW","Width (pixel)",cyNum("cyW",413,20,4000))
      +cyF("cyH","Height (pixel)",cyNum("cyH",531,20,4000))
      +cyF("cyKb","Size (KB)",cyNum("cyKb",20,5,2000))+'</div>'
      +cyChk("cyExact","Exact KB (portal checks pass first try)",true)
      +cyChk("cyWhite","White background (AI removal for photo)",true)
      +cyAdjustBox("","Rotate / Crop");
    F.innerHTML=h;
    $("cyPreset").onchange=()=>{const p={panphoto:["photo",197,276,20],pansign:["sign",354,157,10],
      passport:["photo",413,531,50],sign140:["sign",1654,709,50]}[cyVal("cyPreset")];
      if(p){$("cyKind").value=p[0];$("cyW").value=p[1];$("cyH").value=p[2];$("cyKb").value=p[3]}};
    cyActions([
      {label:"Preview photo",fn:()=>cyPhotoPreview("files","")},
      {label:"Make exact size",cls:"pri",fn:()=>cyRun("photosign",Object.assign(
        {files:cyPaths("files"),kind:cyVal("cyKind"),w:+cyVal("cyW"),h:+cyVal("cyH"),
         target_kb:+cyVal("cyKb"),exact:cyChecked("cyExact"),white_bg:cyChecked("cyWhite")},
        cyAdjustOpts("")))}]);
  }
  else if(tool==="pan"){
    h='<div class="cy-row">'+cyF("cyPreset","Portal",cySel("cyPreset",[["protean","Protean / NSDL (photo 20 KB, sign 10 KB)"],["uti","UTIITSL (photo 30 KB, sign 60 KB)"]],"protean"))+'</div>'
      +cyFileBox("photo","Customer photo",false)+cyFileBox("sign","Signature photo",false)
      +cyChk("cySignRot","Signature photo is sideways — rotate it",false)
      +cyFileBox("form","PAN form PDF (optional)",false,"Photo and signature are placed on page 1 — move them with the sliders if needed.")
      +cyFileBox("extra","Extra pages (Aadhaar, marksheet…)",true)
      +'<div class="cy-row">'
      +cyF("cyPhotoX","Photo position X (mm from left)",'<input type="range" id="cyPhotoX" min="0" max="185" value="168">')
      +cyF("cyPhotoY","Photo position Y (mm from top)",'<input type="range" id="cyPhotoY" min="0" max="260" value="18">')
      +cyF("cySignX","Sign position X (mm)",'<input type="range" id="cySignX" min="0" max="165" value="150">')
      +cyF("cySignY","Sign position Y (mm)",'<input type="range" id="cySignY" min="0" max="277" value="58">')
      +cyF("cyTarget","Form PDF under (KB)",cyNum("cyTarget",300,100,5000))+'</div>';
    F.innerHTML=h;
    run("Make PAN photo, sign & form",()=>({preset:cyVal("cyPreset"),photo:cyPaths("photo"),sign:cyPaths("sign"),
      form:cyPaths("form"),extra:cyPaths("extra"),sign_rotate:cyChecked("cySignRot"),
      photo_x:+cyVal("cyPhotoX"),photo_y:+cyVal("cyPhotoY"),sign_x:+cyVal("cySignX"),sign_y:+cyVal("cySignY"),
      target_kb:+cyVal("cyTarget")||300}));
  }
  else if(tool==="qr"){
    h=cyF("cyText","Text / link / UPI ID",'<textarea id="cyText" rows="3" placeholder="https://rajeshshop.in  or  yourname@okbank"></textarea>')
      +'<div class="cy-row">'+cyF("cyFmt","File type",cySel("cyFmt",[["png","PNG"],["jpg","JPG"],["svg","SVG (for printing big)"]],"png"))
      +cyF("cyEcc","Strength",cySel("cyEcc",[["M","Normal"],["Q","Strong (scans when damaged)"]],"M"))+'</div>';
    F.innerHTML=h;run("Make QR code",()=>({text:cyVal("cyText"),format:cyVal("cyFmt"),ecc:cyVal("cyEcc")}));
  }
  else if(tool==="resume"){cyResumeForm()}
  else if(tool==="bill"){cyBillForm()}
  else if(tool==="pdfsplit"){
    h=cyFileBox("files","PDF to split",false)
      +'<div class="cy-row">'+cyF("cyPages","Pages (example 1,3,5-7 — blank = all)",cyTxt("cyPages","","1,3,5-7"))
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">')+'</div>'
      +cyChk("cyEach","One separate PDF for every page",false);
    F.innerHTML=h;run("Split PDF",()=>({files:cyPaths("files"),pages:cyVal("cyPages"),each:cyChecked("cyEach"),password:cyVal("cyPw")}));
  }
  else if(tool==="pdfrotate"){
    h=cyFileBox("files","PDF to rotate",false)
      +'<div class="cy-row">'+cyF("cyAngle","Turn",cySel("cyAngle",[[90,"90° right"],[180,"180° upside-down fix"],[270,"90° left"]],90))
      +cyF("cyPages","Pages (blank = all)",cyTxt("cyPages","","1,3,5-7"))
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">')+'</div>';
    F.innerHTML=h;run("Rotate PDF",()=>({files:cyPaths("files"),angle:+cyVal("cyAngle"),pages:cyVal("cyPages"),password:cyVal("cyPw")}));
  }
  else if(tool==="pdflock"){
    h=cyFileBox("files","PDF",false,"Unlock needs the PDF's present password. Lock makes a new password-protected copy.")
      +'<div class="cy-row">'+cyF("cyMode","Do what",cySel("cyMode",[["unlock","Unlock — remove password"],["lock","Lock — add password"]],"unlock"))
      +cyF("cyPw","Present password (if locked)",'<input type="password" id="cyPw">')
      +cyF("cyNewPw","New password (only for Lock)",'<input type="password" id="cyNewPw">')+'</div>';
    F.innerHTML=h;run("Lock / Unlock PDF",()=>({files:cyPaths("files"),mode:cyVal("cyMode"),password:cyVal("cyPw"),new_password:cyVal("cyNewPw")}));
  }
  else if(tool==="watermark"){
    h=cyFileBox("files","PDF",false)
      +'<div class="cy-row">'+cyF("cyText","Watermark text",cyTxt("cyText","COPY","COPY / rajeshshop.in / customer name"))
      +cyF("cyPw","PDF password (if locked)",'<input type="password" id="cyPw">')+'</div>';
    F.innerHTML=h;run("Add watermark",()=>({files:cyPaths("files"),text:cyVal("cyText"),password:cyVal("cyPw")}));
  }
  else if(tool==="joiner"){
    h=cyFileBox("photo","Photo",false)+cyFileBox("sign","Signature",false,"Photo on top, signature below — one JPG for form upload.");
    F.innerHTML=h;run("Join photo + signature",()=>({photo:cyPaths("photo"),sign:cyPaths("sign")}));
  }
  else if(tool==="visiting"){
    h='<div class="cy-row">'+cyF("cyName","Name",cyTxt("cyName","","Rajesh Das"))
      +cyF("cyShop","Shop / work",cyTxt("cyShop","Digital Seva Kendra","Digital Seva Kendra"))
      +cyF("cyPhone","Mobile",cyTxt("cyPhone","","8001005656"))+'</div>'
      +cyF("cyAddr","Address",cyTxt("cyAddr","","Madargachi, Karandighi, West Bengal 733215"));
    F.innerHTML=h;run("Make 10 visiting cards",()=>({name:cyVal("cyName"),shop:cyVal("cyShop"),phone:cyVal("cyPhone"),address:cyVal("cyAddr")}));
  }
  else if(tool==="record"){
    h='<p class="hint">Records the whole screen as a video file (no sound). Mark private areas below — they stay black in the video. '
      +'Short clips are best: about 25–60 MB per minute.</p>'
      +'<div class="cy-row">'+cyF("cyFps","Smoothness",cySel("cyFps",[[5,"5 fps — smallest file"],[10,"10 fps — normal"],[15,"15 fps — smooth"]],10))
      +cyF("cyWidth","Picture width",cySel("cyWidth",[[1280,"1280 — normal"],[1920,"1920 — sharp, big file"],[960,"960 — small file"]],1280))+'</div>'
      +'<div id="cyHideList"></div>'
      +'<button class="btn sm" id="cyHideAdd">+ Hide a private area</button>';
    F.innerHTML=h;cyHideAreas=[];
    $("cyHideAdd").onclick=()=>{cyHideAreas.push({x:70,y:0,w:30,h:12});cyRenderHide()};
    cyActions([
      {label:"● Start recording",cls:"pri",fn:async()=>{const r=await A().cyber_record_start({fps:+cyVal("cyFps"),width:+cyVal("cyWidth"),hide:cyHideAreas});cySay((r&&r.msg)||"")}},
      {label:"■ Stop & save",cls:"go",fn:async()=>{const r=await A().cyber_record_stop();cySay((r&&r.msg)||"");
        if(r&&r.outputs){cyOutputs=r.outputs;cyRenderOutputs();$("cyPrintRow").classList.remove("hidden");cyPrinterOptions($("cyPrinter"))}}}]);
  }
  F.querySelectorAll("[data-pick]").forEach(b=>b.onclick=()=>cyPick(b.dataset.pick,b.dataset.multi==="1"));cyBindDrops();
}
let cyHideAreas=[];
function cyRenderHide(){
  $("cyHideList").innerHTML=cyHideAreas.map((a,i)=>
    '<div class="cy-row"><b>Hidden area '+(i+1)+'</b>'
    +["x","y","w","h"].map(k=>cyF("cyHide"+i+k,k.toUpperCase()+" %",'<input type="number" id="cyHide'+i+k+'" value="'+a[k]+'" min="0" max="100" data-hide="'+i+':'+k+'">')).join("")
    +'<button class="btn sm red" data-hiderm="'+i+'">Remove</button></div>').join("");
  $("cyHideList").querySelectorAll("[data-hide]").forEach(inp=>inp.onchange=()=>{
    const p=inp.dataset.hide.split(":");cyHideAreas[+p[0]][p[1]]=+inp.value||0});
  $("cyHideList").querySelectorAll("[data-hiderm]").forEach(b=>b.onclick=()=>{cyHideAreas.splice(+b.dataset.hiderm,1);cyRenderHide()});
}
function cyRenderScan(){
  $("cyScanList").innerHTML=cyScanPages.length
    ?cyScanPages.map((p,i)=>'<div class="fn" style="display:flex;justify-content:space-between;padding:4px 0"><span>Page '+(i+1)+' — '+esc(p.name)+'</span><span><a href="#" data-scanprev="'+i+'">Preview</a> · <a href="#" data-scanup="'+i+'">↑</a> <a href="#" data-scandown="'+i+'">↓</a> · <a href="#" data-scanrm="'+i+'">remove</a></span></div>').join("")
    :'<p class="hint">No pages scanned yet.</p>';
  $("cyScanList").querySelectorAll("[data-scanprev]").forEach(a=>a.onclick=e=>{e.preventDefault();cyPreviewFile(cyScanPages[+a.dataset.scanprev].path)});
  $("cyScanList").querySelectorAll("[data-scanup],[data-scandown]").forEach(a=>a.onclick=e=>{e.preventDefault();const i=+(a.dataset.scanup??a.dataset.scandown),j=a.dataset.scanup!==undefined?i-1:i+1;
    if(j<0||j>=cyScanPages.length)return;[cyScanPages[i],cyScanPages[j]]=[cyScanPages[j],cyScanPages[i]];cyRenderScan()});
  $("cyScanList").querySelectorAll("[data-scanrm]").forEach(a=>a.onclick=e=>{e.preventDefault();cyScanPages.splice(+a.dataset.scanrm,1);cyRenderScan()});
}
function cyAfterPick(key){
  if(cyTool==="pdfeditor"&&key==="files")cyPdfShow();
  else if(cyTool==="screenshot"&&key==="files")cyShotShow();
  else if(!["photoprint","photosign"].includes(cyTool)){const l=cyFiles[key]||[];if(l.length)cyPreviewFile(l[l.length-1].path)}
}
async function cyPdfShow(){
  const path=cyPaths("files")[0];
  if(!path){cySay("Choose the PDF first.");return}
  cySay("Reading page…");
  const r=await A().cyber_pdf_words(path,(+cyVal("cyPage")||1)-1,cyVal("cyPw"));
  if(!r||!r.ok){cySay((r&&r.msg)||"Could not read this PDF.");return}
  cyWords=r;cyEdits=cyEdits.filter(e=>e.page!==r.page);
  $("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");
  cySay("Page "+(r.page+1)+" of "+r.pages+" — click the wrong word to correct it.");
  const ov=$("cyOverlay");ov.innerHTML="";
  const img=$("cyPreview");
  const draw=()=>{
    ov.innerHTML="";
    r.words.forEach(w=>{
      const b=document.createElement("button");b.className="cy-word";b.title=w.t;
      b.style.left=(w.x/r.w*100)+"%";b.style.top=(w.y/r.h*100)+"%";
      b.style.width=((w.x1-w.x)/r.w*100)+"%";b.style.height=((w.y1-w.y)/r.h*100)+"%";
      b.onclick=()=>{
        $("cyEditBox").innerHTML='<div class="cy-row">'+cyF("cyNewWord","Correct word (was: "+w.t+")",cyTxt("cyNewWord",w.t))
          +'<button class="btn pri" id="cyWordOk">Use this correction</button></div>';
        $("cyNewWord").focus();$("cyNewWord").select();
        $("cyWordOk").onclick=()=>{
          cyEdits.push({page:r.page,x:w.x,y:w.y,x1:w.x1,y1:w.y1,text:cyVal("cyNewWord")});
          b.classList.add("edited");$("cyEditBox").innerHTML="";
          cySay(cyEdits.length+" correction(s) ready — press Apply corrections.");
        };
      };
      ov.appendChild(b);
    });
  };
  if(img.complete)draw();else img.onload=draw;
}
async function cyShotShow(){
  const path=cyPaths("files")[0];
  if(!path){cySay("Choose the picture first.");return}
  const r=await A().cyber_image_preview(path);
  if(!r||!r.ok){cySay((r&&r.msg)||"Could not open this picture.");return}
  cyWords=r;$("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");
  cySay("Drag a box over the words to change.");
  cyShotDrag();
}
function cyShotDrag(){
  const ov=$("cyOverlay"),stage=$("cyStage");ov.innerHTML="";
  let start=null,boxEl=null;
  ov.onmousedown=e=>{
    const rect=stage.getBoundingClientRect();
    start={x:(e.clientX-rect.left)/rect.width,y:(e.clientY-rect.top)/rect.height};
    boxEl=document.createElement("div");boxEl.className="cy-box";ov.appendChild(boxEl);
  };
  ov.onmousemove=e=>{
    if(!start||!boxEl)return;
    const rect=stage.getBoundingClientRect();
    const x=(e.clientX-rect.left)/rect.width,y=(e.clientY-rect.top)/rect.height;
    boxEl.style.left=Math.min(start.x,x)*100+"%";boxEl.style.top=Math.min(start.y,y)*100+"%";
    boxEl.style.width=Math.abs(x-start.x)*100+"%";boxEl.style.height=Math.abs(y-start.y)*100+"%";
    boxEl._box={x:Math.min(start.x,x),y:Math.min(start.y,y),w:Math.abs(x-start.x),h:Math.abs(y-start.y)};
  };
  ov.onmouseup=()=>{
    if(!boxEl||!boxEl._box||boxEl._box.w<0.01){if(boxEl)boxEl.remove();start=null;return}
    const box=boxEl._box;start=null;
    $("cyEditBox").innerHTML='<div class="cy-row">'+cyF("cyNewText","New words (empty = hide only)",cyTxt("cyNewText",""))
      +'<button class="btn pri" id="cyBoxOk">Use this change</button></div>';
    $("cyNewText").focus();
    $("cyBoxOk").onclick=()=>{
      box.text=cyVal("cyNewText");cyBoxes.push(box);$("cyEditBox").innerHTML="";
      cySay(cyBoxes.length+" change(s) ready — drag more, or press Apply changes.");
    };
  };
}
async function cyShotOcr(){
  const path=cyPaths("files")[0];
  if(!path){cySay("Choose the picture first.");return}
  cySay("Finding text…");
  const r=await A().cyber_ocr(path);
  if(!r||!r.ok){cySay((r&&r.msg)||"Text finding is not available on this PC — drag a box instead.");return}
  cyWords=r;$("cyPreview").src=r.preview;$("cyStageWrap").classList.remove("hidden");
  const ov=$("cyOverlay");ov.innerHTML="";
  r.words.forEach(w=>{
    const b=document.createElement("button");b.className="cy-word";b.title=w.text;
    b.style.left=(w.x/r.w*100)+"%";b.style.top=(w.y/r.h*100)+"%";
    b.style.width=(w.w/r.w*100)+"%";b.style.height=(w.h/r.h*100)+"%";
    b.onclick=()=>{
      $("cyEditBox").innerHTML='<div class="cy-row">'+cyF("cyNewText","Correct word (was: "+w.text+")",cyTxt("cyNewText",w.text))
        +'<button class="btn pri" id="cyBoxOk">Use this correction</button></div>';
      $("cyNewText").focus();$("cyNewText").select();
      $("cyBoxOk").onclick=()=>{
        cyBoxes.push({x:w.x/r.w,y:w.y/r.h,w:w.w/r.w,h:w.h/r.h,text:cyVal("cyNewText")});
        b.classList.add("edited");$("cyEditBox").innerHTML="";
        cySay(cyBoxes.length+" change(s) ready — press Apply changes.");
      };
    };
    ov.appendChild(b);
  });
  cySay(r.words.length+" word(s) found — click one to correct it. (English text only.)");
}
const CY_ACCENT_CSS=["#EA580C","#0E7490","#15803D","#6D28D9","#1F2937"];
function cyTplPicker(){
  return '<b style="display:block;margin-bottom:8px">Design (10)</b><div class="cy-tpl">'
    +Array.from({length:10},(_,i)=>'<button data-tpl="'+(i+1)+'" class="'+(cyTpl===i+1?"on":"")+
      '" style="background:'+CY_ACCENT_CSS[i%5]+'">'+(i+1)+'</button>').join("")+'</div>';
}
function cyTplWire(refresh){
  document.querySelectorAll("[data-tpl]").forEach(b=>b.onclick=()=>{
    cyTpl=+b.dataset.tpl;
    document.querySelectorAll("[data-tpl]").forEach(x=>x.classList.toggle("on",+x.dataset.tpl===cyTpl));
    if(refresh)refresh();
  });
}
function cyResumeForm(){
  const F=$("cyForm");
  F.innerHTML='<div class="cy-row">'+cyF("cyFindMobile","Find old resume by mobile",cyTxt("cyFindMobile","","10-digit mobile"))
    +'<button class="btn" id="cyFindBtn">Find</button></div>'
    +cyTplPicker()
    +'<div class="cy-row">'+cyF("rName","Full name",cyTxt("rName"))+cyF("rTitle","Job title",cyTxt("rTitle","","e.g. Computer Operator"))
    +cyF("rMobile","Mobile",cyTxt("rMobile"))+cyF("rEmail","Email",cyTxt("rEmail"))+'</div>'
    +cyF("rAddress","Address",cyTxt("rAddress"))
    +cyF("rObjective","Objective",'<textarea id="rObjective" rows="2"></textarea>')
    +cyF("rEducation","Education (one per line)",'<textarea id="rEducation" rows="3" placeholder="B.A. — University, 2022&#10;H.S. — School, 2019"></textarea>')
    +cyF("rExperience","Experience (one per line)",'<textarea id="rExperience" rows="3"></textarea>')
    +'<div class="cy-row">'+cyF("rSkills","Skills",cyTxt("rSkills","","Typing, Excel, Tally"))
    +cyF("rLanguages","Languages",cyTxt("rLanguages","","Bengali, Hindi, English"))+'</div>'
    +cyF("rPersonal","Personal details",'<textarea id="rPersonal" rows="2" placeholder="Date of birth, father name, etc."></textarea>')
    +'<div class="cy-live" id="cyResumeLive"></div>';
  const data=()=>({name:cyVal("rName"),title:cyVal("rTitle"),mobile:cyVal("rMobile"),email:cyVal("rEmail"),
    address:cyVal("rAddress"),objective:cyVal("rObjective"),education:cyVal("rEducation"),
    experience:cyVal("rExperience"),skills:cyVal("rSkills"),languages:cyVal("rLanguages"),personal:cyVal("rPersonal")});
  const live=()=>{
    const d=data(),acc=CY_ACCENT_CSS[(cyTpl-1)%5];
    $("cyResumeLive").innerHTML='<div class="hd" style="background:'+acc+'"><b style="font-size:20px">'+esc(d.name||"Your Name")+'</b>'
      +'<div>'+esc(d.title)+'</div><small>'+esc([d.mobile,d.email,d.address].filter(Boolean).join("  ·  "))+'</small></div>'
      +'<div class="bd">'+[["OBJECTIVE",d.objective],["EDUCATION",d.education],["EXPERIENCE",d.experience],
        ["SKILLS",d.skills],["LANGUAGES",d.languages],["PERSONAL DETAILS",d.personal]]
        .filter(s=>s[1].trim()).map(s=>'<h4 style="color:'+acc+'">'+s[0]+'</h4>'+esc(s[1])).join("")+'</div>';
  };
  F.querySelectorAll("input,textarea").forEach(e=>e.oninput=live);
  cyTplWire(live);live();
  $("cyFindBtn").onclick=async()=>{
    const r=await A().cyber_resume_find(cyVal("cyFindMobile"));
    if(r&&r.ok&&r.record){
      const d=r.record.data||{};cyTpl=r.record.template||1;
      const set=(id,v)=>{if($(id))$(id).value=v||""};
      set("rName",d.name);set("rTitle",d.title);set("rMobile",d.mobile);set("rEmail",d.email);
      set("rAddress",d.address);set("rObjective",d.objective);set("rEducation",d.education);
      set("rExperience",d.experience);set("rSkills",d.skills);set("rLanguages",d.languages);set("rPersonal",d.personal);
      cyTplWire(live);live();cySay("Saved resume loaded — edit anything, then make it again.");
    }else cySay((r&&r.msg)||"Not found.");
  };
  cyActions([{label:"Make resume (PDF + Word)",cls:"pri",fn:()=>cyRun("resume",{template:cyTpl,data:data()})}]);
}
function cyBillForm(){
  const F=$("cyForm");
  F.innerHTML=cyTplPicker()
    +'<div class="cy-row">'+cyF("bShop","Shop name",cyTxt("bShop"))+cyF("bLine","Shop line",cyTxt("bLine","","rajeshshop.in"))
    +cyF("bUpi","UPI ID (for payment QR)",cyTxt("bUpi","","yourname@okbank"))
    +cyF("bGstin","GSTIN (optional)",cyTxt("bGstin"))+'</div>'
    +'<div class="cy-row">'+cyF("bCustomer","Customer name",cyTxt("bCustomer"))
    +cyF("bCustMobile","Customer mobile",cyTxt("bCustMobile"))
    +cyF("bGst","GST %",cyNum("bGst",0,0,28))+'</div>'
    +'<table class="cy-items"><thead><tr><th>Item</th><th style="width:90px">Qty</th><th style="width:120px">Rate ₹</th><th style="width:110px">Amount</th><th></th></tr></thead>'
    +'<tbody id="cyBillItems"></tbody></table>'
    +'<button class="btn sm" id="cyBillAdd">+ Add item</button> <b id="cyBillTotal" style="margin-left:14px"></b>'
    +'<datalist id="cyRateList"></datalist>';
  let items=[{name:"",qty:1,rate:0}];
  const renderItems=()=>{
    $("cyBillItems").innerHTML=items.map((it,i)=>
      '<tr><td><input list="cyRateList" data-bi="'+i+':name" value="'+esc(it.name)+'" placeholder="e.g. Colour print A4"></td>'
      +'<td><input type="number" data-bi="'+i+':qty" value="'+it.qty+'" min="0" step="any"></td>'
      +'<td><input type="number" data-bi="'+i+':rate" value="'+it.rate+'" min="0" step="any"></td>'
      +'<td><b>₹'+((+it.qty||0)*(+it.rate||0)).toFixed(2)+'</b></td>'
      +'<td><button class="btn sm red" data-birm="'+i+'" aria-label="Remove item">×</button></td></tr>').join("");
    $("cyBillItems").querySelectorAll("[data-bi]").forEach(inp=>inp.oninput=()=>{
      const p=inp.dataset.bi.split(":"),it=items[+p[0]];
      it[p[1]]=p[1]==="name"?inp.value:+inp.value||0;
      if(p[1]==="name"&&cyRates[inp.value]!=null&&!it.rate)it.rate=cyRates[inp.value];
      renderItems();
      const focus=document.querySelector('[data-bi="'+inp.dataset.bi+'"]');
      if(focus){focus.focus();focus.setSelectionRange(focus.value.length,focus.value.length)}
    });
    $("cyBillItems").querySelectorAll("[data-birm]").forEach(b=>b.onclick=()=>{
      items.splice(+b.dataset.birm,1);if(!items.length)items=[{name:"",qty:1,rate:0}];renderItems()});
    const total=items.reduce((s,it)=>s+(+it.qty||0)*(+it.rate||0),0);
    const gst=total*(+cyVal("bGst")||0)/100;
    $("cyBillTotal").textContent="Total ₹"+(total+gst).toFixed(2)+(gst?" (incl. GST ₹"+gst.toFixed(2)+")":"");
  };
  $("cyBillAdd").onclick=()=>{items.push({name:"",qty:1,rate:0});renderItems()};
  $("bGst").oninput=renderItems;
  cyTplWire(null);renderItems();
  (async()=>{
    const r=await A().cyber_shop(null);
    if(r&&r.ok){
      cyShop=r.shop||{};cyRates=r.rates||{};
      $("bShop").value=cyShop.name||"Digital Seva Kendra";
      $("bLine").value=cyShop.line||"rajeshshop.in";
      $("bUpi").value=cyShop.upi||"";$("bGstin").value=cyShop.gstin||"";
      $("cyRateList").innerHTML=Object.keys(cyRates).map(n=>'<option value="'+esc(n)+'">').join("");
    }
  })();
  cyActions([
    {label:"Save shop name & UPI",fn:async()=>{
      const r=await A().cyber_shop({name:cyVal("bShop"),line:cyVal("bLine"),upi:cyVal("bUpi"),gstin:cyVal("bGstin")});
      cySay((r&&r.msg)||"Saved.");}},
    {label:"Make bill PDF",cls:"pri",fn:()=>cyRun("bill",{template:cyTpl,data:{
      shop:cyVal("bShop"),shop_line:cyVal("bLine"),upi:cyVal("bUpi"),gstin:cyVal("bGstin"),
      customer:cyVal("bCustomer"),customer_mobile:cyVal("bCustMobile"),gst_pct:+cyVal("bGst")||0,items:items}})}]);
}

function boot(){refresh();schedule()}
if(window.pywebview&&window.pywebview.api)boot();else window.addEventListener("pywebviewready",boot);
</script>

<script>
/* v2.65 UI wiring only — every action calls the existing handlers/state */
(function(){
const TITLES={queue:"Live Queue",counter:"Counter & Dashboard",wa:"WhatsApp & Telegram",rules:"Printers & Rules",cyber:"Cyber Tools"};
let logFilter="all";
window.filterLogLines=function(lines){
  const bot=(typeof S!=="undefined"&&S&&S.wa&&S.wa.log)?S.wa.log.map(x=>"[bot] "+(Array.isArray(x)?x[0]:x)):[];
  lines=(window.__ldCleared?lines.slice(window.__ldCleared):lines).concat(bot);
  const f=logFilter;if(f==="all")return lines.join("\n");
  const rx={error:/⚠|❌|error|fail|problem|offline|rejected/i,bot:/^\[bot\]|whatsapp|telegram|\bbot\b|wa[: ]/i,msg:/message|msg|sent|reply|customer/i,print:/print|job|order|cash|queue|page|printer/i}[f];
  const out=lines.filter(l=>rx.test(l));
  return out.length?out.join("\n"):"No "+f+" events in the recent log.";
};
function applyLog(){const lg=$("log");if(lg&&typeof S!=="undefined"&&S&&S.log){lg.textContent=window.filterLogLines(S.log.slice(-100));lg.scrollTop=1e9}
  const c=$("ldCount");if(c&&typeof S!=="undefined"&&S&&S.log)c.textContent="· "+S.log.length+" recent events"}
$("ldToggle").onclick=()=>{const b=$("ldBody"),open=b.classList.toggle("hidden")===false;
  $("ldToggle").setAttribute("aria-expanded",open);$("ldChev").textContent=open?"Collapse v":"Expand ^";if(open)applyLog()};
$("ldFilters").onclick=e=>{const b=e.target.closest("[data-logf]");if(!b)return;logFilter=b.dataset.logf;
  document.querySelectorAll("#ldFilters button").forEach(x=>x.classList.toggle("on",x===b));
  if($("ldBody").classList.contains("hidden"))$("ldToggle").click();else applyLog()};
/* settings unified modal */
window.openSettings=function(which){
  $("ov").classList.remove("hidden");
  document.querySelectorAll("#setTabs button").forEach(b=>b.classList.toggle("on",b.dataset.settab===which));
  $("setPanelConn").classList.toggle("hidden",which!=="conn");
  $("setPanelDeps").classList.toggle("hidden",which!=="deps");
  if(which==="deps"&&window.loadDeps)window.loadDeps();
};
$("setTabs").onclick=e=>{const b=e.target.closest("[data-settab]");if(b)openSettings(b.dataset.settab)};
/* header pills call existing switches */
$("hdrShop").onclick=()=>{if($("swShop"))$("swShop").click()};
$("hdrAuto").onclick=()=>{if($("swAuto"))$("swAuto").click()};
$("hdrSound").onclick=()=>{if($("bSound"))$("bSound").click()};
function syncHeader(){
  $("tbTitle").textContent=TITLES[typeof tab!=="undefined"?tab:"queue"]||"Windows Agent";
  if(typeof S==="undefined"||!S)return;
  const closed=!!(S.wa_cfg&&S.wa_cfg.closed);
  $("hdrShopV").textContent=closed?"CLOSED":"OPEN";$("hdrShop").classList.toggle("on",!closed);
  const auto=!S.flags||S.flags.autoprint!==false;
  $("hdrAutoV").textContent=auto?"ON":"OFF";$("hdrAuto").classList.toggle("on",auto);
  const snd=!!(S.prefs&&S.prefs.sound);
  $("hdrSoundV").textContent=snd?"ON":"OFF";$("hdrSound").classList.toggle("on",snd);
  const pr=S.printers||[],role=(S.roles&&(S.roles.bw||S.roles.color))||"";
  const on=pr.filter(x=>x.state==="Online"||x.state==="Printing");
  $("hdrPrinterV").textContent=role||(on[0]&&on[0].name)||(pr[0]&&pr[0].name)||"No printer";
  $("navPrinters").textContent=pr.length?String(on.length):"0";$("navPrinters").title=on.length+" printer(s) connected";
  /* counter visitor KPI mirrors the Visitors card */
  if($("ncKVToday")){$("ncKVToday").textContent=$("ncVToday").textContent;
    $("ncKVSub").textContent="Today · 7 days "+$("ncVWeek").textContent+" · Total "+$("ncVTotal").textContent}
  if($("ncQuickAnn")&&$("ncCur")&&$("ncQuickAnn").dataset.src!==$("ncCur").textContent){$("ncQuickAnn").dataset.src=$("ncCur").textContent;$("ncQuickAnn").innerHTML=$("ncCur").innerHTML}
  const st=$("ncStSum");
  if(st&&$("ncStOrders")){const t=$("ncStOrders").textContent+" orders · "+$("ncStPages").textContent+" pages · "+$("ncStAmt").textContent+" total today";if(st.textContent!==t)st.textContent=t}
  applyLogCountOnly();
}
function applyLogCountOnly(){const c=$("ldCount");if(c&&S&&S.log)c.textContent="· "+S.log.length+" recent events";
  if(!$("ldBody").classList.contains("hidden"))applyLog()}
const _render=window.render;
if(typeof _render==="function"){window.render=function(){_render();syncHeader()}}
const _showTab=window.showTab;
if(typeof _showTab==="function"){window.showTab=function(t){_showTab(t);syncHeader()}}
setInterval(()=>{if(!document.hidden)syncHeader()},1500);syncHeader();
/* counter sub-tabs */
function ncSub(k){
  document.querySelectorAll("#ncSubtabs button").forEach(b=>b.classList.toggle("on",b.dataset.ncsub===k));
  [["daily","ncPanelDaily"],["prices","ncPanelPrices"],["website","ncPanelWebsite"],["danger","ncPanelDanger"]]
    .forEach(([a,id])=>$(id).classList.toggle("hidden",a!==k));
}
$("ncSubtabs").onclick=e=>{const b=e.target.closest("[data-ncsub]");if(b)ncSub(b.dataset.ncsub)};
if($("ncGoAnn"))$("ncGoAnn").onclick=()=>ncSub("website");
if($("ncKPendBox"))$("ncKPendBox").onclick=()=>{try{filter="cash"}catch(e){}showTab("queue")};
/* statement filter */
let stFilter="all";
function applyStFilter(){
  document.querySelectorAll("#ncStRows .nc-mini").forEach(r=>{
    if(stFilter==="all"){r.style.display="";return}
    const m=r.textContent.match(/#([A-Za-z0-9]+)/);
    const o=m&&typeof S!=="undefined"&&S?(S.queue||[]).find(x=>String(x.order_id||x.id)===m[1]||String(x.token||"")===m[1]):null;
    const pending=o?["cash_wait","pending","wa_wait","pay_choose","approved","printing"].includes(o.status):false;
    r.style.display=(stFilter==="pending")===pending?"":"none";
  });
}
if($("ncStFilters"))$("ncStFilters").onclick=e=>{const b=e.target.closest("[data-stf]");if(!b)return;stFilter=b.dataset.stf;
  document.querySelectorAll("#ncStFilters button").forEach(x=>x.classList.toggle("on",x===b));applyStFilter()};
setInterval(()=>{if(!document.hidden&&typeof tab!=="undefined"&&tab==="counter")applyStFilter()},2000);
/* manual print dropzone + stepper */
const drop=$("ncDrop"),files=$("ncFiles");
function dropList(){const l=$("ncDropList");if(l)l.textContent=files.files.length?[...files.files].map(f=>f.name).join(", "):""}
if(drop&&files){
  files.addEventListener("change",dropList);
  ["dragenter","dragover"].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add("over")}));
  ["dragleave","drop"].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove("over")}));
  drop.addEventListener("drop",e=>{
    const fs=[...(e.dataTransfer&&e.dataTransfer.files||[])].slice(0,20);if(!fs.length)return;
    try{const dt=new DataTransfer();fs.forEach(f=>dt.items.add(f));files.files=dt.files}catch(err){}
    dropList();files.dispatchEvent(new Event("change",{bubbles:true}));
  });
}
function step(d){const i=$("ncCopies");i.value=Math.max(1,Math.min(100,(+i.value||1)+d))}
if($("ncCopMinus"))$("ncCopMinus").onclick=()=>step(-1);
if($("ncCopPlus"))$("ncCopPlus").onclick=()=>step(1);
/* global search: tools, pages/commands, orders */
const inp=$("hdrSearch"),res=$("hdrResults");
function searchItems(q){
  q=q.trim().toLowerCase();if(!q)return[];
  const out=[];
  const pages=[["Live Queue","queue"],["Counter & Dashboard","counter"],["WhatsApp & Telegram","wa"],["Printers & Rules","rules"],["Cyber Tools","cyber"]];
  pages.forEach(([t,k])=>{if(t.toLowerCase().includes(q))out.push({label:t,sub:"Page",go:()=>showTab(k)})});
  const cmds=[["Pause / Resume Printing",()=>$("bPause").click()],["Sync Now",()=>$("bSyncSide").click()],
    ["Settings & Dependencies",()=>$("bSettings").click()],["Scan to Print QR Poster",()=>$("sidePoster").click()],
    ["Activity Log",()=>{if($("ldBody").classList.contains("hidden"))$("ldToggle").click()}]];
  cmds.forEach(([t,go])=>{if(t.toLowerCase().includes(q))out.push({label:t,sub:"Command",go})});
  if(typeof CY_TOOLS!=="undefined")CY_TOOLS.forEach(t=>{
    if((t[1]+" "+t[2]+" "+t[4]).toLowerCase().includes(q))
      out.push({label:t[1],sub:"Cyber Tool · "+t[4],go:()=>{showTab("cyber");setTimeout(()=>{try{cyOpen(t[0])}catch(e){}},60)}});
  });
  if(typeof S!=="undefined"&&S)(S.queue||[]).forEach(o=>{
    const hay=("#"+(o.token||"")+" "+(o.id||"")+" "+(o.name||"")+" "+(o.kind||"")).toLowerCase();
    if(hay.includes(q))out.push({label:"#"+(o.token||o.id)+" · "+(o.name||"Customer"),sub:"Order · "+o.status,go:()=>showTab("queue")});
  });
  return out.slice(0,9);
}
function runSearch(){
  const items=searchItems(inp.value);
  if(!inp.value.trim()){res.classList.add("hidden");res.innerHTML="";return}
  res.innerHTML=items.length?items.map((it,i)=>'<button data-sr="'+i+'"><span>'+esc(it.label)+'</span><small>'+esc(it.sub)+'</small></button>').join("")
    :'<div class="none">No tool, order or command found.</div>';
  res.classList.remove("hidden");
  res.querySelectorAll("[data-sr]").forEach(b=>b.onclick=()=>{res.classList.add("hidden");inp.value="";items[+b.dataset.sr].go()});
}
if(inp){let _srT=null;inp.addEventListener("input",()=>{clearTimeout(_srT);_srT=setTimeout(runSearch,150)});
  inp.addEventListener("keydown",e=>{if(e.key==="Enter"){const f=res.querySelector("[data-sr]");if(f)f.click()}
    if(e.key==="Escape"){res.classList.add("hidden");inp.blur()}});
  document.addEventListener("click",e=>{if(!e.target.closest(".tb-search"))res.classList.add("hidden")});
  document.addEventListener("keydown",e=>{
    if((e.ctrlKey||e.metaKey)&&(e.key.toLowerCase()==="f"||e.key.toLowerCase()==="k")){e.preventDefault();inp.focus();inp.select()}
  });
}
})();
</script>

<script>
/* v2.67 refine wiring — UI only, existing handlers/state untouched */
(function(){
function cardBy(h){return [...document.querySelectorAll("#pWa .card,#pRules .card")].find(c=>{const x=c.querySelector("h2");return x&&x.textContent.trim()===h})}
function subtabs(pageId,defs){
  const page=document.getElementById(pageId);if(!page||page.querySelector(".subtabs"))return;
  const bar=document.createElement("div");bar.className="subtabs";
  bar.innerHTML=defs.map((d,i)=>'<button data-sub="'+d[0]+'" class="'+(i?"":"on")+'">'+d[1]+'</button>').join("");
  const head=page.querySelector(".pagehead");head.after(bar);
  const panels={};
  defs.forEach((d,i)=>{const p=document.createElement("div");p.className="subpanel"+(i?" hidden":"");p.dataset.subpanel=d[0];bar.after(p);panels[d[0]]=p;
    d[2].forEach(el=>{if(el)panels[d[0]].appendChild(el)})});
  // move panels in order after bar
  defs.forEach(d=>bar.parentNode.insertBefore(panels[d[0]],bar.nextSibling.nextSibling||null));
  bar.onclick=e=>{const b=e.target.closest("[data-sub]");if(!b)return;
    bar.querySelectorAll("button").forEach(x=>x.classList.toggle("on",x===b));
    defs.forEach(d=>panels[d[0]].classList.toggle("hidden",d[0]!==b.dataset.sub))};
}
/* hide duplicates (DOM kept so existing switches/handlers keep working) */
const shop=cardBy("Shop Open / Closed");if(shop)shop.classList.add("hidden-card");
const botlog=cardBy("Bot log");if(botlog)botlog.classList.add("hidden-card");
/* WhatsApp & Telegram subtabs: regroup existing cards/sections */
(function(){
  const page=document.getElementById("pWa");if(!page)return;
  const sects=[...page.querySelectorAll(".bot-sect")],grids=[...page.querySelectorAll(".wa-grid")];
  const waCards=grids[0]?[...grids[0].children]:[],tgCards=grids[1]?[...grids[1].children]:[];
  const pick=(arr,h)=>arr.find(c=>{const x=c.querySelector("h2");return x&&x.textContent.trim()===h});
  const conn=document.createElement("div");conn.className="wa-grid";
  [pick(waCards,"WhatsApp Bot & Connection"),pick(waCards,"Photo Preview to Customer"),pick(tgCards,"Telegram Bot & Connection"),pick(tgCards,"Owner (You)"),pick(waCards,"Today's WhatsApp Orders")].forEach(c=>{if(c)conn.appendChild(c)});
  const auto=document.createElement("div");auto.className="wa-grid";
  [pick(waCards,"Messages Sent to Customers"),pick(waCards,"End-of-Day Report")].forEach(c=>{if(c)auto.appendChild(c)});
  const setup=document.createElement("div");setup.className="wa-grid";
  [pick(waCards,"How a customer order flows"),pick(tgCards,"Set up in 2 minutes"),pick(tgCards,"Owner commands")].forEach(c=>{if(c)setup.appendChild(c)});
  subtabs("pWa",[["conn","Connections & Stats",[conn]],["auto","Auto-Replies & Report",[auto]],["setup","Setup Guide & Commands",[setup]]]);
  sects.forEach(x=>x.remove());grids.forEach(x=>x.remove());
})();
/* Printers & Rules subtabs */
(function(){
  const prof=cardBy("Printer Profiles"),rules=cardBy("Smart Auto-Print Rules");
  subtabs("pRules",[["profiles","Printer Profiles",[prof]],["rules","Smart Auto-Print Rules",[rules]]]);
})();
/* global search filters Cyber Tools when on that tab */
const hdr=document.getElementById("hdrSearch");
if(hdr)hdr.addEventListener("input",()=>{
  if(typeof tab!=="undefined"&&tab==="cyber"){const cy=document.getElementById("cySearch");
    if(cy){cy.value=hdr.value;cy.dispatchEvent(new Event("input",{bubbles:true}))}}
});
/* log drawer copy/clear */
const cp=document.getElementById("ldCopy"),cl=document.getElementById("ldClear");
if(cp)cp.onclick=async()=>{const t=document.getElementById("log").textContent;
  try{await navigator.clipboard.writeText(t)}catch(e){const ta=document.createElement("textarea");ta.value=t;document.body.appendChild(ta);ta.select();document.execCommand("copy");ta.remove()}
  cp.textContent="Copied! ";setTimeout(()=>cp.textContent="Copy Log",1400)};
if(cl)cl.onclick=()=>{window.__ldCleared=(typeof S!=="undefined"&&S&&S.log)?S.log.length:0;
  if(typeof call==="function")call("wa_log_clear");
  const lg=document.getElementById("log");if(lg)lg.textContent="Log cleared."};
})();
</script>

<script>
/* ---- emoji -> SVG icons: every emoji in the page text is swapped for a vector icon (also text that is added later) ---- */
(function(){try{
var M={"📋": "clip", "💬": "chat", "✈": "send", "🖨": "printer", "🖥": "monitor", "🔔": "bell", "🔕": "bellx", "🌙": "moon", "☀": "sun", "⚙": "gear", "📲": "phone", "📱": "phone", "💵": "cash", "💰": "coin", "📄": "file", "⏳": "hourglass", "🏪": "store", "📊": "chart", "✅": "okc", "✔": "check", "✖": "x", "❌": "xc", "⚠": "alert", "⚡": "zap", "🔄": "refresh", "🔁": "refresh", "💾": "save", "🌐": "globe", "📨": "mail", "🎉": "spark", "📜": "doc", "🗑": "trash", "🔑": "key", "🔗": "link", "🔐": "lock", "🔒": "lock", "🔓": "unlock", "⬇": "down", "⏸": "pause", "▶": "play", "⏹": "stop", "⏻": "power", "✍": "pen", "👋": "smile", "⏰": "clock", "🕒": "clock", "🧾": "receipt", "👑": "crown", "🧭": "compass", "⌨": "kbd", "💡": "bulb", "🎁": "gift", "👁": "eye", "⛔": "ban", "🌤": "cloudsun", "📡": "radio", "📞": "call", "🌈": "palette", "📦": "box", "📂": "folder", "🚪": "logout", "🎨": "palette", "🖼": "image", "🧹": "eraser", "🔴": ["dot", "#ef4444"], "🟡": ["dot", "#eab308"], "🟢": ["dot", "#22c55e"], "🟠": ["dot", "#f97316"], "⚪": "dotw", "⚫": "dot"};
var re=new RegExp("("+Object.keys(M).join("|")+")\\uFE0F?","g"),NS="http://www.w3.org/2000/svg",XL="http://www.w3.org/1999/xlink";
var SKIP={SCRIPT:1,STYLE:1,TEXTAREA:1,INPUT:1,OPTION:1,SELECT:1,TITLE:1,svg:1,SVG:1};
function skipped(n){for(var p=n.parentNode;p;p=p.parentNode){if(p.nodeType===1&&(SKIP[p.nodeName]||(p.hasAttribute&&p.hasAttribute("data-keep-emoji"))))return true}return false}
function icon(e){var v=M[e],name=typeof v==="string"?v:v[0],s=document.createElementNS(NS,"svg"),u=document.createElementNS(NS,"use");
  s.setAttribute("class","vi"+(name==="dot"?" dotc":""));s.setAttribute("data-e",e);s.setAttribute("aria-hidden","true");
  if(typeof v!=="string")s.style.color=v[1];u.setAttribute("href","#i-"+name);u.setAttributeNS(XL,"xlink:href","#i-"+name);s.appendChild(u);return s}
function fix(t){var s=t.nodeValue;re.lastIndex=0;if(!re.test(s)||skipped(t))return;re.lastIndex=0;
  var f=document.createDocumentFragment(),last=0,m;while((m=re.exec(s))){if(m.index>last)f.appendChild(document.createTextNode(s.slice(last,m.index)));f.appendChild(icon(m[1]));last=m.index+m[0].length}
  if(last<s.length)f.appendChild(document.createTextNode(s.slice(last)));if(t.parentNode)t.parentNode.replaceChild(f,t)}
function scan(root){if(!root)return;if(root.nodeType===3){fix(root);return}if(root.nodeType!==1&&root.nodeType!==11)return;
  var w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT,null),list=[],n;while((n=w.nextNode()))list.push(n);for(var i=0;i<list.length;i++)fix(list[i])}
var q=[],pend=false,mo=new MutationObserver(function(ms){for(var i=0;i<ms.length;i++){var m=ms[i];
    if(m.type==="characterData")q.push(m.target);else for(var j=0;j<m.addedNodes.length;j++)q.push(m.addedNodes[j])}
  if(!pend){pend=true;requestAnimationFrame(run)}});
function run(){pend=false;mo.disconnect();var l=q;q=[];try{for(var i=0;i<l.length;i++)scan(l[i])}finally{mo.observe(document.body,{childList:true,subtree:true,characterData:true})}}
window.plainText=function(el){var k=el.children;if(!k||!k.length)return el.innerText;var o=[];for(var i=0;i<k.length;i++){var c=k[i].cloneNode(true),s=c.querySelectorAll("svg.vi");
  for(var j=0;j<s.length;j++)s[j].replaceWith(document.createTextNode(s[j].getAttribute("data-e")||""));o.push(c.textContent)}return o.join("\n")};
scan(document.body);mo.observe(document.body,{childList:true,subtree:true,characterData:true});
}catch(e){}})();
</script></body></html>
'''


_MUTEX = []


def single_instance():
    """Only one Print Agent per Windows session (two copies would print every job twice)."""
    if not IS_WIN:
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.CreateMutexW(None, False, "Local\\RajeshPrintAgent_SingleInstance")
        if k.GetLastError() == 183:                       # ERROR_ALREADY_EXISTS
            return False
        _MUTEX.append(h)
    except Exception:
        pass
    return True


SHOW_FLAG = os.path.join(CONFIG_DIR, "show.flag")


class Win32Tray:
    """Native Windows notification-area icon via ctypes Shell_NotifyIcon.
    No pystray/Pillow dependency: the icon always appears even if the
    PyInstaller bundle missed pystray (owner report: tray icon never came).
    Rich menu, live status tooltip, paused/offline badge dot, re-adds itself
    when Explorer restarts (TaskbarCreated)."""
    WM_TRAY = 0x8001            # WM_APP + 1
    # menu command ids
    ID_OPEN, ID_COUNTER, ID_WEB, ID_PAUSE, ID_SHOP, ID_RESTART_WA = 1001, 1002, 1003, 1004, 1005, 1006
    ID_UPDATE, ID_FOLDER, ID_QUIT, ID_AUTO, ID_SOUND, ID_STARTUP = 1007, 1008, 1009, 1010, 1011, 1012
    ID_MODE_ASK, ID_MODE_INSTANT = 1013, 1014

    def __init__(self, h):
        self.h = h; self.ok = False; self.error = ""; self._stopped = False
        self._log = h.get("log") or (lambda m: None)
        self._hwnd = None; self._hicon = None; self._icons = {}; self._state = None
        self._ready = threading.Event(); self._taskbar_msg = 0; self._nid = None
        self._ct = None

    # ---------- helpers ----------
    def _say(self, m):
        try: self._log(m)
        except Exception: pass

    def _bg(self, fn):
        threading.Thread(target=lambda: self._safe(fn), daemon=True).start()

    @staticmethod
    def _safe(fn):
        try: fn()
        except Exception: pass

    def _status_tip(self):
        try:
            paused = bool(self.h["pause_get"]()); wa = bool(self.h["wa_connected"]())
            closed = bool(self.h["shop_get"]())
        except Exception:
            paused = wa = closed = False
        bits = ["Windows Agent v" + APP_VERSION,
                "Paused" if paused else "Printing ON",
                "WhatsApp online" if wa else "WhatsApp offline"]
        if closed: bits.append("Shop CLOSED")
        return " · ".join(bits)[:127]

    def _state_key(self):
        try:
            if self.h["pause_get"](): return "paused"
            if not self.h["wa_connected"](): return "waoff"
        except Exception: pass
        return "normal"

    def _make_icons(self, u32):
        """Base printer icon + badge variants (orange dot=paused, red dot=WA off).
        Badge drawing uses Pillow if present; without it every state uses base."""
        import ctypes
        from ctypes import wintypes
        ico = icon_path()
        base = None
        if ico:
            base = u32.LoadImageW(None, ico, 1, 32, 32, 0x10)      # IMAGE_ICON, LR_LOADFROMFILE
        if not base:
            base = u32.LoadIconW(None, ctypes.cast(32512, wintypes.LPCWSTR))  # IDI_APPLICATION
        self._icons = {"normal": base, "paused": base, "waoff": base}
        if not ico:
            return
        try:
            from PIL import Image, ImageDraw
            src = Image.open(ico).convert("RGBA").resize((64, 64), Image.LANCZOS)
            for key, colour in (("paused", (234, 88, 12, 255)), ("waoff", (220, 38, 38, 255))):
                img = src.copy(); d = ImageDraw.Draw(img)
                d.ellipse((38, 38, 62, 62), fill=colour, outline=(255, 255, 255, 255), width=4)
                p = os.path.join(tempfile.gettempdir(), "therajesh-tray-%s.ico" % key)
                img.save(p, format="ICO", sizes=[(32, 32), (64, 64)])
                hicon = u32.LoadImageW(None, p, 1, 32, 32, 0x10)
                if hicon: self._icons[key] = hicon
        except Exception as e:
            self._say("Tray badge icons unavailable (%s) - using plain icon" % e)

    # ---------- lifecycle ----------
    def start(self):
        if not IS_WIN:
            self.error = "Native tray is Windows-only"; return False
        threading.Thread(target=self._loop, daemon=True).start()
        if not self._ready.wait(8):
            self.error = "Native tray icon timed out starting"
            self._say("⚠️ " + self.error); return False
        if self.ok:
            self._say("Tray icon: visible in the notification area (native Windows tray)")
            threading.Thread(target=self._watchdog, daemon=True).start()
        return self.ok

    def _loop(self):
        import ctypes
        from ctypes import wintypes
        ct = self._ct = ctypes
        u32, shell, k32 = ct.windll.user32, ct.windll.shell32, ct.windll.kernel32
        LRESULT = ct.c_ssize_t
        WNDPROC = ct.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSW(ct.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ct.c_int),
                        ("cbWndExtra", ct.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        class NOTIFYICONDATAW(ct.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                        ("szTip", ct.c_wchar * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", ct.c_wchar * 256), ("uTimeout", wintypes.UINT), ("szInfoTitle", ct.c_wchar * 64),
                        ("dwInfoFlags", wintypes.DWORD), ("guidItem", ct.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]

        class POINT(ct.Structure):
            _fields_ = [("x", ct.c_long), ("y", ct.c_long)]

        class MSG(ct.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                        ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", POINT)]

        self._NID = NOTIFYICONDATAW; self._POINT = POINT
        u32.DefWindowProcW.restype = LRESULT
        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.LoadImageW.restype = wintypes.HANDLE
        u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ct.c_int, ct.c_int, wintypes.UINT]
        u32.LoadIconW.restype = wintypes.HICON
        shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ct.POINTER(NOTIFYICONDATAW)]
        shell.Shell_NotifyIconW.restype = wintypes.BOOL
        self._shell = shell
        self._taskbar_msg = u32.RegisterWindowMessageW("TaskbarCreated")

        def wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == self.WM_TRAY:
                    ev = lparam & 0xFFFF
                    if ev in (0x0205, 0x007B):          # WM_RBUTTONUP / WM_CONTEXTMENU
                        self._menu(u32)
                    elif ev in (0x0203, 0x0202):        # WM_LBUTTONDBLCLK / WM_LBUTTONUP
                        self._bg(self.h["open"])
                    return 0
                if msg == 0x0111:                       # WM_COMMAND
                    self._command(wparam & 0xFFFF); return 0
                if self._taskbar_msg and msg == self._taskbar_msg:
                    self._add(); self._say("Tray icon: restored after Explorer restart"); return 0
                if msg == 0x0010:                       # WM_CLOSE
                    u32.DestroyWindow(hwnd); return 0
                if msg == 0x0002:                       # WM_DESTROY
                    self._delete(); u32.PostQuitMessage(0); return 0
            except Exception as e:
                self._say("⚠️ Tray message error: %s" % e)
            return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(wndproc)                # keep alive for the loop's lifetime
        hinst = k32.GetModuleHandleW(None)
        wc = WNDCLASSW(0, self._wndproc, 0, 0, hinst, None, None, None, None, "TherajeshAgentTray")
        if not u32.RegisterClassW(ct.byref(wc)):
            err = k32.GetLastError()
            if err != 1410:                             # 1410 = class already registered (restart in-process)
                self.error = "Native tray window class failed (%s)" % err
                self._say("⚠️ " + self.error); self._ready.set(); return
        hwnd = u32.CreateWindowExW(0, "TherajeshAgentTray", "Windows Agent Tray", 0, 0, 0, 0, 0,
                                   ct.cast(-3, wintypes.HWND), None, hinst, None)   # HWND_MESSAGE
        if not hwnd:
            self.error = "Native tray window failed (%s)" % k32.GetLastError()
            self._say("⚠️ " + self.error); self._ready.set(); return
        self._hwnd = hwnd
        self._make_icons(u32)
        self.ok = self._add()
        if not self.ok:
            self.error = "Shell_NotifyIcon could not add the tray icon"
            self._say("⚠️ " + self.error)
        self._ready.set()
        msg = MSG()
        while u32.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ct.byref(msg)); u32.DispatchMessageW(ct.byref(msg))
        self.ok = False

    def _nid_struct(self, flags, tip=None, info=None, info_title=None):
        nid = self._NID()
        nid.cbSize = self._ct.sizeof(nid); nid.hWnd = self._hwnd; nid.uID = 1
        nid.uFlags = flags; nid.uCallbackMessage = self.WM_TRAY
        state = self._state_key(); self._state = state
        nid.hIcon = self._icons.get(state) or self._icons.get("normal")
        nid.szTip = tip if tip is not None else self._status_tip()
        if info is not None:
            nid.szInfo = str(info)[:255]; nid.szInfoTitle = str(info_title or "Windows Agent")[:63]
            nid.dwInfoFlags = 0x01                      # NIIF_INFO
        return nid

    def _add(self):
        # NIF_MESSAGE | NIF_ICON | NIF_TIP ; NIM_ADD, retry as NIM_MODIFY if already there
        nid = self._nid_struct(0x01 | 0x02 | 0x04)
        if self._shell.Shell_NotifyIconW(0x00, self._ct.byref(nid)):
            self.ok = True; return True
        if self._shell.Shell_NotifyIconW(0x01, self._ct.byref(nid)):
            self.ok = True; return True
        self.ok = False; return False

    def _delete(self):
        try:
            nid = self._nid_struct(0)
            self._shell.Shell_NotifyIconW(0x02, self._ct.byref(nid))   # NIM_DELETE
        except Exception:
            pass
        self.ok = False

    def ensure_visible(self):
        if not self._hwnd:
            return False
        try:
            nid = self._nid_struct(0x01 | 0x02 | 0x04)
            if self._shell.Shell_NotifyIconW(0x01, self._ct.byref(nid)):   # NIM_MODIFY
                self.ok = True; return True
            return self._add()
        except Exception as e:
            self.ok = False; self.error = "Tray icon not visible: %s" % e; return False

    def _watchdog(self):
        while not self._stopped:
            time.sleep(20)
            try:
                before = self._state
                if not self.ensure_visible():
                    self._say("⚠️ Tray icon missing - re-adding it")
                    self._add()
                elif before != self._state:
                    self._say("Tray icon: status changed to %s" % self._state)
            except Exception:
                pass

    def refresh(self):
        if self.ok:
            self.ensure_visible()

    def notify(self, msg, title="Windows Agent"):
        if not (self.ok and self._hwnd):
            return
        try:
            nid = self._nid_struct(0x10, info=msg, info_title=title)   # NIF_INFO balloon
            self._shell.Shell_NotifyIconW(0x01, self._ct.byref(nid))
        except Exception:
            pass

    def stop(self):
        self._stopped = True
        try:
            if self._hwnd:
                self._ct.windll.user32.PostMessageW(self._hwnd, 0x0010, 0, 0)   # WM_CLOSE
        except Exception:
            pass

    # ---------- menu ----------
    def _command(self, cid):
        h = self.h
        acts = {
            self.ID_OPEN: lambda: h["open"](),
            self.ID_COUNTER: lambda: h["open_counter"](),
            self.ID_WEB: lambda: h["open_web"](),
            self.ID_PAUSE: lambda: h["pause_set"](not h["pause_get"]()),
            self.ID_SHOP: lambda: h["shop_set"](not h["shop_get"]()),
            self.ID_RESTART_WA: lambda: h["restart_wa"](),
            self.ID_UPDATE: lambda: h["open_update"](),
            self.ID_FOLDER: lambda: h["open_folder"](),
            self.ID_QUIT: lambda: h["quit"](),
            self.ID_AUTO: lambda: h["auto_set"](not h["auto_get"]()),
            self.ID_SOUND: lambda: h["sound_set"](not h["sound_get"]()),
            self.ID_STARTUP: lambda: h["startup_set"](not h["startup_get"]()),
            self.ID_MODE_ASK: lambda: h["mode_set"]("ask"),
            self.ID_MODE_INSTANT: lambda: h["mode_set"]("instant"),
        }
        fn = acts.get(cid)
        if fn:
            self._bg(fn)
            threading.Timer(0.6, self.refresh).start()   # tooltip/badge follow the new state

    def _menu(self, u32):
        import ctypes
        h = self.h
        MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_GRAYED, MF_POPUP = 0x0, 0x800, 0x8, 0x1, 0x10
        def chk(on): return MF_STRING | (MF_CHECKED if on else 0)
        def safe(fn, default=False):
            try: return fn()
            except Exception: return default
        menu = u32.CreatePopupMenu()
        if not menu:
            return
        paused = safe(lambda: bool(h["pause_get"]()))
        closed = safe(lambda: bool(h["shop_get"]()))
        wa = safe(lambda: bool(h["wa_connected"]()))
        today = safe(lambda: h.get("today_get", lambda: "")(), "")
        add = lambda flags, cid, text: u32.AppendMenuW(menu, flags, cid, text)
        add(MF_STRING, self.ID_OPEN, "Open Windows Agent")
        add(MF_STRING | MF_GRAYED, 0, "● Agent Online" if safe(lambda: h["agent_online"]()) else "● Agent Offline")
        add(MF_STRING | MF_GRAYED, 0, "● WhatsApp Connected" if wa else "● WhatsApp Disconnected")
        if today:
            add(MF_STRING | MF_GRAYED, 0, str(today)[:90])
        add(MF_SEPARATOR, 0, None)
        add(MF_STRING, self.ID_PAUSE, "Resume Printing" if paused else "Pause Printing")
        add(chk(closed), self.ID_SHOP, "Shop Closed (WhatsApp closed message)")
        add(MF_STRING, self.ID_RESTART_WA, "Restart WhatsApp Bot")
        add(MF_SEPARATOR, 0, None)
        add(MF_STRING, self.ID_COUNTER, "Open Counter (rajeshshop.in)")
        add(MF_STRING, self.ID_WEB, "Open Website (rajeshshop.in)")
        add(chk(safe(lambda: bool(h["auto_get"]()))), self.ID_AUTO, "Auto-Print Paid Orders (UPI)")
        sub = u32.CreatePopupMenu()
        instant = safe(lambda: h["mode_get"]() == "instant")
        u32.AppendMenuW(sub, chk(not instant), self.ID_MODE_ASK, "Ask B&W / Color")
        u32.AppendMenuW(sub, chk(instant), self.ID_MODE_INSTANT, "Instant B&W")
        add(MF_POPUP, sub, "WhatsApp Bot Mode")
        add(chk(safe(lambda: bool(h["sound_get"]()))), self.ID_SOUND, "Sound Alerts")
        add(chk(safe(lambda: bool(h["startup_get"]()))), self.ID_STARTUP, "Start with Windows (Auto-Startup)")
        add(MF_SEPARATOR, 0, None)
        add(MF_STRING, self.ID_UPDATE, "Check for Update (GitHub)")
        add(MF_STRING, self.ID_FOLDER, "Open Agent Folder")
        add(MF_SEPARATOR, 0, None)
        add(MF_STRING, self.ID_QUIT, "Quit Agent Completely")
        pt = self._POINT(); u32.GetCursorPos(ctypes.byref(pt))
        u32.SetForegroundWindow(self._hwnd)             # required or the menu won't dismiss on outside click
        u32.TrackPopupMenu(menu, 0x0002, pt.x, pt.y, 0, self._hwnd, None)  # TPM_RIGHTBUTTON; selection arrives as WM_COMMAND
        u32.PostMessageW(self._hwnd, 0x0000, 0, 0)      # WM_NULL: classic menu-dismiss fix
        u32.DestroyMenu(menu)



class PystrayTray:
    """Notification-area icon (needs 'pystray' + 'pillow'). If they are missing, ok stays False and the X button simply quits like before.
    `h` is a dict of callables supplied by run_webview_gui: open, quit, agent_online, wa_connected, auto_get/auto_set, mode_get/mode_set,
    sound_get/sound_set, restart_wa, open_web, startup_get/startup_set."""
    def __init__(self, h):
        self.ok = False; self.icon = None; self.error = ""; self._ready = threading.Event(); self._stopped = False
        self._log = h.get("log") or (lambda m: None)
        try:
            if IS_WIN:
                import pystray._win32  # noqa: F401  force the Windows backend into the PyInstaller bundle
            import pystray
            from PIL import Image, ImageDraw
        except Exception as e:
            self.error = f"Tray icon unavailable: {e}"
            try: self._log("⚠️ " + self.error)
            except Exception: pass
            return
        img = None
        try:
            if icon_path():
                img = Image.open(icon_path()).convert("RGBA")
                img = img.resize((64, 64), Image.LANCZOS)   # pystray/Win32 wants a sane fixed size
        except Exception as e:
            img = None
            try: self._log(f"⚠️ Tray icon image failed ({e}) - using drawn fallback")
            except Exception: pass
        if img is None:                                    # fallback if assets/printer.ico is missing
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
            d.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(234, 88, 12, 255))
            d.rectangle((20, 12, 44, 26), fill=(255, 255, 255, 255))
            d.rounded_rectangle((11, 24, 53, 44), radius=5, fill=(255, 255, 255, 255))
            d.rectangle((20, 38, 44, 54), fill=(255, 237, 213, 255), outline=(194, 65, 12, 255))
        M, I, SEP = pystray.MenuItem, pystray, pystray.Menu.SEPARATOR
        bg = lambda fn: (lambda icon, item: threading.Thread(target=fn, daemon=True).start())     # never block the tray thread (network calls)
        menu = pystray.Menu(
            M("Open Windows Agent", lambda icon, item: h["open"](), default=True),
            M(lambda item: "● Agent Online" if h["agent_online"]() else "● Agent Offline", None, enabled=False),
            M(lambda item: "● WhatsApp Connected" if h["wa_connected"]() else "● WhatsApp Disconnected", None, enabled=False),
            SEP,
            M("Auto-Print Paid Orders (UPI)", bg(lambda: h["auto_set"](not h["auto_get"]())), checked=lambda item: bool(h["auto_get"]())),
            M("WhatsApp Bot Mode", pystray.Menu(
                M("Ask B&&W / Color", bg(lambda: h["mode_set"]("ask")), checked=lambda item: h["mode_get"]() != "instant", radio=True),
                M("Instant B&&W", bg(lambda: h["mode_set"]("instant")), checked=lambda item: h["mode_get"]() == "instant", radio=True))),
            M("Sound Alerts", bg(lambda: h["sound_set"](not h["sound_get"]())), checked=lambda item: bool(h["sound_get"]())),
            SEP,
            M("Pause Printing", bg(lambda: h["pause_set"](not h["pause_get"]())), checked=lambda item: bool(h["pause_get"]())),
            M("Shop Closed (WhatsApp closed message)", bg(lambda: h["shop_set"](not h["shop_get"]())), checked=lambda item: bool(h["shop_get"]())),
            SEP,
            M("Restart WhatsApp Bot", bg(h["restart_wa"])),
            M("Open Counter (rajeshshop.in)", bg(h["open_counter"])),
            M("Open Website (rajeshshop.in)", bg(h["open_web"])),
            M("Open Agent Folder", bg(h["open_folder"])),
            M("Check for Update (GitHub)", bg(h["open_update"])),
            M("Start with Windows (Auto-Startup)", bg(lambda: h["startup_set"](not h["startup_get"]())), checked=lambda item: bool(h["startup_get"]())),
            SEP,
            M("Quit Agent Completely", lambda icon, item: h["quit"]()))
        self.icon = pystray.Icon("therajesh-windows-agent", img, "Windows Agent v" + APP_VERSION, menu)
        # ok stays False until start() confirms the icon is actually visible in the tray

    def start(self):
        """Start the tray icon and WAIT until Windows confirms it is visible.
        v2.19 fix: previously ok=True was set before the icon existed, so closing
        the window hid it even when no tray icon ever appeared (owner report)."""
        if not self.icon:
            return False
        for attempt in (1, 2, 3):                          # Explorer/tray may not be ready at boot
            try:
                self._ready.clear()
                def _setup(icon):
                    icon.visible = True
                    self._ready.set()
                self.icon.run_detached(setup=_setup)
                if self._ready.wait(6) and getattr(self.icon, "visible", False):
                    self.ok = True; self.error = ""
                    try: self._log("Tray icon: visible in the notification area")
                    except Exception: pass
                    threading.Thread(target=self._watchdog, daemon=True).start()
                    return True
                raise RuntimeError("tray icon did not become visible")
            except Exception as e:
                self.ok = False; self.error = f"Tray icon failed to start: {e}"
                try: self._log("⚠️ " + self.error)
                except Exception: pass
                try: self.icon.stop()
                except Exception: pass
                time.sleep(1.5)
        return False

    def ensure_visible(self):
        """Re-assert the icon (called on window close). Returns True only if visible."""
        if not self.icon:
            return False
        try:
            if not getattr(self.icon, "visible", False):
                self.icon.visible = True
            self.ok = bool(getattr(self.icon, "visible", False))
            return self.ok
        except Exception as e:
            self.ok = False; self.error = f"Tray icon not visible: {e}"
            return False

    def _watchdog(self):
        # Explorer restarts / icon dropped: put it back instead of leaving the owner with no way in
        while not self._stopped:
            time.sleep(30)
            try:
                if self.icon and not getattr(self.icon, "visible", False):
                    self.icon.visible = True
                    self.ok = bool(getattr(self.icon, "visible", False))
                    if self.ok:
                        try: self._log("Tray icon: restored after it disappeared")
                        except Exception: pass
            except Exception:
                self.ok = False

    def refresh(self):
        try:
            if self.ok: self.icon.update_menu()
        except Exception:
            pass

    def notify(self, msg, title="Windows Agent"):
        try:
            if self.ok: self.icon.notify(msg, title)
        except Exception:
            pass

    def stop(self):
        self._stopped = True
        try:
            if self.icon: self.icon.stop()
        except Exception:
            pass



class Tray:
    """Tray facade: native Win32 icon first (always present, no pystray
    dependency), pystray only as fallback if the native icon fails."""
    def __init__(self, h):
        self._h = h; self._impl = Win32Tray(h) if IS_WIN else PystrayTray(h)
        self.error = ""
    @property
    def ok(self):
        return bool(getattr(self._impl, "ok", False))
    def start(self):
        if self._impl.start():
            self.error = ""; return True
        first = getattr(self._impl, "error", "") or "native tray failed"
        if IS_WIN and isinstance(self._impl, Win32Tray):
            log = self._h.get("log") or (lambda m: None)
            try: log("⚠️ %s - trying pystray tray instead" % first)
            except Exception: pass
            self._impl = PystrayTray(self._h)
            if self._impl.start():
                self.error = ""; return True
        self.error = getattr(self._impl, "error", "") or first
        return False
    def ensure_visible(self):
        try: return bool(self._impl.ensure_visible())
        except Exception: return False
    def refresh(self):
        try: self._impl.refresh()
        except Exception: pass
    def notify(self, msg, title="Windows Agent"):
        try: self._impl.notify(msg, title)
        except Exception: pass
    def stop(self):
        try: self._impl.stop()
        except Exception: pass



def disable_power_throttling():
    """V2.61: Windows EcoQoS throttles a minimized/background app, which starved
    the live heartbeat/polling and made the Agent look offline after minimize.
    Opt this process out of execution-speed throttling (best effort)."""
    if not IS_WIN:
        return
    try:
        import ctypes
        class PPT(ctypes.Structure):
            _fields_=[("Version",ctypes.c_ulong),("ControlMask",ctypes.c_ulong),("StateMask",ctypes.c_ulong)]
        st=PPT(1,0x1,0)  # PROCESS_POWER_THROTTLING_EXECUTION_SPEED controlled, OFF
        ctypes.windll.kernel32.SetProcessInformation(ctypes.windll.kernel32.GetCurrentProcess(),4,ctypes.byref(st),ctypes.sizeof(st))
    except Exception:
        pass

def run_webview_gui():
    global PHOTO_FIT, PROXY_PORT
    set_app_user_model_id()                                # before any window is created
    disable_power_throttling()                             # V2.61 minimize must not throttle live polling
    if not single_instance():                              # already running (maybe hidden in the tray): ask it to show its window, then leave
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True); open(SHOW_FLAG, "w").close()
        except Exception:
            pass
        return
    if IS_WIN:                                             # lighter WebView2 (the window's Chromium): fewer processes, less memory
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                              "--disable-gpu-compositing --disable-extensions --renderer-process-limit=2 --disable-background-networking --disable-features=Translate --js-flags=--max-old-space-size=192 "
                              "--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows")   # last 3: the hidden P2P receiver keeps running while the window is in the tray
    import webview
    cfg = load_cfg()
    cfg["auto"] = True          # the website decides what is approved (UPI-paid / cash-approved); this app prints every approved job
    cfg["poll"] = max(5.0, float(cfg.get("poll", 5) or 5))
    PHOTO_FIT = cfg.get("photo_fit") or PHOTO_FIT
    PRINT_OPTS.update({k: cfg.get(k, "") for k in PRINT_KEYS})
    st = WebState(); agent = Agent(cfg, st); wa = WaBridge(cfg, st); mirror = Mirror(cfg)
    def _warm():                                           # find/install rembg + download/load its model in the background
        try:
            ensure_passport_sheet_file(st.log)             # v2.76: Node cert-photo route needs passport_sheet.py next to the Agent
        except Exception: pass
        try:
            import passport_sheet; passport_sheet.prewarm(st.log)
        except Exception: pass
    threading.Thread(target=_warm, daemon=True).start()
    api = Api(cfg, agent, st, wa, mirror); st.on_printers = api._on_printers
    if cfg.get("p2p_receiver") is not True:      # v1.5: P2P is first priority - receiver always on at start
        cfg["p2p_receiver"] = True; save_cfg(cfg); st.log("P2P receiver: ON (first priority - always on at start)")
    P2P.enabled = True; P2P.agent = agent; P2P.log = st.log
    P2P.keep_files = lambda: bool((mirror.flags or {}).get("keepfiles"))
    agent.autoprint = lambda: (mirror.flags or {}).get("autoprint") is not False
    P2P.on_priority = agent.drain_p2p_priority
    try: _srv, PROXY_PORT = start_counter_proxy(cfg, st.log)
    except Exception as e: st.log(f"Counter bridge could not start ({e}); using the direct page.")
    if not cfg["key"]: st.log("Enter your Agent key (same as AGENT_KEY in Cloudflare) in Settings.")

    quitting = [False]; win = [None]; shown = [True]

    def set_active(on):                                    # window visible -> normal speed; hidden/minimized -> slow polling, no UI refresh
        shown[0] = bool(on); agent.idle = mirror.idle = not on
        def js():                                          # evaluate_js waits for the page: never do that on the GUI / event thread
            try: win[0].evaluate_js("window.__setActive(%s)" % ("true" if on else "false"))
            except Exception: pass
        threading.Thread(target=js, daemon=True).start()
        if on: mirror.wake.set()

    def show_window():
        def go():
            try: win[0].show(); win[0].restore()
            except Exception: pass
            set_active(True)
        threading.Thread(target=go, daemon=True).start()

    def hide_window():                                     # returns immediately; the real work happens on a daemon thread
        def go():
            try: win[0].hide()
            except Exception: pass
            set_active(False)
        threading.Thread(target=go, daemon=True).start()

    def quit_all():                                        # returns at once: nothing here can freeze the tray menu or the window
        if quitting[0]: return
        quitting[0] = True
        threading.Timer(20, os._exit, args=(0,)).start()   # safety net: never leave a zombie process

        def work():
            try: win[0].hide()                             # the window disappears instantly
            except Exception: pass
            try: tray.stop()
            except Exception: pass
            agent.stop.set(); agent.wake.set(); agent.pwake.set(); mirror.stop.set(); mirror.wake.set()
            try: wa.stop()                                 # taskkill /F /T on the bot + Chrome, then sweep leftovers and lock files
            except Exception: pass
            try: wa.kill_orphans(); wa.clear_locks()
            except Exception: pass
            d = threading.Thread(target=lambda: win[0].destroy(), daemon=True); d.start(); d.join(1.5)
            os._exit(0)
        threading.Thread(target=work, daemon=True).start()

    def status_text():
        if agent.paused: return "Agent Status: Paused"
        if st.conn == "badkey": return "Agent Status: Wrong agent key"
        if st.conn == "offline": return "Agent Status: Offline (check internet)"
        if wa.state == "ready": return "Agent Status: Online (Auto-Print & WhatsApp Active)"
        return "Agent Status: Online (Auto-Print Active · WhatsApp: %s)" % (wa.state or "off")

    def agent_online():
        return not agent.paused and st.conn not in ("badkey", "offline")

    def wa_connected():
        return wa.state == "ready"

    def restart_wa():
        pr = wa.problem()
        if pr:
            tray.notify("WhatsApp bot cannot start (%s). Open Windows Agent to fix it." % pr); return
        tray.notify("Restarting WhatsApp bot…")
        wa.reconnect(); tray.refresh()

    def startup_set(on):
        cfg["startup"] = bool(on); save_cfg(cfg)
        try: apply_startup(cfg, st.log)
        except Exception as e: st.log(f"Start-with-Windows failed: {e}")
        tray.refresh()

    def after(fn):                                         # run a setter, then redraw the tray menu
        def go(*a):
            fn(*a); tray.refresh()
        return go

    def today_text():
        stt = mirror.stats or {}
        if stt.get("_day") != ist_day_start_ms():
            return "Today: no orders yet"
        total = float((stt.get("upi") or {}).get("amount") or 0) + float((stt.get("cash") or {}).get("amount") or 0)
        return "Today: %d orders · ₹%d" % (int(stt.get("orders") or 0), int(total))

    tray = Tray({
        "open": show_window, "quit": quit_all, "agent_online": agent_online, "wa_connected": wa_connected,
        "auto_get": lambda: (mirror.flags or {}).get("autoprint") is not False, "auto_set": after(lambda v: api.set_flag("autoprint", bool(v))),
        "mode_get": lambda: (mirror.flags or {}).get("wabot") or "ask", "mode_set": after(lambda v: api.set_flag("wabot", v)),
        "sound_get": lambda: bool(cfg.get("sound", True)), "sound_set": after(lambda v: api.set_pref("sound", bool(v))),
        "restart_wa": restart_wa, "open_web": lambda: __import__("webbrowser").open("https://rajeshshop.in"),
        "pause_get": lambda: agent.paused, "pause_set": after(lambda v: api.toggle_pause() if bool(v) != agent.paused else None),
        "shop_get": lambda: bool(cfg.get("wa_closed")), "shop_set": after(lambda v: api.wa_set_closed(bool(v))),
        "open_counter": lambda: __import__("webbrowser").open("https://rajeshshop.in/counter"),
        "open_folder": lambda: os.startfile(app_dir()) if IS_WIN else None,
        "open_update": lambda: __import__("webbrowser").open("https://github.com/dskmadargachi/windows-agent/actions"),
        "startup_get": lambda: bool(cfg.get("startup", True)), "startup_set": startup_set, "log": st.log,
        "today_get": today_text})
    api._on_quit = quit_all
    background = "--background" in sys.argv     # boot start: hidden in tray; tray.start() below shows the window if no icon could be created
    shown[0] = not background; agent.idle = mirror.idle = background

    def on_cash(new):                                      # a customer chose cash while the window is hidden: tell the owner
        if shown[0]: return
        o = new[0]
        tray.notify(f"💵 Cash Pending: ₹{o.get('amount')} · Token #{o.get('token') or o.get('id')}" + (f" (+{len(new) - 1} more)" if len(new) > 1 else ""))
        if cfg.get("sound", True) and IS_WIN:
            try: import winsound; winsound.MessageBeep()
            except Exception: pass
    mirror.on_cash = on_cash; mirror.on_approved = agent.wake.set
    agent.on_wake = mirror.wake.set; mirror.live = lambda: time.time() - agent.live_ts < 45

    def on_p2p(o):                                         # a customer sent a file straight to this PC while the window is hidden
        if shown[0]: return
        tray.notify(("✅ PAID ₹%s" if o.get("pay_status") == "paid" else "⚡ P2P file · pay at counter ₹%s") % o.get("amount") + " · " + (o.get("name") or "Customer"))
        if cfg.get("sound", True) and IS_WIN:
            try: import winsound; winsound.MessageBeep()
            except Exception: pass
    P2P.on_new = on_p2p

    win[0] = webview.create_window(APP_NAME + " v" + APP_VERSION, html=UI_HTML.replace("%%LOGO_SVG%%", LOGO_SVG).replace("%%APP_VERSION%%", APP_VERSION), js_api=api, width=1320, height=880, min_size=(1000, 660), background_color="#FAFAF8", hidden=background)
    api._window = win[0]; api._wifi.on_incoming = show_window   # v2.35: auto-accept - show progress/Complete
    api._wifi.on_complete = lambda m: tray.notify(m)             # v2.35: tray "Complete" notification

    def on_closing():                                      # the X button: keep running in the tray instead of quitting
        if quitting[0]:
            return True
        if not tray.ensure_visible():                      # no tray icon -> NEVER hide (owner would lose the app); minimize instead
            try: win[0].minimize()
            except Exception: pass
            st.log("⚠️ Tray icon is not visible, so the window was minimized instead of hidden. " + (tray.error or "Check the ^ overflow arrow near the clock."))
            return False
        hide_window()                                      # only spawns a thread
        if not cfg.get("tray_hint"):
            def hint():                                    # first-time balloon + config write: off the close event
                cfg["tray_hint"] = True; save_cfg(cfg)
                tray.notify("Windows Agent is still running in the background. Click the tray icon to reopen.")
            t = threading.Timer(0.2, hint); t.daemon = True; t.start()
        return False                                       # cancel the close; nothing blocking happened above
    try:
        win[0].events.closing += on_closing
        win[0].events.loaded += lambda: set_active(shown[0])
        win[0].events.minimized += lambda: set_active(False)
        win[0].events.restored += lambda: set_active(True)
    except Exception:
        pass

    try: win[0].events.shown += lambda: threading.Thread(target=apply_window_icon, daemon=True).start()
    except Exception: pass
    tray.start(); st.tray_error = tray.error
    if background and not tray.ok:                         # boot-hidden but no tray icon: show the window so it is not lost
        background = False; shown[0] = True
        try: win[0].show()
        except Exception: pass
    threading.Thread(target=apply_window_icon, daemon=True).start()          # also covers a window that starts hidden in the tray
    threading.Thread(target=agent.printers_loop, daemon=True).start()
    threading.Thread(target=agent.loop, daemon=True).start()
    threading.Thread(target=agent.watch_loop, daemon=True).start()
    threading.Thread(target=mirror.loop, daemon=True).start()
    def p2p_housekeeping():                                # expired P2P orders / files are removed even while the window is hidden
        while not quitting[0]:
            try: P2P.sweep()
            except Exception: pass
            time.sleep(60)
    threading.Thread(target=p2p_housekeeping, daemon=True).start()

    def boot_tasks():                                      # everything heavy runs off the UI thread
        if not cfg.get("startup_init"):                    # first launch after this update: Windows auto-startup ON by default
            cfg["startup_init"] = True; cfg["startup"] = True; save_cfg(cfg)
            try: apply_startup(cfg, st.log)
            except Exception as e: st.log(f"Auto-startup could not be set: {e}")
        if background: time.sleep(10)                      # let Windows finish booting before starting the WhatsApp browser
        if cfg.get("wa_auto", True) and wa.problem() is None:
            wa.start()
    threading.Thread(target=boot_tasks, daemon=True).start()

    def flag_watch():                                      # a second launch asks this copy to show itself
        while not quitting[0]:
            try:
                if os.path.exists(SHOW_FLAG):
                    os.remove(SHOW_FLAG); show_window()
            except Exception:
                pass
            time.sleep(2)
    threading.Thread(target=flag_watch, daemon=True).start()

    import atexit
    atexit.register(lambda: (wa.kill_orphans(), wa.clear_locks()))     # last line of defence: never leave a bot / Chrome behind
    try:
        webview.start(private_mode=False, storage_path=os.path.join(CONFIG_DIR, "webview"))
    finally:
        agent.stop.set(); agent.wake.set(); agent.pwake.set(); mirror.stop.set(); mirror.wake.set(); tray.stop()
        try: wa.stop()
        except Exception: pass


if __name__ == "__main__":
    set_app_user_model_id()
    if "--install-startup" in sys.argv:                 # used by BUILD_EXE.bat: only switch on "start with Windows", do not open the window
        _c = load_cfg(); _c["startup"] = True; save_cfg(_c)
        try: apply_startup(_c, print)
        except Exception as _e: print("Could not set start-with-Windows:", _e)
        sys.exit(0)
    if "--counter" in sys.argv:
        run_counter()
    else:
        use_web = os.environ.get("RPA_GUI") != "tk"
        if use_web:
            try:
                import webview  # noqa: F401   (pip install pywebview)
            except ImportError:
                use_web = False
        if use_web:
            try:
                run_webview_gui()
                sys.exit(0)
            except SystemExit:
                raise
            except Exception as e:                       # e.g. WebView2 missing -> fall back to the classic window
                try:
                    os.makedirs(CONFIG_DIR, exist_ok=True)
                    open(os.path.join(CONFIG_DIR, "webview_error.txt"), "w").write(repr(e))
                except Exception:
                    pass
        run_gui()
