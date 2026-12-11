#!/usr/bin/env python3
# epub2ciq.py -- convert a folder of EPUBs into a Connect IQ "HNT-Reader" project.
#
#   python3 -I epub2ciq.py <books_dir> <project_dir>
#
# For every .epub in <books_dir> it extracts spine text (reading order),
# turns <img>/<image> into inline "[IMG: name - Cannot display]" markers,
# chunks each chapter into ~PART_BYTES pieces, and writes:
#   <project_dir>/resources-book/books.xml      (jsonData resource table)
#   <project_dir>/resources-book/<slug>/pNNN.json
#   <project_dir>/gen/BookData.mc               (library manifest -> Rez ids)
# The rest of the project (manifest.xml, source/, strings, icon, jungle) is
# left untouched so the reader code stays hand-maintained.
import sys, os, re, zipfile, json, html, hashlib, unicodedata
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

PART_BYTES = 6000          # target text bytes per loadable chunk
IMG_FMT = "[IMG: {name} - Cannot display]"

# ---- Unicode -> ASCII (the watch font only has ASCII) -----------------------
_TRANS = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "«": '"', "»": '"', "‹": "<", "›": ">",
    "–": "-", "—": "--", "―": "--", "−": "-",
    "…": "...", "•": "*", "·": "*", "‧": "*", "●": "*",
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
    " ": " ", " ": " ", " ": " ", "​": "", "﻿": "",
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
    "½": "1/2", "¼": "1/4", "¾": "3/4",
    "×": "x", "÷": "/", "°": " deg",
    "™": "(TM)", "®": "(R)", "©": "(C)",
    "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ß": "ss",
    "→": "->", "←": "<-", "↔": "<->", "£": "GBP",
    "€": "EUR", "¥": "YEN", "¢": "c",
}

def to_ascii(s):
    s = "".join(_TRANS.get(c, c) for c in s)
    s = unicodedata.normalize("NFKD", s)          # strip accents: e' -> e
    return s.encode("ascii", "ignore").decode("ascii")

# ---- pre-wrap text to display lines at BAKE time (watch does zero wrapping) --
# Approx FONT_XTINY glyph widths (px). Conservative budget avoids overflow.
MAXW_PX = 120                 # round display: keep lines inside the circle
_WIDE = set("mwMW@%&")
_NARROW = set("iljtfI.,:;'!|()[]{} -")
def _cw(c):
    if c in _WIDE: return 9
    if c in _NARROW: return 3
    if c.isupper() or c.isdigit(): return 6
    return 5
def _tw(s):
    w = 0
    for c in s: w += _cw(c)
    return w
def wrap_para(para):
    lines, cur = [], ""
    for word in para.split(" "):
        if word == "":
            continue
        trial = word if cur == "" else cur + " " + word
        if _tw(trial) <= MAXW_PX:
            cur = trial
        else:
            if cur != "":
                lines.append(cur); cur = ""
            while _tw(word) > MAXW_PX and len(word) > 1:
                i = 1
                while i < len(word) and _tw(word[:i + 1]) <= MAXW_PX:
                    i += 1
                lines.append(word[:i]); word = word[i:]
            cur = word
    if cur != "":
        lines.append(cur)
    return lines
def wrap_piece(piece):
    """piece (with '\n' paragraph breaks) -> list of display lines."""
    out = []
    for para in piece.split("\n"):
        if para == "":
            out.append("")
        else:
            out += wrap_para(para)
    return out

# ---------------------------------------------------------------- HTML -> text
BLOCK = {"p","div","br","li","h1","h2","h3","h4","h5","h6","tr","blockquote",
         "section","article","figure","figcaption","pre","hr"}
SKIP  = {"script","style","head","title"}

class Extract(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0
        self.first_heading = None
        self._in_h = False
        self._h_buf = []
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in SKIP:
            self.skip += 1; return
        if tag in ("img","image"):
            a = dict(attrs)
            src = a.get("src") or a.get("href") or a.get("xlink:href") or "image"
            name = os.path.basename(src.split("?")[0]) or "image"
            self.out.append("\n" + IMG_FMT.format(name=name) + "\n")
            return
        if tag in BLOCK:
            self.out.append("\n")
        if re.fullmatch(r"h[1-6]", tag):
            self._in_h = True; self._h_buf = []
    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in SKIP and self.skip:
            self.skip -= 1; return
        if tag in BLOCK:
            self.out.append("\n")
        if re.fullmatch(r"h[1-6]", tag) and self._in_h:
            self._in_h = False
            t = re.sub(r"\s+", " ", "".join(self._h_buf)).strip()
            if t and self.first_heading is None:
                self.first_heading = t
    def handle_data(self, data):
        if self.skip:
            return
        self.out.append(data)
        if self._in_h:
            self._h_buf.append(data)
    def text(self):
        raw = "".join(self.out)
        # normalise: collapse intra-line whitespace, keep paragraph breaks
        lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in raw.split("\n")]
        out, blank = [], False
        for ln in lines:
            if ln == "":
                blank = True
            else:
                if out and blank:
                    out.append("")      # one blank line between paragraphs
                out.append(ln); blank = False
        return to_ascii("\n".join(out).strip())

def xhtml_to_text(data):
    p = Extract()
    try:
        p.feed(data.decode("utf-8", "replace"))
    except Exception:
        pass
    return p.text(), p.first_heading

# ------------------------------------------------------------------- EPUB walk
def opf_path(z):
    c = z.read("META-INF/container.xml")
    root = ET.fromstring(c)
    ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
    rf = root.find(".//c:rootfile", ns)
    return rf.attrib["full-path"]

def read_epub(path):
    """-> (title, [ (chapter_title, text), ... ])"""
    with zipfile.ZipFile(path) as z:
        opf = opf_path(z)
        base = os.path.dirname(opf)
        root = ET.fromstring(z.read(opf))
        # strip namespaces for easy querying
        for el in root.iter():
            el.tag = el.tag.split("}")[-1]
        title = None
        md = root.find("metadata")
        if md is not None:
            t = md.find("title")
            if t is not None and (t.text or "").strip():
                title = t.text.strip()
        manifest = {}
        for it in root.find("manifest").findall("item"):
            manifest[it.attrib["id"]] = (it.attrib["href"], it.attrib.get("media-type",""))
        spine = root.find("spine")
        chapters = []
        for ref in spine.findall("itemref"):
            iid = ref.attrib["idref"]
            if iid not in manifest:
                continue
            href, mt = manifest[iid]
            if "html" not in mt and not href.lower().endswith((".htm",".html",".xhtml")):
                continue
            full = os.path.normpath(os.path.join(base, href)) if base else href
            full = full.replace("\\", "/")
            try:
                data = z.read(full)
            except KeyError:
                continue
            text, heading = xhtml_to_text(data)
            if not text.strip():
                continue
            name = heading or os.path.splitext(os.path.basename(href))[0]
            chapters.append((to_ascii(name)[:48], text))
        if not title:
            title = os.path.splitext(os.path.basename(path))[0]
    return to_ascii(title)[:60], chapters

# ------------------------------------------------------------------- chunking
def chunk(text, size=PART_BYTES):
    """split into pieces <= ~size bytes, preferring paragraph boundaries."""
    paras = text.split("\n")
    parts, cur = [], ""
    for para in paras:
        add = (("\n" if cur else "") + para)
        if cur and len(cur.encode()) + len(add.encode()) > size:
            parts.append(cur); cur = para
        else:
            cur = cur + add if cur else para
        # a single mega-paragraph larger than size: hard split on spaces
        while len(cur.encode()) > size * 2:
            cut = cur.rfind(" ", 0, size)
            if cut <= 0:
                cut = size
            parts.append(cur[:cut]); cur = cur[cut:].lstrip()
    if cur.strip():
        parts.append(cur)
    return parts or [""]

def slug(s, i):
    h = hashlib.md5(s.encode()).hexdigest()[:6]
    return "b%d_%s" % (i, h)

def esc(s):
    return s.replace("&","&amp;").replace('"',"&quot;").replace("<","&lt;").replace(">","&gt;")

def main():
    if len(sys.argv) != 3:
        print("usage: epub2ciq.py <books_dir> <project_dir>"); sys.exit(2)
    books_dir, proj = sys.argv[1], sys.argv[2]
    epubs = sorted(f for f in os.listdir(books_dir) if f.lower().endswith(".epub"))
    if not epubs:
        print("no .epub files in", books_dir); sys.exit(1)

    resdir = os.path.join(proj, "resources-book")
    gendir = os.path.join(proj, "gen")
    os.makedirs(gendir, exist_ok=True)
    # wipe old resource-book dir so removed books vanish
    if os.path.isdir(resdir):
        import shutil; shutil.rmtree(resdir)
    os.makedirs(resdir)

    xml = ['<resources>']
    titles = []           # per-volume title
    parts_lit = []        # per-volume "Rez.JsonData.x, ..." string
    chaps_lit = []        # per-volume '"c0", "c1", ...'
    chpart_lit = []       # per-volume "0, 3, 7, ..."
    lc_lit = []           # per-volume "12, 40, 38, ..." pre-wrapped line counts
    total_parts = 0
    for bi, fn in enumerate(epubs):
        title, chapters = read_epub(os.path.join(books_dir, fn))
        bslug = slug(title, bi)
        bdir = os.path.join(resdir, bslug)
        os.makedirs(bdir)
        part_ids, ch_names, ch_first = [], [], []
        line_counts = []
        buf = [""]   # list-boxed so the nested emit/drain can mutate it

        def emit(piece):
            pidx = len(part_ids)
            rid = "%s_p%d" % (bslug, pidx)
            lines = wrap_piece(piece)           # pre-wrapped display lines
            with open(os.path.join(bdir, "p%d.json" % pidx), "w") as f:
                json.dump(lines, f, ensure_ascii=True)
            xml.append('  <jsonData id="%s" filename="%s/p%d.json"/>' % (rid, bslug, pidx))
            part_ids.append("Rez.JsonData.%s" % rid)
            line_counts.append(len(lines))

        def drain(force):
            while buf[0]:
                b = len(buf[0].encode())
                if b < PART_BYTES and not force:
                    break
                if b <= PART_BYTES:
                    emit(buf[0]); buf[0] = ""; break
                cut = buf[0].rfind("\n", 0, PART_BYTES)
                if cut < PART_BYTES * 3 // 5:
                    cut = buf[0].rfind(" ", 0, PART_BYTES)
                if cut <= 0:
                    cut = PART_BYTES
                emit(buf[0][:cut]); buf[0] = buf[0][cut:].lstrip("\n ")

        for cname, ctext in chapters:
            ch_names.append(cname)
            ch_first.append(len(part_ids))     # chapter starts at/within this part
            buf[0] = (buf[0] + "\n\n" + ctext) if buf[0] else ctext
            drain(False)
        drain(True)
        if len(part_ids) == 0:
            emit("")
        total_parts += len(part_ids)
        titles.append(esc_mc(title))
        parts_lit.append(", ".join(part_ids))
        chaps_lit.append(", ".join('"%s"' % esc_mc(n) for n in ch_names))
        chpart_lit.append(", ".join(str(x) for x in ch_first))
        lc_lit.append(", ".join(str(x) for x in line_counts))
        print("  %-40s %2d chapters, %3d parts" % (title[:40], len(chapters), len(part_ids)))
    xml.append('</resources>')

    # --- lazy per-volume accessors (keeps runtime RAM to one volume) ---
    n = len(epubs)
    mc = ['import Toybox.Lang;', '', 'module BookData {',
          '    function count() as Number { return %d; }' % n, '',
          '    function title(bi as Number) as String {',
          '        return ([%s] as Array<String>)[bi];'
              % ", ".join('"%s"' % t for t in titles), '    }', '',
          '    function parts(bi as Number) as Array {',
          '        switch (bi) {']
    for i in range(n):
        mc.append('            case %d: return [%s];' % (i, parts_lit[i]))
    mc += ['        }', '        return [] as Array;', '    }', '',
           '    function chapters(bi as Number) as Array<String> {',
           '        switch (bi) {']
    for i in range(n):
        mc.append('            case %d: return [%s] as Array<String>;' % (i, chaps_lit[i]))
    mc += ['        }', '        return [] as Array<String>;', '    }', '',
           '    function chapterParts(bi as Number) as Array<Number> {',
           '        switch (bi) {']
    for i in range(n):
        mc.append('            case %d: return [%s] as Array<Number>;' % (i, chpart_lit[i]))
    mc += ['        }', '        return [] as Array<Number>;', '    }', '',
           '    function lineCounts(bi as Number) as Array<Number> {',
           '        switch (bi) {']
    for i in range(n):
        mc.append('            case %d: return [%s] as Array<Number>;' % (i, lc_lit[i]))
    mc += ['        }', '        return [] as Array<Number>;', '    }', '}', '']

    with open(os.path.join(resdir, "books.xml"), "w") as f:
        f.write("\n".join(xml) + "\n")
    with open(os.path.join(gendir, "BookData.mc"), "w") as f:
        f.write("\n".join(mc) + "\n")
    print("TOTAL: %d book(s), %d parts" % (n, total_parts))

def esc_mc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')

if __name__ == "__main__":
    main()
