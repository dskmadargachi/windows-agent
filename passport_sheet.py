#!/usr/bin/env python3
"""
Passport photo maker for the print agent (WhatsApp option 3).

    photo (jpg/png)  ->  turned upright (auto)  ->  background removed (passport sizes)  ->  face placed inside the guide oval
                     ->  crop in the chosen size  ->  thin border  ->  4x6 inch sheet(s) at 300 DPI, as many photos per sheet as fit
    4x6 full photo (V2.73, Rajesh 2026-12-25): the ORIGINAL background stays by default
    (full-page scan -> full photo out, cover-cropped to the 4x6 frame, no border);
    background removal only when the customer asks for it (remove_bg=True).

Sizes (opts "size" of the order, set by the WhatsApp bot):  35x45 (35x45 mm) | 2x2 (2x2 inch) | 25x35 (25x35 mm) | 30x35 (3x3.5 cm) | 4x6 (full 4x6 photo)

Background removal, in this order:
  1. `rembg`             (local, free; first use downloads its ~170 MB model)  - pip install rembg onnxruntime
  2. remove.bg API       when REMOVEBG_API_KEY is set (config.env / environment)
  3. none                the original background is kept and a warning is logged (printing still works)
When the agent runs as a PyInstaller .exe, rembg is used through a system Python (`py -3`) that has it - see ensure_rembg().

Command line (also used by the agent for step 1 from the .exe):
    python passport_sheet.py --rembg-filter < in.jpg > out.png
    python passport_sheet.py --cert-photo-filter < in.jpg > out-white.jpg   (V2.76 certificate photo; exit 3 = no remover / blank-black / not-white output)
    python passport_sheet.py photo.jpg 6 outdir [--bg white|blue] [--size 35x45|2x2|25x35|30x35|4x6] [--remove-bg|--keep-bg]
"""
import io, os, re, subprocess, sys, shutil, json, urllib.request, uuid

DPI = 300
SIZES = {                                    # key -> label, photo size in px at 300 DPI
    "35x45": {"label": "35×45 mm",       "w": 413,  "h": 531},
    "2x2":   {"label": "2×2 inch",       "w": 600,  "h": 600},
    "25x35": {"label": "25×35 mm",       "w": 295,  "h": 413},
    "30x35": {"label": "3×3.5 cm",       "w": 354,  "h": 413},
    "4x6":   {"label": "4×6 Full Photo", "w": 1200, "h": 1800},
}
DEFAULT_SIZE = "30x35"   # 3x3.5 cm, same default as the website
_ALIAS = {"3x3.5": "30x35", "3x3.5cm": "30x35", "30x35": "30x35", "30x35mm": "30x35", "1": "30x35",
          "35x45": "35x45", "35x45mm": "35x45", "2": "35x45",
          "2x2": "2x2", "2x2in": "2x2", "2x2inch": "2x2", "3": "2x2",
          "25x35": "25x35", "25x35mm": "25x35", "5": "25x35",
          "4x6": "4x6", "4x6full": "4x6", "4x6fullphoto": "4x6", "full": "4x6", "fullphoto": "4x6", "4": "4x6"}   # V2.73 inside passport: 4 = 4x6 full photo, 5 = 25x35


def normalize_size(v):
    """'35×45 mm' / '2x2 inch' / '3x3.5 cm' / '4x6 Full Photo' / menu number 1-5  ->  key of SIZES (default 30x35 = 3x3.5 cm)."""
    s = re.sub(r"[\s_\-]", "", str(v or "").lower()).replace("×", "x").replace("*", "x")
    return _ALIAS.get(s, DEFAULT_SIZE)


SHEET_W, SHEET_H = 1800, 1200                # 6 x 4 in; the photo printer path turns the sheet to match the 4x6 paper
MARGIN = 30                                  # white margin around the grid of photos (px)
GAP = 12                                     # v2.89: 1mm cutting gap; grid gets a real printer-safe margin, box size unchanged
BORDER = 2                                   # thin border around every photo (px)
BG = {"white": (255, 255, 255), "blue": (214, 232, 250)}
# The dashed guide oval (same as the website's passport maker): the FACE always sits inside it.
OVAL_CX, OVAL_CY, OVAL_H = 0.50, 0.42, 0.56   # oval centre (fraction of photo width / height) and its height (fraction of photo height)


def _noop(*a, **k):
    pass


# ----------------------------------------------------------------------------- background removal
def _cflags():
    return 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW


def _clean_env():
    """Environment for the child python: the frozen .exe (PyInstaller) puts its own python DLL folder on PATH and sets PYTHONHOME etc.
    A child python then loads the .exe's python3xx.dll -> 'Module use of python315.dll conflicts with this version of Python'."""
    env = dict(os.environ)
    for k in list(env):
        if k in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONEXECUTABLE", "PYTHONPLATLIBDIR", "TCL_LIBRARY", "TK_LIBRARY", "_MEIPASS2") or k.startswith("_PYI"):
            env.pop(k, None)
    mp = getattr(sys, "_MEIPASS", "")
    if mp:
        norm = lambda x: os.path.normcase(os.path.abspath(x))
        env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if d and not norm(d).startswith(norm(mp)))
    return env


def _system_python():
    """A real Python interpreter (not the frozen .exe) that can run `-m pip` / rembg."""
    if not getattr(sys, "frozen", False):
        return sys.executable
    for cmd in (["py", "-3.12"], ["py", "-3.11"], ["py", "-3.10"], ["py", "-3.13"], ["py", "-3"], ["python"], ["python3"]):
        exe = shutil.which(cmd[0])
        if exe:
            try:
                r = subprocess.run(cmd + ["-c", "import sys;print(sys.version_info[0])"], capture_output=True, text=True, timeout=20, creationflags=_cflags(), env=_clean_env())
                if r.stdout.strip() == "3":
                    return cmd
            except Exception:
                pass
    return None


def _py_cmd(py):
    return list(py) if isinstance(py, (list, tuple)) else [py]


_MODE = [None]          # cached result of ensure_rembg(): spawning/probing python every order cost ~1 minute
_MODE_FAIL_AT = [0.0]   # failure is cached too (retry at most hourly) so a broken rembg install is not re-attempted per order
_SESS = [None]          # cached in-process rembg session (the model is loaded once, not for every photo)


def ensure_rembg(log=_noop, install=True):
    if _MODE[0] is not None:
        return _MODE[0]
    import time as _time
    if _MODE_FAIL_AT[0] and _time.time() - _MODE_FAIL_AT[0] < 3600:
        return None
    m = _ensure_rembg(log, install)
    if m is not None:
        _MODE[0] = m
    else:
        _MODE_FAIL_AT[0] = _time.time()
    return m


def _ensure_rembg(log=_noop, install=True):
    """-> 'inproc' | ('ext', python_cmd) | None.  Installs rembg once (needs internet) when it is missing."""
    try:
        import rembg  # noqa: F401
        return "inproc"
    except Exception:
        pass
    py = _system_python()
    if not py:
        return None

    def has():
        try:
            r = subprocess.run(_py_cmd(py) + ["-c", "import rembg, onnxruntime, cv2"], capture_output=True, timeout=60, creationflags=_cflags(), env=_clean_env())
            return r.returncode == 0
        except Exception:
            return False
    if has():
        return ("ext", py) if getattr(sys, "frozen", False) else "inproc"
    if install:
        log("   installing rembg + face finder (one time, needs internet, a few minutes)...")
        try:
            r = subprocess.run(_py_cmd(py) + ["-m", "pip", "install", "--upgrade", "rembg", "onnxruntime", "pillow", "opencv-python-headless<5"], capture_output=True, text=True, timeout=1500, creationflags=_cflags(), env=_clean_env())
            if r.returncode != 0:
                log("   rembg install failed: " + (r.stderr or r.stdout).strip()[-200:])
        except Exception as e:
            log(f"   rembg install failed: {e}")
        if has():
            if getattr(sys, "frozen", False):
                return ("ext", py)
            try:
                import importlib; importlib.invalidate_caches(); import rembg  # noqa: F401
                return "inproc"
            except Exception:
                return None
    return None


def _removebg_api(png_bytes, key):
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for name, val in (("size", "auto"), ("format", "png")):
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{val}\r\n'.encode())
    body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="image_file"; filename="photo.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
    body.write(png_bytes); body.write(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request("https://api.remove.bg/v1.0/removebg", data=body.getvalue(), method="POST",
                                 headers={"X-Api-Key": key, "Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read()


def _remove_background_raw(img, log=_noop, removebg_key=""):
    """-> (RGBA image with transparent background, method) ; method 'none' when nothing worked (the original photo is returned)."""
    from PIL import Image
    src = img.convert("RGB")
    buf = io.BytesIO(); src.save(buf, "PNG"); raw = buf.getvalue()
    mode = ensure_rembg(log)
    try:
        if mode == "inproc":
            from rembg import remove, new_session
            if _SESS[0] is None:
                _SESS[0] = new_session(os.environ.get("REMBG_MODEL", "u2net"))
            return Image.open(io.BytesIO(remove(raw, session=_SESS[0]))).convert("RGBA"), "rembg"
        if isinstance(mode, tuple):
            me = os.path.abspath(__file__) if os.path.exists(os.path.abspath(__file__)) else os.path.join(getattr(sys, "_MEIPASS", ""), "passport_sheet.py")
            r = subprocess.run(_py_cmd(mode[1]) + [me, "--rembg-filter"], input=raw, capture_output=True, timeout=180, creationflags=_cflags(), env=_clean_env())
            if r.returncode == 0 and r.stdout:
                return Image.open(io.BytesIO(r.stdout)).convert("RGBA"), "rembg"
            log("   rembg (external python) failed: " + r.stderr.decode("utf-8", "replace").strip()[-160:])
    except Exception as e:
        log(f"   rembg failed: {e}")
    key = removebg_key or os.environ.get("REMOVEBG_API_KEY", "")
    if key:
        try:
            return Image.open(io.BytesIO(_removebg_api(raw, key))).convert("RGBA"), "remove.bg"
        except Exception as e:
            log(f"   remove.bg failed: {e}")
    log("   WARNING: no background remover available (pip install rembg onnxruntime, or set REMOVEBG_API_KEY) - original background kept")
    return src.convert("RGBA"), "none"

def remove_background(img, log=_noop, removebg_key=""):
    """Background removal + v2.89 main-subject isolation: rembg/u2net keeps
    EVERY person, so a background person stayed in the passport photo.
    After removal, keep only the person with the main (largest/central)
    face; other people are cleared to transparent/white."""
    rgba, method = _remove_background_raw(img, log, removebg_key)
    if method != "none":
        try:
            rgba = isolate_main_subject(rgba, log)
        except Exception as e:
            log(f"   main-subject isolation skipped: {e}")
    return rgba, method


def prewarm(log=_noop):
    """Run once when the agent starts (background thread): finds/installs rembg and downloads + loads the model,
    so the first customer does not wait minutes. (Never calls the paid remove.bg API.)"""
    try:
        mode = ensure_rembg(log)
        if mode is None:
            log("   passport background remover: NOT available (original background will be kept)"); return
        if mode == "inproc":
            from rembg import new_session
            _SESS[0] = new_session(os.environ.get("REMBG_MODEL", "u2net"))
        else:
            from PIL import Image
            buf = io.BytesIO(); Image.new("RGB", (96, 96), (200, 200, 200)).save(buf, "PNG")
            me = os.path.abspath(__file__) if os.path.exists(os.path.abspath(__file__)) else os.path.join(getattr(sys, "_MEIPASS", ""), "passport_sheet.py")
            r = subprocess.run(_py_cmd(mode[1]) + [me, "--rembg-filter"], input=buf.getvalue(), capture_output=True, timeout=900, creationflags=_cflags(), env=_clean_env())
            if r.returncode != 0:
                log("   passport prewarm failed: " + r.stderr.decode("utf-8", "replace").strip()[-160:]); return
        log("   passport background remover: ready")
    except Exception as e:
        log("   passport prewarm failed: " + str(e)[:120])


# ----------------------------------------------------------------------------- face / subject centring + auto-upright
_CV = [None]
_CASCADE = [None]


def _cv2():
    """(cv2, numpy) when OpenCV is installed, else None (then the transparency mask is used to find the head)."""
    if _CV[0] is None:
        try:
            import cv2, numpy as np
            _CV[0] = (cv2, np)
        except Exception:
            _CV[0] = False
    return _CV[0] or None


def _face_boxes(rgb):
    """All frontal faces [(x,y,w,h), ...], main subject first (largest,
    with a centrality bonus), duplicates merged. [] without OpenCV."""
    cv = _cv2()
    if not cv:
        return []
    try:
        cv2, np = cv
        if not hasattr(cv2, "CascadeClassifier"):
            return []
        g = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2GRAY)
        g = cv2.equalizeHist(g)
        if _CASCADE[0] is None:
            _CASCADE[0] = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        W = g.shape[1]
        found = []
        for sf, mn in ((1.08, 4), (1.05, 3)):
            f = _CASCADE[0].detectMultiScale(g, sf, mn, minSize=(max(36, W // 16),) * 2)
            for b in (f.tolist() if len(f) else []):
                x, y, w, h = (int(v) for v in b)
                if any(abs(x - a[0]) < 0.35 * w and abs(y - a[1]) < 0.35 * h for a in found):
                    continue
                found.append((x, y, w, h))
            if found:
                break
        cx = W / 2.0
        found.sort(key=lambda b: b[2] * b[3] * (1.25 - min(0.75, abs(b[0] + b[2] / 2 - cx) / max(W, 1))), reverse=True)
        return found
    except Exception:
        return []


def _face_box(rgb):
    """(x, y, w, h) of the main face with OpenCV when it is installed, else None."""
    boxes = _face_boxes(rgb)
    return boxes[0] if boxes else None


def _other_faces(faces):
    mx, my, mw, mh = faces[0]
    mcx, mcy = mx + mw / 2.0, my + mh / 2.0
    out = []
    for (x, y, w, h) in faces[1:]:
        cx, cy = x + w / 2.0, y + h / 2.0
        # Ignore false detections on the main body (shirt print etc.):
        # a real background person is smaller, off to the side, head level.
        if w * h > 0.8 * mw * mh:
            continue
        if abs(cx - mcx) < 0.62 * mw:
            continue
        if abs(cy - mcy) > 1.35 * mh:
            continue
        out.append((x, y, w, h))
    return out


def _isolate_grabcut(rgba, faces, others, log=_noop):
    """GrabCut inside the rembg alpha: colour-aware separation of touching
    people. Sure-FG = main face/hair/torso; sure-BG = outside rembg alpha,
    other faces/torsos (shifted away from the main subject so the ellipse
    cannot eat the main shoulder), far edges above the shoulders, and
    outside a widening silhouette cap (profile people Haar misses).
    Afterwards only the component holding the main face is kept, which
    drops disconnected remnants (a background hand, etc.)."""
    import cv2
    import numpy as np
    from PIL import Image
    W, H = rgba.size
    mx, my, mw, mh = faces[0]
    mcx = mx + mw / 2.0
    arr = np.array(rgba.convert("RGB"))
    alpha = np.array(rgba.split()[3])
    mask = np.full((H, W), cv2.GC_BGD, np.uint8)
    mask[alpha >= 40] = cv2.GC_PR_FGD
    cv2.ellipse(mask, (int(mcx), int(my + mh / 2)), (int(.42 * mw), int(.5 * mh)), 0, 0, 360, cv2.GC_FGD, -1)
    cv2.ellipse(mask, (int(mcx), int(my - .05 * mh)), (int(.55 * mw), int(.38 * mh)), 0, 0, 360, cv2.GC_FGD, -1)
    cv2.ellipse(mask, (int(mcx), int(my + 2.15 * mh)), (int(.78 * mw), int(.68 * mh)), 0, 0, 360, cv2.GC_FGD, -1)
    for (x, y, w, h) in others:
        cx = x + w / 2.0
        away = 1.0 if cx >= mcx else -1.0
        cv2.ellipse(mask, (int(cx), int(y + h / 2)), (int(.58 * w), int(.62 * h)), 0, 0, 360, cv2.GC_BGD, -1)
        # torso seed pushed away from the main subject + narrower, so it
        # marks the other body without carving the main shoulder
        cv2.ellipse(mask, (int(cx + away * .42 * w), int(y + 2.1 * h)), (int(.62 * w), int(1.35 * h)), 0, 0, 360, cv2.GC_BGD, -1)
    edge_y = max(0, min(H, int(my + 2.2 * mh)))
    mask[:edge_y, :4] = cv2.GC_BGD
    mask[:edge_y, -4:] = cv2.GC_BGD
    yy, xx = np.mgrid[0:H, 0:W]
    t = np.clip((yy - my) / (1.8 * mh), 0, 1)
    # silhouette cap as PROBABLE background (soft): a hard cap cuts the
    # shoulders square; soft lets GrabCut keep the natural shoulder
    # slope while still pushing background people out. Far outside the
    # cap is sure background.
    mask[np.abs(xx - mcx) > mw * (0.70 + 0.50 * t)] = cv2.GC_PR_BGD
    mask[np.abs(xx - mcx) > mw * (1.05 + 0.55 * t)] = cv2.GC_BGD
    # foreground beside the head / above the shoulder line, well away
    # from the centre, is another person (hand/arm/profile Haar missed)
    mask[(yy < my + 1.5 * mh) & (np.abs(xx - mcx) > 0.74 * mw)] = cv2.GC_PR_BGD
    mask[(yy < my + 1.35 * mh) & (np.abs(xx - mcx) > 0.92 * mw)] = cv2.GC_BGD
    # re-assert main sure-FG last (cap/other seeds must not erase the face)
    cv2.ellipse(mask, (int(mcx), int(my + mh / 2)), (int(.40 * mw), int(.46 * mh)), 0, 0, 360, cv2.GC_FGD, -1)
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    cv2.grabCut(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), mask, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1, 0).astype(np.uint8)
    fg[alpha < 40] = 0
    # keep only the component that holds the main face
    n, lab = cv2.connectedComponents(fg, connectivity=8)
    if n > 1:
        face_lab = lab[max(0, my):my + mh, max(0, mx):mx + mw]
        vals, counts = np.unique(face_lab[face_lab > 0], return_counts=True)
        if len(vals):
            fg = (lab == vals[int(np.argmax(counts))]).astype(np.uint8)
    # neck/head-side remnants: foreground beside the neck or above the
    # hairline, away from the centre, is the background person peeking
    # out (chin/hand tip) - the main neck/collar stays within 0.58 mw
    _r = arr[:, :, 0].astype(int); _g = arr[:, :, 1].astype(int); _b = arr[:, :, 2].astype(int)
    _skin = (_r > _g) & (_g > _b) & ((_r - _b) > 28) & (_r > 70)
    fg[(yy > my + 0.65 * mh) & (yy < my + 1.6 * mh) & (np.abs(xx - mcx) > 0.46 * mw) & _skin] = 0
    fg[(yy < my) & (np.abs(xx - mcx) > 0.52 * mw)] = 0
    # break thin spikes (hand tip / hairline fragment) then keep the
    # main-face component again
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab = cv2.connectedComponents(fg, connectivity=8)
    if n > 1:
        face_lab = lab[max(0, my):my + mh, max(0, mx):mx + mw]
        vals, counts = np.unique(face_lab[face_lab > 0], return_counts=True)
        if len(vals):
            fg = (lab == vals[int(np.argmax(counts))]).astype(np.uint8)
    # close small holes/notches inside the kept silhouette
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    fg[alpha < 40] = 0
    # shoulder notch fill: where the other body carved a bite out of
    # the shoulder slope, extend the shirt edge colour to the smoothed
    # silhouette extent (never beyond it, never above the shoulders)
    out_rgb = arr.copy()
    y0, y1 = int(my + 1.6 * mh), min(H, int(my + 3.4 * mh))
    if y1 > y0 + 10:
        ext_l = np.full(H, -1); ext_r = np.full(H, -1)
        for y in range(y0, y1):
            xs = np.flatnonzero(fg[y])
            if len(xs):
                ext_l[y], ext_r[y] = xs[0], xs[-1]
        for ext, side in ((ext_l, -1), (ext_r, 1)):
            sm = ext.copy()
            for y in range(y0, y1):
                win = ext[max(y0, y - 18):y + 19]
                win = win[win >= 0]
                if len(win):
                    sm[y] = int(np.median(win))
            for y in range(y0, y1):
                if ext[y] < 0:
                    continue
                gap = (sm[y] - ext[y]) * side
                if 2 < gap <= 0.20 * mw:
                    xa, xb = (sm[y], ext[y]) if side < 0 else (ext[y], sm[y])
                    edge = out_rgb[y, ext[y]]
                    out_rgb[y, xa:xb + 1] = edge
                    fg[y, xa:xb + 1] = 1
    removed = int(((alpha >= 40) & (fg == 0)).sum())
    if not removed:
        return rgba
    out = np.dstack([out_rgb, np.array(rgba)[:, :, 3]])
    out[fg == 0, 3] = 0
    log(f"   background people cleared: kept main subject only ({len(others)} other face(s), {removed} px removed)")
    return Image.fromarray(out)


def isolate_main_subject(rgba, log=_noop):
    """v2.89: keep ONLY the main person in a background-removed RGBA.
    u2net keeps every person; GrabCut (colour-aware) separates touching
    bodies, geodesic partition is the fallback when OpenCV is missing.
    No face found = unchanged (never guess)."""
    if rgba.mode != "RGBA" or not _has_mask(rgba):
        return rgba
    faces = _face_boxes(rgba.convert("RGB"))
    if not faces:
        return rgba
    others = _other_faces(faces)
    try:
        return _isolate_grabcut(rgba, faces, others, log)
    except Exception as e:
        log(f"   grabcut isolation unavailable ({str(e)[:80]}), geodesic fallback")
        return _isolate_geodesic(rgba, faces, others, log)


def _isolate_geodesic(rgba, faces, others, log=_noop):
    """v2.89: keep ONLY the main person in a background-removed RGBA.

    u2net keeps every person and touching bodies merge into one alpha
    component, so component filtering alone cannot separate them. This
    seeds a geodesic (through-alpha) partition: main face+torso versus
    every other face+torso and far edge foreground, then clears every
    pixel not won by the main subject. No face found = unchanged."""
    from collections import deque
    if rgba.mode != "RGBA" or not _has_mask(rgba):
        return rgba
    W, H = rgba.size
    mx, my, mw, mh = faces[0]
    mcx, mcy = mx + mw / 2.0, my + mh / 2.0
    alpha = bytearray(rgba.split()[3].tobytes())
    mask = bytearray(1 if v >= 40 else 0 for v in alpha)
    if not any(mask):
        return rgba
    lab = bytearray(W * H)
    q = deque()

    def seed(x, y, v):
        if 0 <= x < W and 0 <= y < H:
            i = y * W + x
            if mask[i] and not lab[i]:
                lab[i] = v
                q.append(i)

    def ellipse(cx, cy, rx, ry, v):
        rx, ry = max(4.0, rx), max(4.0, ry)
        for y in range(max(0, int(cy - ry)), min(H, int(cy + ry) + 1)):
            t = 1.0 - ((y - cy) / ry) ** 2
            if t < 0:
                continue
            dx = rx * (t ** 0.5)
            for x in range(max(0, int(cx - dx)), min(W, int(cx + dx) + 1)):
                seed(x, y, v)

    ellipse(mcx, mcy, 0.38 * mw, 0.44 * mh, 1)                    # main face
    ellipse(mcx, my + 2.05 * mh, 0.82 * mw, 0.72 * mh, 1)         # main shoulders/torso
    for (x, y, w, h) in others:
        ellipse(x + w / 2.0, y + h / 2.0, 0.42 * w, 0.48 * h, 2)
        ellipse(x + w / 2.0, y + 2.1 * h, 0.72 * w, 1.35 * h, 2)
    # Foreground touching the far left/right edge above the main
    # shoulders is another person (e.g. a profile face Haar missed).
    edge_y = int(my + 2.2 * mh)
    for y in range(max(0, min(H, edge_y))):
        for x in (0, 1, 2, 3, W - 4, W - 3, W - 2, W - 1):
            if abs(x - mcx) > 1.15 * mw:
                seed(x, y, 2)
    if not q:
        return rgba
    while q:
        i = q.popleft()
        v = lab[i]
        x = i % W
        if x > 0 and mask[i - 1] and not lab[i - 1]:
            lab[i - 1] = v; q.append(i - 1)
        if x < W - 1 and mask[i + 1] and not lab[i + 1]:
            lab[i + 1] = v; q.append(i + 1)
        if i >= W and mask[i - W] and not lab[i - W]:
            lab[i - W] = v; q.append(i - W)
        if i < W * (H - 1) and mask[i + W] and not lab[i + W]:
            lab[i + W] = v; q.append(i + W)
    removed = 0
    cap_y = my + 1.55 * mh
    for y in range(H):
        row = y * W
        for x in range(W):
            i = row + x
            if not mask[i]:
                continue
            # Silhouette cap: hair/ears ~0.72 face widths from centre,
            # shoulders ~1.14. Anything wider is another person peeking
            # from behind (profile faces Haar cannot see), even when the
            # geodesic partition gave it to the main subject.
            t = min(1.0, max(0.0, (y - my) / (1.8 * mh)))
            if lab[i] != 1 or abs(x - mcx) > mw * (0.74 + 0.40 * t):
                if alpha[i]:
                    removed += 1
                alpha[i] = 0
    if removed:
        log(f"   background people cleared: kept main subject only ({len(others)} other face(s), {removed} px removed)")
        out = rgba.copy()
        from PIL import Image
        out.putalpha(Image.frombytes("L", (W, H), bytes(alpha)))
        return out
    return rgba


def _has_mask(rgba):
    return rgba.getextrema()[3][0] < 250                   # a real transparency mask exists only after background removal


def _subject_head(alpha):
    """From the transparency mask: (cx, head_top, head_h) of the person's head, or None."""
    bbox = alpha.point(lambda v: 255 if v > 40 else 0).getbbox()
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    hh = y1 - y0
    band = alpha.crop((x0, y0 + int(hh * 0.04), x1, y0 + int(hh * 0.22))).point(lambda v: 255 if v > 40 else 0).getbbox()   # head rows (above the shoulders)
    if band:
        bx0, _, bx1, _ = band
        head_w = bx1 - bx0
        cx = x0 + (bx0 + bx1) / 2
    else:
        head_w, cx = (x1 - x0) * 0.5, (x0 + x1) / 2
    head_h = min(head_w * 1.38, hh)
    return cx, y0, head_h


def _rot(im, k):
    """k quarter turns counter-clockwise (lossless)."""
    return im.rotate(90 * (k % 4), expand=True) if k % 4 else im


def _upright_score(alpha):
    """> 0 when the narrow end of the person (head) is at the top and the wide end (shoulders) at the bottom."""
    bb = alpha.point(lambda v: 255 if v > 40 else 0).getbbox()
    if not bb:
        return None
    g = alpha.point(lambda v: 255 if v > 40 else 0).crop(bb).resize((32, 32))
    px = g.tobytes()
    rows = [sum(1 for b in px[r * 32:(r + 1) * 32] if b > 127) / 32.0 for r in range(32)]
    return sum(rows[-10:]) / 10.0 - sum(rows[:10]) / 10.0


def detect_rotation(geo, log=_noop):
    """Quarter turns (counter-clockwise) that make the person upright; 0 = already upright.
    1) OpenCV face detection on the 4 rotations (best when installed: pip install opencv-python-headless)
    2) otherwise the shape of the background-removed person: head (narrow) must be on top, shoulders (wide) at the bottom."""
    if _cv2():
        rgb = geo.convert("RGB")
        areas = []
        for k in range(4):
            b = _face_box(_rot(rgb, k))
            areas.append(b[2] * b[3] if b else 0)
        best = max(range(4), key=lambda k: (areas[k], k == 0))
        if areas[best] > 0:
            return 0 if (best != 0 and areas[best] <= areas[0] * 1.3) else best
    if _has_mask(geo):
        al = geo.split()[3]
        sc = [_upright_score(_rot(al, k)) for k in range(4)]
        if None not in sc:
            best = max(range(4), key=lambda k: (sc[k], k == 0))
            if best != 0 and sc[best] - sc[0] > 0.25:
                return best
    return 0


def _head_oval(geo):
    """-> (cx, cy, oval_h) in geo's pixels: where the guide oval has to be (centre and height) so that it holds the face, or None."""
    H = geo.size[1]
    face = _face_box(geo.convert("RGB"))
    if face:
        fx, fy, fw, fh = face
        o = (fx + fw / 2, fy + 0.34 * fh, 1.62 * fh)
    elif _has_mask(geo):
        h = _subject_head(geo.split()[3])
        o = (h[0], h[1] + 0.63 * h[2], 0.95 * h[2]) if h else None
    else:
        o = None
    return o if o and 0.08 * H <= o[2] <= 1.2 * H else None


def smart_crop(full, geo, bg_rgb, pw, ph):
    """Crops `full` (RGBA, full resolution) to pw x ph so that the face sits inside the guide oval
    (oval centre at OVAL_CX / OVAL_CY of the photo, oval height = OVAL_H of the photo height). `geo` is the small RGBA the face was measured on.
    Where the picture is too tight the missing part is filled with the background colour."""
    from PIL import Image
    W, H = full.size
    s = W / float(geo.size[0])
    o = _head_oval(geo)
    if o:
        cx, cy, oh = o[0] * s, o[1] * s, o[2] * s
    else:                                                                              # nothing to go on: centred, face a little above the middle
        c = min(H, W * ph / pw)
        cx, cy, oh = W / 2, max(0.0, (H - c) / 2) + OVAL_CY * c, OVAL_H * c
    ch = oh / OVAL_H
    cw = ch * pw / ph
    L, T = cx - OVAL_CX * cw, cy - OVAL_CY * ch
    R, B = L + cw, T + ch
    canvas = Image.new("RGB", (W, H), bg_rgb); canvas.paste(full, (0, 0), full)        # solid background first
    if L >= 0 and T >= 0 and R <= W and B <= H:
        return canvas.crop((int(round(L)), int(round(T)), int(round(R)), int(round(B)))).resize((pw, ph), Image.LANCZOS)
    out = Image.new("RGB", (pw, ph), bg_rgb)
    ix0, iy0, ix1, iy1 = max(0, int(round(L))), max(0, int(round(T))), min(W, int(round(R))), min(H, int(round(B)))
    if ix1 > ix0 and iy1 > iy0:
        k = pw / cw
        part = canvas.crop((ix0, iy0, ix1, iy1)).resize((max(1, int(round((ix1 - ix0) * k))), max(1, int(round((iy1 - iy0) * k)))), Image.LANCZOS)
        out.paste(part, (int(round((ix0 - L) * k)), int(round((iy0 - T) * k))))
    return out


# ----------------------------------------------------------------------------- sheets
def _frame(photo):
    from PIL import ImageDraw
    p = photo.copy(); d = ImageDraw.Draw(p)
    d.rectangle((0, 0, p.size[0] - 1, p.size[1] - 1), outline=(190, 190, 190), width=BORDER)   # thin clean border = cutting guide
    return p


def _layout(size):
    """Best sheet (landscape or portrait 4x6) for this photo size -> dict(sw, sh, cols, rows, per, full)."""
    pw, ph = SIZES[size]["w"], SIZES[size]["h"]
    if size == "4x6":                                                                  # one full-bleed photo = one whole 4x6 print
        return {"full": True, "sw": pw, "sh": ph, "cols": 1, "rows": 1, "per": 1}
    best = None
    for sw, sh in ((SHEET_W, SHEET_H), (SHEET_H, SHEET_W)):
        cols, rows = (sw - 2 * MARGIN + GAP) // (pw + GAP), (sh - 2 * MARGIN + GAP) // (ph + GAP)
        if cols >= 1 and rows >= 1 and (best is None or cols * rows > best["per"]):
            best = {"full": False, "sw": sw, "sh": sh, "cols": cols, "rows": rows, "per": cols * rows}
    return best


def split_counts(n, per=8):
    """per=8: 12 photos -> [6, 6] (even sheets), 8 -> [8], 6 -> [6], 20 -> [7, 7, 6]."""
    n = max(1, int(n)); sheets = -(-n // per); base, extra = divmod(n, sheets)
    return [base + (1 if i < extra else 0) for i in range(sheets)]


def make_sheets(photo, counts, outdir, lay):
    from PIL import Image
    pw, ph = photo.size
    cols, sw, sh = lay["cols"], lay["sw"], lay["sh"]
    if lay["full"]:
        sw, sh = pw, ph   # V2.73 full photo may be landscape (1800x1200)
    gw = cols * pw + (cols - 1) * GAP; gh = lay["rows"] * ph + (lay["rows"] - 1) * GAP
    ox, oy = (sw - gw) // 2, (sh - gh) // 2
    one = photo if lay["full"] else _frame(photo)
    paths, made = [], {}
    for si, n in enumerate(counts, 1):
        if n in made:                                                                  # identical sheet: build and save it once
            paths.append(made[n]); continue
        sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
        for k in range(n):
            r, c = divmod(k, cols)
            sheet.paste(one, (ox + c * (pw + GAP), oy + r * (ph + GAP)))
        p = os.path.join(outdir, f"passport_sheet_{si}.png")
        sheet.save(p, "PNG", dpi=(DPI, DPI)); made[n] = p; paths.append(p)
    return paths


def _full_photo(img):
    """4x6 full photo with the ORIGINAL background: cover-crop the whole picture
    to the 4x6 frame (orientation follows the photo), no border, no face oval."""
    from PIL import Image
    pw, ph = (1800, 1200) if img.width > img.height else (1200, 1800)
    scale = max(pw / img.width, ph / img.height)
    resized = img.resize((max(pw, round(img.width * scale)), max(ph, round(img.height * scale))), Image.LANCZOS)
    x = (resized.width - pw) // 2; y = (resized.height - ph) // 2
    return resized.crop((x, y, x + pw, y + ph))


def build_passport_sheets(src_path, copies, outdir, bg="white", log=_noop, removebg_key="", size=DEFAULT_SIZE, remove_bg=None):
    """-> list of sheet PNG paths (300 DPI, 6x4 in or 4x6 in), `copies` photos in total, in the chosen `size`.
    remove_bg: None = default (passport sizes remove, 4x6 full photo keeps the
    original background); True = remove (customer asked); passport sizes
    always remove, whatever is passed."""
    from PIL import Image, ImageOps
    size = normalize_size(size); spec = SIZES[size]; pw, ph = spec["w"], spec["h"]
    os.makedirs(outdir, exist_ok=True)
    img = ImageOps.exif_transpose(Image.open(src_path)).convert("RGB")
    if max(img.size) > 3000:                                   # plenty for a 4x6 print; keeps memory small
        img.thumbnail((3000, 3000))
    if size == "4x6" and remove_bg is not True:                # V2.73 default: original background stays
        photo = _full_photo(img)
        lay = _layout(size)
        log(f"   4x6 full photo ready: original background kept; {copies} print(s)")
        return make_sheets(photo, split_counts(copies, lay["per"]), outdir, lay)
    small = img.copy()
    if max(small.size) > 1280:                                 # the remover / face finder only need a small picture (10x faster)
        small.thumbnail((1280, 1280))
    geo, method = remove_background(small, log, removebg_key)  # 1) background ALWAYS removed
    k = detect_rotation(geo, log)                              # 2) upside-down / sideways photo -> upright
    if k:
        log(f"   photo was turned {k * 90} deg - set upright automatically")
        geo, img = _rot(geo, k), _rot(img, k)
    full = img.convert("RGBA")
    full.putalpha(geo.split()[3].resize(img.size, Image.BICUBIC))
    photo = smart_crop(full, geo, BG.get(bg, BG["white"]), pw, ph)   # 3) face inside the guide oval, crop in the chosen size
    lay = _layout(size)
    log(f"   passport photo ready: {spec['label']} (background: {method}); {copies} photo(s) on {len(split_counts(copies, lay['per']))} sheet(s)")
    return make_sheets(photo, split_counts(copies, lay["per"]), outdir, lay)



def _alpha_coverage(rgba):
    """Fraction of pixels that are subject (alpha > 40). ~0 = rembg found
    nothing (alpha all-zero -> blank white photo, Rajesh 2026-12-26);
    ~1 = background was not removed at all."""
    if rgba.mode != "RGBA":
        return 1.0
    hist = rgba.split()[3].histogram()
    total = rgba.size[0] * rgba.size[1]
    return (sum(hist[41:]) / total) if total else 0.0


def cert_photo_white(rgba):
    """V2.76: RGBA cut-out -> (white-bg JPEG bytes, '') or (None, reason).
    A blank/black result is a FAILURE (caller falls back to the original
    photo with a warning), never a white-bg success claim."""
    from PIL import Image, ImageStat
    if rgba.mode != "RGBA":
        rgba = rgba.convert("RGBA")
    cov = _alpha_coverage(rgba)
    if cov < 0.02:
        return None, f"cert-photo: subject alpha coverage {cov:.1%} (<2%) - background remove blank/failed"
    if cov > 0.98:
        return None, f"cert-photo: subject alpha coverage {cov:.1%} (>98%) - background not removed"
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    out = Image.alpha_composite(white, rgba).convert("RGB")
    gray = out.convert("L")
    stddev = ImageStat.Stat(gray).stddev[0]
    hist = gray.histogram()
    total = out.size[0] * out.size[1]
    pct_white = 100.0 * sum(hist[246:]) / total
    pct_black = 100.0 * sum(hist[:16]) / total
    if stddev < 5 or pct_white > 97 or pct_black > 85:
        return None, (f"cert-photo: output blank/black (stddev {stddev:.1f}, "
                      f"white {pct_white:.0f}%, black {pct_black:.0f}%)")
    # V2.76: actually-white gate - top corners near-white (>240) and most of
    # the border white (shoulders may touch the bottom corners), subject kept.
    w, h = out.size
    patch = max(3, int(min(w, h) * 0.06))
    def _corner_white(cx, cy):
        px = out.crop((cx, cy, cx + patch, cy + patch)).resize((1, 1)).getpixel((0, 0))
        return min(px) > 240, px
    tl_ok, tl = _corner_white(0, 0)
    tr_ok, tr = _corner_white(w - patch, 0)
    if not (tl_ok and tr_ok):
        return None, f"cert-photo: top corners not white (TL {tl}, TR {tr}) - background not removed"
    ring = max(2, int(min(w, h) * 0.03))
    border = [out.crop((0, 0, w, ring)), out.crop((0, h - ring, w, h)),
              out.crop((0, 0, ring, h)), out.crop((w - ring, 0, w, h))]
    bw = bn = 0
    for strip in border:
        hist = strip.convert("L").histogram()
        bw += sum(hist[241:]); bn += strip.size[0] * strip.size[1]
    if bn and bw / bn < 0.55:
        return None, f"cert-photo: border only {bw / bn:.0%} white - background not removed"
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92)
    return buf.getvalue(), ""


if __name__ == "__main__":
    if "--cert-photo-filter" in sys.argv:
        # V2.76 certificate photo: stdin image -> stdout JPEG on WHITE background,
        # through the same ensure_rembg route as passport photos (clean env,
        # system-Python discovery, one-time install, remove.bg fallback).
        # Exit 3 when no background remover worked OR the result is blank/black
        # (alpha coverage / variance gate in cert_photo_white) - the caller
        # then falls back to the original photo with a truthful warning.
        _log = lambda *a: print(*a, file=sys.stderr)
        try:
            from PIL import Image
        except Exception:
            # V2.76: a system Python without Pillow used to crash here before
            # the one-time rembg install (which also installs pillow) could
            # run. Install first, then retry the import once.
            _log("cert-photo: Pillow missing in this Python - running one-time rembg/pillow install")
            ensure_rembg(_log)
            try:
                import importlib; importlib.invalidate_caches()
                from PIL import Image
            except Exception as e:
                print(f"cert-photo: Pillow unavailable in this Python ({e})", file=sys.stderr)
                sys.exit(3)
        _img = Image.open(io.BytesIO(sys.stdin.buffer.read()))
        _rgba, _method = remove_background(_img, _log, os.environ.get("REMOVEBG_API_KEY", ""))
        if _method == "none":
            print("cert-photo: no background remover available", file=sys.stderr)
            sys.exit(3)
        _jpg, _why = cert_photo_white(_rgba)
        if _jpg is None:
            print(_why, file=sys.stderr)
            sys.exit(3)
        sys.stdout.buffer.write(_jpg)
    elif "--rembg-filter" in sys.argv:                          # stdin: image bytes -> stdout: PNG with transparent background
        from rembg import remove, new_session
        from PIL import Image as _Im
        _out = _Im.open(io.BytesIO(remove(sys.stdin.buffer.read(), session=new_session(os.environ.get("REMBG_MODEL", "u2net"))))).convert("RGBA")
        try:
            _out = isolate_main_subject(_out, lambda *a: print(*a, file=sys.stderr))
        except Exception:
            pass
        _buf = io.BytesIO(); _out.save(_buf, "PNG"); sys.stdout.buffer.write(_buf.getvalue())
    elif len(sys.argv) >= 4:
        bgc = sys.argv[sys.argv.index("--bg") + 1] if "--bg" in sys.argv else "white"
        sz = sys.argv[sys.argv.index("--size") + 1] if "--size" in sys.argv else DEFAULT_SIZE
        rb = True if "--remove-bg" in sys.argv else (False if "--keep-bg" in sys.argv else None)
        print(json.dumps(build_passport_sheets(sys.argv[1], int(sys.argv[2]), sys.argv[3], bgc, print, "", sz, rb)))
    else:
        print(__doc__)
