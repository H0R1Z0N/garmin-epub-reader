#!/usr/bin/env python3
"""
HNT-Reader companion app (Linux).

Pipeline, in one tool:
  1. CLEAN  -- recursively scan an "original" ebook folder (any depth) for
               .epub files; for each, strip every image and transliterate all
               text to pure ASCII (the Instinct Crossover font has no Unicode).
               Cleaned epubs land in  <work>/cleaned/.
  2. BAKE   -- run epub2ciq.py on the cleaned folder -> Connect IQ project.
  3. BUILD  -- compile a developer-signed, release .prg (monkeyc -O2).
  4. DEPLOY -- mount the watch, copy HNTREAD.PRG into GARMIN/Apps, unmount;
               back up the .prg + sources to durable storage.

Usage:
  hnt_reader.py --gui                       # window
  hnt_reader.py /path/to/ebooks             # convert+build+deploy
  hnt_reader.py /path/to/ebooks --no-deploy # stop after build
  hnt_reader.py --clean-only /path/to/ebooks
"""
import sys, os, re, io, zipfile, shutil, subprocess, argparse

HERE   = os.path.dirname(os.path.abspath(__file__))
def _find_sdk():
    import glob
    e = os.environ.get("CIQ_SDK")
    if e:
        return e
    c = sorted(glob.glob(os.path.expanduser("~/.Garmin/ConnectIQ/Sdks/connectiq-sdk-*")))
    return c[-1] if c else ""

SDK    = _find_sdk()                      # or set CIQ_SDK=/path/to/connectiq-sdk
KEY    = os.environ.get("CIQ_KEY", os.path.expanduser("~/.garmin/developer_key.der"))
PROJ   = os.path.join(HERE, "proj")
PRG    = os.path.join(HERE, "HNT-Reader.prg")
WORK   = os.path.join(HERE, "work")
CLEANED = os.path.join(WORK, "cleaned")
EPUB2CIQ = os.path.join(HERE, "epub2ciq.py")
DUR    = "/media/SteamHDDB/Garmin_Instinct_Crossover"

sys.path.insert(0, HERE)
from epub2ciq import to_ascii, read_epub, chunk   # shared conversion logic

IMG_EXT  = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".bmp", ".webp",
            ".tif", ".tiff", ".ico", ".jp2"}
TEXT_EXT = {".xhtml", ".html", ".htm", ".xml", ".opf", ".ncx", ".css", ".txt"}

# --------------------------------------------------------------- clean an epub
def _img_marker(m):
    tag = m.group(0)
    s = re.search(r'(?:src|href|xlink:href)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
    name = os.path.basename(s.group(1).split("?")[0]) if s else "image"
    return "<p>[IMG: %s - Cannot display]</p>" % (name or "image")

def _strip_html_images(txt):
    txt = re.sub(r'<img\b[^>]*?>', _img_marker, txt, flags=re.I)
    txt = re.sub(r'</img\s*>', '', txt, flags=re.I)
    txt = re.sub(r'<image\b[^>]*?/?>', _img_marker, txt, flags=re.I)
    return txt

def _strip_opf_images(txt):
    # drop manifest entries for image resources we no longer ship
    return re.sub(r'<item\b[^>]*media-type\s*=\s*"image/[^"]*"[^>]*/>\s*',
                  '', txt, flags=re.I)

def clean_epub(src, dst):
    """Write an image-free, ASCII-only copy of `src` epub to `dst`."""
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        with zipfile.ZipFile(dst, "w") as out:
            # epub spec: 'mimetype' must be first and stored uncompressed
            out.writestr("mimetype", "application/epub+zip",
                         compress_type=zipfile.ZIP_STORED)
            for n in names:
                if n == "mimetype":
                    continue
                if n.endswith("/"):
                    continue
                ext = os.path.splitext(n)[1].lower()
                if ext in IMG_EXT:
                    continue                      # drop the picture entirely
                data = z.read(n)
                if ext in TEXT_EXT:
                    t = to_ascii(data.decode("utf-8", "replace"))
                    if ext in (".xhtml", ".html", ".htm"):
                        t = _strip_html_images(t)
                    elif ext == ".opf":
                        t = _strip_opf_images(t)
                    data = t.encode("ascii", "ignore")
                out.writestr(n, data, compress_type=zipfile.ZIP_DEFLATED)

def scan(og):
    hits = []
    for root, _dirs, files in os.walk(og):
        for f in files:
            if f.lower().endswith(".epub"):
                hits.append(os.path.join(root, f))
    return sorted(hits)

def safe_stem(p):
    s = os.path.splitext(os.path.basename(p))[0]
    return re.sub(r'[^A-Za-z0-9._-]+', '_', s)[:40] or "book"

# ------------------------------------------------------------------- pipeline
def run_clean(og, log=print):
    books = scan(og)
    if not books:
        log("!! no .epub found under %s" % og); return []
    if os.path.isdir(CLEANED):
        shutil.rmtree(CLEANED)
    os.makedirs(CLEANED)
    done = []
    for i, src in enumerate(books):
        dst = os.path.join(CLEANED, "%03d_%s.epub" % (i, safe_stem(src)))
        try:
            clean_epub(src, dst)
            done.append(dst)
            log("  cleaned  %s" % os.path.relpath(src, og))
        except Exception as e:
            log("  SKIP (bad epub) %s: %s" % (os.path.relpath(src, og), e))
    log(">> cleaned %d/%d book(s) -> %s" % (len(done), len(books), CLEANED))
    return done

def run_bake(log=print):
    log(">> baking into Connect IQ project")
    r = subprocess.run([sys.executable, "-I", EPUB2CIQ, CLEANED, PROJ],
                       capture_output=True, text=True)
    log(r.stdout.rstrip())
    if r.returncode != 0:
        log(r.stderr.rstrip()); raise RuntimeError("bake failed")

def run_build(log=print):
    log(">> building (dev-signed, release, -O2)")
    mc = os.path.join(SDK, "bin", "monkeyc")
    r = subprocess.run([mc, "-d", "instinctcrossover", "-f",
                        os.path.join(PROJ, "monkey.jungle"),
                        "-o", PRG, "-y", KEY, "-r", "-O2"],
                       capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    log(out)
    if "BUILD SUCCESSFUL" not in out:
        raise RuntimeError("BUILD FAILED -- watch left untouched")
    log(">> built %d bytes" % os.path.getsize(PRG))

def _watch_dev():
    r = subprocess.run(["lsblk", "-o", "NAME,LABEL", "-pnr"],
                       capture_output=True, text=True)
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "GARMIN":
            return parts[0]
    return None

def run_deploy(log=print):
    dev = _watch_dev()
    if not dev:
        log("!! watch not found (plug it in, mass-storage mode)"); return False
    mp = subprocess.run(["lsblk", "-no", "MOUNTPOINT", dev],
                        capture_output=True, text=True).stdout.strip().splitlines()
    mnt = mp[0] if mp and mp[0] else None
    mounted_by_us = False
    if not mnt:
        log(">> mounting %s" % dev)
        r = subprocess.run(["udisksctl", "mount", "-b", dev],
                           capture_output=True, text=True)
        m = re.search(r" at (.+?)\.?\s*$", r.stdout.strip())
        if not m:
            log(r.stdout + r.stderr); log("!! mount failed"); return False
        mnt = m.group(1); mounted_by_us = True
    vol = os.path.join(mnt, "GARMIN")
    try:
        if not os.path.isdir(os.path.join(vol, "Apps")):
            log("!! no GARMIN/Apps at %s" % vol); return False
        shutil.copyfile(PRG, os.path.join(vol, "Apps", "HNTREAD.PRG"))
        subprocess.run(["sync"])
        log(">> PUSHED HNTREAD.PRG to the watch")
        # durable backups
        os.makedirs(os.path.join(DUR, "built_apps"), exist_ok=True)
        shutil.copyfile(PRG, os.path.join(DUR, "built_apps", "HNT-Reader.prg"))
        rdir = os.path.join(DUR, "source_projects", "reader")
        os.makedirs(rdir, exist_ok=True)
        for f in ("hnt_reader.py", "epub2ciq.py"):
            shutil.copyfile(os.path.join(HERE, f), os.path.join(rdir, f))
        return True
    finally:
        subprocess.run(["sync"])
        if mounted_by_us:
            subprocess.run(["udisksctl", "unmount", "-b", dev],
                           capture_output=True, text=True)
            log(">> unmounted")

import hashlib
def nice_name(s):
    t = to_ascii(s)
    t = re.sub(r'[\[\{][^\]\}]*[\]\}]', '', t)   # drop [tags] {tags}
    t = re.sub(r'\s+', ' ', t).strip(" -_")
    return t or to_ascii(s) or "Book"

def slugify(s):
    t = re.sub(r'[^A-Za-z0-9]+', '_', nice_name(s)).strip('_')
    return (t[:40] or "book")

CAP_PARTS = 150          # pre-wrapped line arrays are heavier: keep .prg <= ~1.2MB (proven-safe), < 254 resources

def _write_identity(id_seed, disp):
    appid = hashlib.md5(id_seed.encode()).hexdigest()   # 32 hex, stable per app
    disp_xml = disp.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    with open(os.path.join(PROJ, "resources", "strings", "strings.xml"), "w") as f:
        f.write('<strings><string id="AppName">%s</string></strings>\n' % disp_xml)
    with open(os.path.join(PROJ, "manifest.xml"), "w") as f:
        f.write('<?xml version="1.0"?>\n'
          '<iq:manifest xmlns:iq="http://www.garmin.com/xml/connectiq" version="3">\n'
          '  <iq:application entry="App" id="%s"\n'
          '      launcherIcon="@Drawables.LauncherIcon" name="@Strings.AppName"\n'
          '      minApiLevel="3.2.0" type="watch-app">\n'
          '    <iq:products><iq:product id="instinctcrossover"/></iq:products>\n'
          '    <iq:permissions/>\n'
          '    <iq:languages><iq:language>eng</iq:language></iq:languages>\n'
          '  </iq:application>\n</iq:manifest>\n' % appid)

def _clean_into(series_dir, log):
    if os.path.isdir(CLEANED):
        shutil.rmtree(CLEANED)
    os.makedirs(CLEANED)
    epubs = sorted(os.path.join(r, f) for r, _d, fs in os.walk(series_dir)
                   for f in fs if f.lower().endswith(".epub"))
    n = 0
    for i, e in enumerate(epubs):
        try:
            clean_epub(e, os.path.join(CLEANED, "%03d_%s.epub" % (i, safe_stem(e))))
            n += 1
        except Exception as ex:
            log("    bad epub skipped: %s (%s)" % (os.path.basename(e), ex))
    return n, len(epubs)

PART_BYTES = 6000
def _count_parts(epub):
    try:
        _t, ch = read_epub(epub)
        b = sum(len(t.encode()) + 2 for _n, t in ch)   # continuous ~PART_BYTES chunks
        return max(1, (b + PART_BYTES - 1) // PART_BYTES)
    except Exception:
        return 0

def _pack(volumes):
    """volumes = [(epub, parts)]; greedily bin into <=CAP_PARTS, whole volumes."""
    bins, cur, curp = [], [], 0
    for e, p in volumes:
        if cur and curp + p > CAP_PARTS:
            bins.append(cur); cur, curp = [], 0
        cur.append(e); curp += p
    if cur:
        bins.append(cur)
    return bins

def build_tree(top, out_dir, only=None, log=print):
    """Build apps for each series subfolder, splitting big series across apps."""
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    series = sorted(d for d in os.listdir(top) if os.path.isdir(os.path.join(top, d)))
    if only:
        series = [s for s in series if only.lower() in s.lower()]
    results = []
    total_mb = 0.0
    for idx, s in enumerate(series, 1):
        sdir = os.path.join(top, s)
        epubs = sorted(os.path.join(r, f) for r, _d, fs in os.walk(sdir)
                       for f in fs if f.lower().endswith(".epub"))
        vols = [(e, _count_parts(e)) for e in epubs]
        vols = [(e, p) for e, p in vols if p > 0]
        if not vols:
            continue
        bins = _pack(vols)
        log("[%d/%d] %s  (%d vols -> %d app%s)"
            % (idx, len(series), nice_name(s), len(vols), len(bins),
               "s" if len(bins) > 1 else ""))
        for bi, binvols in enumerate(bins):
            disp = nice_name(s) + ((" (%d)" % (bi + 1)) if len(bins) > 1 else "")
            # stage this bin's epubs
            if os.path.isdir(CLEANED):
                shutil.rmtree(CLEANED)
            os.makedirs(CLEANED)
            for i, e in enumerate(binvols):
                try:
                    clean_epub(e, os.path.join(CLEANED, "%03d_%s.epub" % (i, safe_stem(e))))
                except Exception as ex:
                    log("      bad epub: %s (%s)" % (os.path.basename(e), ex))
            _write_identity(s + "#" + str(bi), disp)
            try:
                run_bake(log=lambda *a: None)
                run_build(log=lambda *a: None)
            except Exception as e:
                log("      BUILD FAILED (%s): %s" % (disp, e)); continue
            dst = os.path.join(out_dir, slugify(disp) + ".prg")
            shutil.copyfile(PRG, dst)
            mb = os.path.getsize(dst) / 1048576
            total_mb += mb
            results.append((disp, len(binvols), mb, dst))
            log("      -> %s  (%d vols, %.2f MB)" % (os.path.basename(dst), len(binvols), mb))
    log("\n=== built %d app(s), %.1f MB total ===" % (len(results), total_mb))
    # manifest of what fits 64MB, in descending priority = folder order
    man = os.path.join(out_dir, "_index.tsv")
    with open(man, "w") as f:
        f.write("series\tvolumes\tMB\tprg\n")
        for name, n, mb, dst in results:
            f.write("%s\t%d\t%.2f\t%s\n" % (name, n, mb, os.path.basename(dst)))
    log("index: %s" % man)
    return results

def pipeline(og, deploy=True, clean_only=False, log=print):
    os.makedirs(WORK, exist_ok=True)
    if not run_clean(og, log):
        return False
    if clean_only:
        log(">> clean-only done."); return True
    run_bake(log)
    run_build(log)
    if deploy:
        return run_deploy(log)
    log(">> built but not deployed (--no-deploy). PRG: %s" % PRG)
    return True

# ----------------------------------------------------------------------- GUI
def gui():
    import tkinter as tk
    from tkinter import filedialog, ttk
    import threading, queue

    root = tk.Tk(); root.title("HNT-Reader"); root.geometry("640x460")
    q = queue.Queue()
    def log(*a): q.put(" ".join(str(x) for x in a) + "\n")

    top = ttk.Frame(root, padding=8); top.pack(fill="x")
    ttk.Label(top, text="Ebook folder:").pack(side="left")
    pathvar = tk.StringVar()
    ent = ttk.Entry(top, textvariable=pathvar); ent.pack(side="left", fill="x", expand=True, padx=6)
    def browse():
        d = filedialog.askdirectory(title="Pick the original ebook folder")
        if d: pathvar.set(d)
    ttk.Button(top, text="Browse", command=browse).pack(side="left")

    row = ttk.Frame(root, padding=(8, 0)); row.pack(fill="x")
    deployvar = tk.BooleanVar(value=True)
    ttk.Checkbutton(row, text="Deploy to watch when built", variable=deployvar).pack(side="left")

    txt = tk.Text(root, height=20, bg="#111", fg="#ddd", insertbackground="#ddd")
    txt.pack(fill="both", expand=True, padx=8, pady=8)

    btns = ttk.Frame(root, padding=(8, 0, 8, 8)); btns.pack(fill="x")
    go = ttk.Button(btns, text="Convert  →  Build  →  Deploy")
    go.pack(side="right")

    def worker():
        og = pathvar.get().strip()
        if not og or not os.path.isdir(og):
            log("!! pick a valid folder first"); q.put(("done",)); return
        try:
            ok = pipeline(og, deploy=deployvar.get(), log=log)
            log("\n== DONE ==" if ok else "\n== stopped ==")
            if ok and deployvar.get():
                log("Reboot the watch, then open HNT-Reader.")
        except Exception as e:
            log("\n!! ERROR: %s" % e)
        q.put(("done",))

    def start():
        go.config(state="disabled")
        txt.delete("1.0", "end")
        threading.Thread(target=worker, daemon=True).start()
    go.config(command=start)

    def pump():
        try:
            while True:
                item = q.get_nowait()
                if isinstance(item, tuple) and item and item[0] == "done":
                    go.config(state="normal")
                else:
                    txt.insert("end", item); txt.see("end")
        except queue.Empty:
            pass
        root.after(100, pump)
    pump()
    root.mainloop()

# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="HNT-Reader companion app")
    ap.add_argument("og", nargs="?", help="original ebook folder (scanned recursively)")
    ap.add_argument("--gui", action="store_true", help="open the window")
    ap.add_argument("--no-deploy", action="store_true", help="stop after build")
    ap.add_argument("--clean-only", action="store_true", help="only produce cleaned epubs")
    a = ap.parse_args()
    if a.gui or (not a.og and len(sys.argv) == 1):
        return gui()
    if not a.og:
        ap.error("give an ebook folder, or --gui")
    ok = pipeline(a.og, deploy=not a.no_deploy, clean_only=a.clean_only)
    sys.exit(0 if ok else 1)

if __name__ == "__main__":
    main()
