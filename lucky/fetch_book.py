"""Download one legally free book and turn it into the board's reading format. No tokens spent.

    python fetch_book.py --se /ebooks/marcus-aurelius/meditations/george-long
    python fetch_book.py --pg 2680
    python fetch_book.py --pdf https://assets.openstax.org/....pdf --title "..." --author "..." --license "CC BY 4.0"
    python fetch_book.py --finalize <book_id> --asset-id <id> --asset-url <url> [--why "..."] [--suggestion <id>]

Steps 1-3 write:
    data/books/<book_id>.json      the book itself (upload this as an asset; ~1 KB per page)
    data/books/<book_id>.pdf       (PDF books only; upload this instead)
    data/books/<book_id>.doc.json  the shelf record, without the asset fields yet
--finalize adds the asset id/url (and the why line) so the record can go straight into
db_write set books/<book_id>.

Legal check (free AND legal where you live). Every author and translator must have died more than
pd_years ago (life + N, counted from the next 1 January; set [bookshelf] pd_years in config.toml), or the
book must carry an open licence (--license, PDFs only). Anything else is refused.
"""
import argparse
import csv
import html
import io
import json
import re
import sys
import zipfile
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

import shelf_net as net
from lucky_config import PD_YEARS, PD_REGION

BOOKS = net.DATA / "books"
BOOKS.mkdir(exist_ok=True)
PAGE_CHARS = 1800          # about one printed paperback page (~300 words)
WPM = 230
PD_CUTOFF = date.today().year - (PD_YEARS + 1)   # died in or before this year -> public domain (life + PD_YEARS)


# ------------------------------------------------------------------ legal check

def pd_check(people):
    """people: [{name, role, death}] -> (ok, reason)."""
    if not people:
        return False, "no author information"
    for p in people:
        d = p.get("death")
        if d is None:
            return False, f"death year unknown for {p['name']} ({p['role']})"
        if d > PD_CUTOFF:
            return False, f"{p['name']} ({p['role']}) died {d}; not public domain in {PD_REGION} until {d + PD_YEARS + 1}"
    names = ", ".join(f"{p['name']} d. {p['death']}" if p["death"] >= 0 else f"{p['name']}, ancient" for p in people)
    return True, f"Public domain in {PD_REGION} ({names})"


_YEARS = re.compile(r"(-?\d{1,4})\??\s*(BCE|BC)?\s*-\s*(-?\d{1,4})\??\s*(BCE|BC)?")


def parse_catalog_people(field):
    """'Aurelius, Marcus, 121-180; Long, George, 1800-1879 [Translator]' -> people."""
    out = []
    for part in [x.strip() for x in (field or "").split(";") if x.strip()]:
        role = "author"
        m = re.search(r"\[([^\]]+)\]", part)
        if m:
            role = m.group(1).lower()
            part = part[: m.start()].strip()
        if role not in ("author", "translator", "editor"):
            continue  # illustrators, contributors of front matter, etc.
        death = None
        y = _YEARS.search(part)
        if y:
            death = int(y.group(3))
            if y.group(4) or (y.group(2) and not y.group(4)):
                death = -abs(death)
            part = part[: y.start()].rstrip(", ")
        elif re.search(r"\bBCE?\b|B\.\s?C\.", part):
            death = -1   # ancient author ("active 6th century B.C.")
            part = re.sub(r",?\s*(active|fl\.)?[^,]*(BCE?|B\.\s?C\.).*$", "", part)
        bits = [b.strip() for b in part.split(",") if b.strip()]
        name = f"{bits[1]} {bits[0]}" if len(bits) >= 2 and not bits[1].isdigit() else (bits[0] if bits else part)
        out.append({"name": name, "role": role, "death": death})
    return out


def catalog_row(pg_id):
    path = net.DATA / "pg_catalog.csv"
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("Text#") == str(pg_id):
                return row
    return None


def name_hit(hint, authors_field):
    """True if the catalog Authors field names this person ('Sun Tzu' matches 'Sunzi')."""
    f = authors_field.lower()
    toks = [t for t in re.split(r"[^a-z]+", (hint or "").lower()) if len(t) >= 3]
    return bool(toks) and any(t in f for t in toks)


def pick_match(rows, author_hint, translator_slug=None):
    """From catalog rows with the right title, pick the edition by author and (if any) translator."""
    tr = translator_slug.split("-")[-1] if translator_slug and translator_slug != "various-translators" else None
    for r in rows:
        if name_hit(author_hint, r["Authors"]) and (not tr or tr in r["Authors"].lower()):
            return r
    return None


def catalog_match(title, author_hint, translator_slug=None):
    """Find a PG catalog row by title, author and translator (used to date Standard Ebooks authors)."""
    path = net.DATA / "pg_catalog.csv"
    if not path.exists():
        return None
    t = re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("Language") != "en":
                continue
            rt = re.sub(r"[^a-z0-9 ]", "", re.split(r"\r?\n", row["Title"])[0].lower()).strip()
            if rt == t or rt.startswith(t + " "):
                rows.append(row)
    rows.sort(key=lambda r: len(r["Title"]))
    return pick_match(rows, author_hint, translator_slug)


# ------------------------------------------------------------------ EPUB -> blocks

SKIP_FILES = re.compile(r"(titlepage|halftitle|imprint|colophon|uncopyright|copyright|loi|toc|endnotes[^/]*|cover|wrap0000)\.x?html?$", re.I)
BLOCK = {"p", "div", "section", "article", "blockquote", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "tr", "dt", "dd", "figcaption", "header", "footer", "aside", "table", "ul", "ol", "dl", "hgroup", "figure", "body"}
SKIP_TAGS = {"script", "style", "head", "title", "svg", "math", "nav"}
INLINE_I = {"i", "em", "cite", "var", "dfn"}
INLINE_B = {"b", "strong"}


class Blocks(HTMLParser):
    """Turns one XHTML file into blocks: ["h", text] ["h2", text] ["p", runs] ["q", runs] ["hr"].
    runs is a plain string, or a list of [text, flag] where flag is "", "i" or "b"."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.runs = [], []
        self.kind = "p"
        self.skip = 0            # inside a skipped element
        self.skip_stack = []
        self.fmt = []            # inline flags stack
        self.quote = 0
        self.stack = []
        self.level = 2

    def _flush(self):
        text = "".join(t for t, _ in self.runs)
        if text.strip():
            runs = _clean_runs(self.runs)
            if runs:
                k = self.kind
                if k == "p" and self.quote:
                    k = "q"
                if k == "h":
                    self.blocks.append([k, re.sub(r"\s+", " ", "".join(t for t, _ in runs)).strip(), self.level])
                else:
                    flat = all(f == "" for _, f in runs)
                    self.blocks.append([k, "".join(t for t, _ in runs) if flat else runs])
        self.runs = []
        self.kind = "p"

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.skip:
            if tag not in VOID:
                self.skip_stack.append(tag)
            return
        cls = (a.get("class") or "") + " " + (a.get("id") or "") + " " + (a.get("epub:type") or "")
        if tag in SKIP_TAGS or re.search(r"pg-boilerplate|pg-header|pg-footer|pgheader|pgfooter|noteref|pagebreak|page-?num", cls) or (tag == "a" and "noteref" in cls):
            if tag not in VOID:
                self.skip = 1
                self.skip_stack = [tag]
            return
        if tag == "br":
            self.runs.append(("\n", self._flag()))
            return
        if tag == "hr":
            self._flush()
            if self.blocks and self.blocks[-1][0] != "hr":
                self.blocks.append(["hr"])
            return
        if tag in VOID:
            return
        self.stack.append(tag)
        if tag in BLOCK:
            self._flush()
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self.kind = "h"
                self.level = int(tag[1])   # chapter vs sub-heading is decided per book in level_headings()
            elif tag == "li":
                self.kind = "li"
            elif tag == "p" and "hgroup" in self.stack:
                self.kind = "h"   # Standard Ebooks: <hgroup><h2>I</h2><p>Laying Plans</p></hgroup>
            if tag == "blockquote":
                self.quote += 1
        if tag in INLINE_I:
            self.fmt.append("i")
        elif tag in INLINE_B:
            self.fmt.append("b")
        else:
            self.fmt.append(None)

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip_stack and self.skip_stack[-1] == tag:
                self.skip_stack.pop()
            elif tag in self.skip_stack:
                while self.skip_stack and self.skip_stack.pop() != tag:
                    pass
            if not self.skip_stack:
                self.skip = 0
            return
        if tag in VOID or tag not in self.stack:
            return
        while self.stack:
            t = self.stack.pop()
            self.fmt.pop()
            if t in BLOCK:
                keep = self.kind if t in ("h1", "h2", "h3", "h4", "h5", "h6", "li", "p") else None
                if keep:
                    self._flush()
                elif t not in ("span",):
                    self._flush()
                if t == "blockquote":
                    self.quote = max(0, self.quote - 1)
            if t == tag:
                break

    def handle_data(self, data):
        if self.skip:
            return
        # source line-wrapping is just whitespace; only <br> makes a real line break
        data = data.replace("⁠", "").replace("﻿", "").replace("­", "")
        self.runs.append((re.sub(r"\s+", " ", data), self._flag()))

    def _flag(self):
        for f in reversed(self.fmt):
            if f:
                return f
        return ""

    def close(self):
        super().close()
        self._flush()


VOID = {"br", "hr", "img", "meta", "link", "input", "col", "area", "base", "wbr", "source"}


def _clean_runs(runs):
    out = []
    for t, f in runs:
        t = re.sub(r"[ \t\r\f\v ]+", " ", t.replace("\r", ""))
        t = re.sub(r" *\n *", "\n", t)
        if "\n" in t and not any(ch.strip() for ch in t.replace("\n", "")):
            t = "\n"
        if out and out[-1][1] == f:
            out[-1][0] += t
        else:
            out.append([t, f])
    # trim
    while out and not out[0][0].strip():
        out.pop(0)
    while out and not out[-1][0].strip():
        out.pop()
    if out:
        out[0][0] = out[0][0].lstrip()
        out[-1][0] = out[-1][0].rstrip()
    # collapse runs of blank lines, drop a lone newline from text that came from source wrapping
    for r in out:
        r[0] = re.sub(r"\n{2,}", "\n", r[0])
    return [r for r in out if r[0]]


def epub_blocks(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    cont = ET.fromstring(z.read("META-INF/container.xml"))
    opf_path = cont.find(".//{*}rootfile").get("full-path")
    base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
    opf = ET.fromstring(z.read(opf_path))
    manifest = {i.get("id"): i for i in opf.iter() if i.tag.endswith("item")}
    meta = {"title": None, "creators": [], "language": None}
    for el in opf.iter():
        tag = el.tag.split("}")[-1]
        if tag == "title" and not meta["title"]:
            meta["title"] = (el.text or "").strip()
        elif tag == "creator":
            meta["creators"].append((el.text or "").strip())
        elif tag == "language" and not meta["language"]:
            meta["language"] = (el.text or "").strip()
    blocks = []
    for ref in [i for i in opf.iter() if i.tag.endswith("itemref")]:
        item = manifest.get(ref.get("idref"))
        if item is None or "html" not in (item.get("media-type") or ""):
            continue
        href = item.get("href")
        if SKIP_FILES.search(href) or (item.get("properties") or "").find("nav") >= 0:
            continue
        raw = z.read(base + urllib_unquote(href)).decode("utf-8", "replace")
        p = Blocks()
        p.feed(raw)
        p.close()
        if p.blocks:
            blocks.extend(p.blocks)
    return meta, blocks


def urllib_unquote(s):
    from urllib.parse import unquote
    return unquote(s)


# ------------------------------------------------------------------ pages

def text_of(block):
    if len(block) < 2:
        return ""
    r = block[1]
    return r if isinstance(r, str) else "".join(t for t, _ in r)


def split_long(block, limit):
    """Split a very long paragraph at sentence ends so no page is huge."""
    txt = text_of(block)
    if len(txt) <= limit or block[0] not in ("p", "q"):
        return [block]
    if not isinstance(block[1], str):
        return [block]  # formatted paragraphs stay whole; rare and harmless
    parts, cur = [], ""
    for s in re.split(r"(?<=[.!?”’\"])\s+", txt):
        if cur and len(cur) + len(s) > limit:
            parts.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        parts.append(cur)
    return [[block[0], p] for p in parts]


def level_headings(blocks):
    """Books use h1/h2/h3 differently. The chapter level is the highest level used 3+ times
    (a level used once or twice is usually the book title). Deeper headings become sub-headings."""
    from collections import Counter
    lv = Counter(b[2] for b in blocks if b[0] == "h")
    if not lv:
        return blocks
    common = [l for l, c in lv.items() if c >= 3]
    # the most-used level is the chapter level; shallower ones (Parts, Periods) also go in the contents
    chap = max(common, key=lambda l: (lv[l], -l)) if common else min(lv)
    out = []
    for b in blocks:
        if b[0] == "h":
            out.append(["h" if b[2] <= chap else "h2", b[1]])
        else:
            out.append(b)
    return out


def paginate(blocks):
    blocks = level_headings(blocks)
    pages, cur, size, toc = [], [], 0, []
    pending_heads = []
    for b in blocks:
        for piece in split_long(b, int(PAGE_CHARS * 1.4)):
            k = piece[0]
            n = len(text_of(piece)) + 40
            if k == "h":
                if cur and not all(x[0] in ("h", "h2", "hr") for x in cur):
                    pages.append(cur)
                    cur, size = [], 0
                # "Chapter I" followed straight by "The Beginning" -> one entry; longer runs
                # of bare headings (a printed contents list) stay separate entries
                if len(pending_heads) == 1 and cur and cur[-1][0] == "h" and len(text_of(piece)) < 80:
                    pending_heads.append(text_of(piece))
                    toc[-1]["t"] = ": ".join(pending_heads)[:120]
                else:
                    pending_heads = [text_of(piece)]
                    toc.append({"t": text_of(piece)[:120], "p": len(pages) + 1})
                cur.append(piece)
                size += n
                continue
            if k == "h2" and cur and cur[-1][0] not in ("h", "h2") and size > PAGE_CHARS * 0.5:
                pages.append(cur)
                cur, size = [], 0
            if cur and size + n > PAGE_CHARS and not all(x[0] in ("h", "h2") for x in cur):
                pages.append(cur)
                cur, size = [], 0
            if k == "hr" and not cur:
                continue
            cur.append(piece)
            size += n
            if k not in ("h", "h2"):
                pending_heads = []
    if cur:
        pages.append(cur)
    # drop pages that are only a stray rule
    pages = [p for p in pages if any(x[0] != "hr" for x in p)]
    return pages, toc


# ------------------------------------------------------------------ sources

def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")[:60]


def from_se(path):
    path = "/" + path.strip("/")
    if not re.fullmatch(r"/ebooks/[a-z0-9-]+(/[a-z0-9-]+){1,3}", path):
        sys.exit(f"Not a Standard Ebooks book path: {path}")
    page_url = "https://standardebooks.org" + path
    page = net.get_text(page_url)
    if "not-pd" in page and "public domain" not in page.lower():
        sys.exit("Standard Ebooks marks this book as not public domain. Refused.")
    title = html.unescape(re.search(r'property="schema:name">([^<]+)', page).group(1)).strip()
    names = [html.unescape(n).strip() for n in re.findall(r'property="schema:name">([^<]+)', page)]
    author = names[1] if len(names) > 1 else ""
    about = re.search(r'property="schema:abstract" content="([^"]+)"', page)
    words = re.search(r"([\d,]+) words", page)
    ease = re.search(r"reading ease of ([\d.]+) \(([^)]+)\)", page)
    epubs = re.findall(r'href="(/ebooks/[^"]+?/downloads/[^"]+?\.epub)"', page)
    epubs = [e for e in epubs if not e.endswith(".kepub.epub") and "_advanced" not in e] or epubs
    if not epubs:
        sys.exit("No epub download found on the Standard Ebooks page.")
    _, ct, data = net.get("https://standardebooks.org" + epubs[0] + "?source=download", timeout=120)
    if data[:2] != b"PK":
        sys.exit(f"Standard Ebooks returned {ct}, not an epub.")
    # people: Standard Ebooks doesn't print death years, so date them from the Gutenberg catalog
    translator_slug = path.strip("/").split("/")[3] if len(path.strip("/").split("/")) > 3 else None
    row = catalog_match(title, author, translator_slug)
    people = parse_catalog_people(row["Authors"]) if row else []
    if translator_slug and row and not any(p["role"] == "translator" for p in people):
        people = []  # catalog edition has no translator listed; can't vouch for this one
    return {
        "source": "Standard Ebooks", "source_url": page_url, "data": data,
        "title": title, "author": author, "about": html.unescape(about.group(1)) if about else "",
        "words_hint": int(words.group(1).replace(",", "")) if words else None,
        "ease": f"{ease.group(1)} ({ease.group(2)})" if ease else None,
        "people": people, "pg_match": row["Text#"] if row else None,
    }


def from_pg(pg_id):
    pg_id = int(pg_id)
    row = catalog_row(pg_id)
    people = parse_catalog_people(row["Authors"]) if row else []
    if not row:
        try:
            g = net.get_json(f"https://gutendex.com/books/{pg_id}", timeout=40)
            people = [{"name": a["name"], "role": "author", "death": a.get("death_year")} for a in g.get("authors", [])]
            people += [{"name": a["name"], "role": "translator", "death": a.get("death_year")} for a in g.get("translators", [])]
            row = {"Title": g.get("title", ""), "Authors": "; ".join(a["name"] for a in g.get("authors", [])), "Subjects": "; ".join(g.get("subjects", []))}
        except Exception as e:
            sys.exit(f"Book {pg_id} is not in the local catalog and Gutendex failed ({e}). Run find_books.py --refresh-catalog.")
    data = None
    errors = []
    for host in ("https://www.gutenberg.org", "https://gutenberg.pglaf.org"):
        for path in (f"/cache/epub/{pg_id}/pg{pg_id}-images-3.epub", f"/cache/epub/{pg_id}/pg{pg_id}.epub"):
            try:
                _, ct, b = net.get(host + path, timeout=180, retries=0)
                if b[:2] == b"PK":
                    data = b
                    break
                errors.append(f"{host}{path}: {ct}")
            except Exception as e:
                errors.append(str(e)[:160])
        if data:
            break
    if not data:
        sys.exit("Could not download from Gutenberg or its mirror:\n  " + "\n  ".join(errors))
    title = re.split(r"\r?\n", row["Title"])[0].strip()
    author = " & ".join(p["name"] for p in people if p["role"] == "author")
    return {
        "source": "Project Gutenberg", "source_url": f"https://www.gutenberg.org/ebooks/{pg_id}", "data": data,
        "title": title, "author": author, "about": "", "words_hint": None, "ease": None, "people": people,
        "subjects": row.get("Subjects", ""),
    }


FONT_OBFUSCATION = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


def drm_reason(data):
    """None if the EPUB is DRM-free, else why not. Font obfuscation alone is fine (it isn't DRM)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return "not a valid EPUB file"
    names = set(z.namelist())
    if "META-INF/rights.xml" in names:
        return "it is locked with Adobe DRM (rights.xml)"
    if "META-INF/encryption.xml" in names:
        root = ET.fromstring(z.read("META-INF/encryption.xml"))
        algs = {m.get("Algorithm") for m in root.iter() if m.tag.endswith("EncryptionMethod")}
        if algs - FONT_OBFUSCATION:
            return "its text is encrypted (DRM)"
    if "META-INF/container.xml" not in names:
        return "not a valid EPUB file (no container.xml)"
    return None


def from_own(path, title=None, author=None):
    """A DRM-free EPUB the user bought and uploaded to their own board. No public-domain check:
    it's their copy, read only on their private board."""
    data = Path(path).read_bytes()
    why = drm_reason(data)
    if why:
        sys.exit(f"REFUSED: {why}. Only DRM-free EPUBs can be added; Lucky never removes DRM.")
    meta, _ = epub_blocks(data)
    return {
        "source": "Your copy", "source_url": "", "data": data,
        "title": title or meta.get("title") or Path(path).stem,
        "author": author or " & ".join(c for c in meta.get("creators", []) if c) or "",
        "about": "", "words_hint": None, "ease": None, "people": [], "own": True,
    }


# ------------------------------------------------------------------ main

def build_text_book(src, death_override=None):
    people = src["people"]
    if src.get("own"):
        pass  # the user's own DRM-free copy: no public-domain check (see from_own)
    elif death_override:
        # "Name:role:year" entries checked by the agent from a reliable source (e.g. Wikipedia)
        people = []
        for e in death_override:
            name, role, yr = e.rsplit(":", 2)
            people.append({"name": name, "role": role, "death": int(yr)})
    ok, reason = (True, "Your own copy (DRM-free, bought by you)") if src.get("own") else pd_check(people)
    if not ok:
        sys.exit(f"REFUSED (not provably public domain in {PD_REGION}): {reason}.\n"
                 f"If you have checked the death years elsewhere, re-run with --death 'Name:author:YEAR' (one per person, translators too).")
    meta, blocks = epub_blocks(src["data"])
    if len(blocks) < 20:
        sys.exit(f"Only {len(blocks)} text blocks found; the epub may be image-only. Not added.")
    pages, toc = paginate(blocks)
    words = sum(len(text_of(b).split()) for p in pages for b in p)
    book_id = slugify(f"{src['title']}-{src['author'].split(' ')[-1] if src['author'] else ''}")
    content = {"v": 1, "id": book_id, "title": src["title"], "author": src["author"], "toc": toc, "pages": pages}
    out = BOOKS / f"{book_id}.json"
    out.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size = out.stat().st_size
    if size > 19 * 1024 * 1024:
        sys.exit(f"{out.name} is {size/1e6:.1f} MB, over the 20 MB asset limit.")
    doc = {
        "id": book_id, "title": src["title"], "author": src["author"],
        "format": "text", "pages": len(pages), "words": words, "minutes": round(words / WPM),
        "toc_count": len(toc), "source": src["source"], "source_url": src["source_url"],
        "license": reason, "about": src.get("about", ""), "reading_ease": src.get("ease"),
        "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": out.name, "file_bytes": size,
    }
    (BOOKS / f"{book_id}.doc.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def build_pdf_book(url, title, author, license_):
    if not license_:
        sys.exit("PDFs need --license (an open licence such as CC BY 4.0, stated on the publisher's page).")
    final, ct, data = net.get(url, timeout=300)
    if data[:4] != b"%PDF":
        sys.exit(f"Not a PDF ({ct}).")
    if len(data) > 19 * 1024 * 1024:
        sys.exit(f"PDF is {len(data)/1e6:.1f} MB, over the 20 MB asset limit.")
    book_id = slugify(f"{title}-{author.split(' ')[-1]}")
    out = BOOKS / f"{book_id}.pdf"
    out.write_bytes(data)
    pages = len(re.findall(rb"/Type\s*/Page[^s]", data)) or None
    doc = {
        "id": book_id, "title": title, "author": author, "format": "pdf", "pages": pages,
        "minutes": pages * 2 if pages else None, "source": final.split("/")[2], "source_url": url,
        "license": license_, "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": out.name, "file_bytes": len(data),
    }
    (BOOKS / f"{book_id}.doc.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def finalize(book_id, asset_id, asset_url, why, suggestion, tags):
    p = BOOKS / f"{book_id}.doc.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[0-9a-f]{32}", asset_id or ""):
        sys.exit("asset id must be the 32-hex id the upload returned")
    doc.update({"asset_id": asset_id, "asset_url": asset_url or f"/_blob/{asset_id}"})
    if why:
        doc["why"] = why
    if suggestion:
        doc["suggestion_id"] = suggestion
    if tags:
        doc["tags"] = [t.strip() for t in tags.split(",") if t.strip()]
    for k in ("file", "file_bytes"):
        doc.pop(k, None)
    out = BOOKS / f"{book_id}.final.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Ready: db_write set books/{book_id} with the contents of {out}")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--se", help="Standard Ebooks path, e.g. /ebooks/author/title")
    g.add_argument("--pg", help="Project Gutenberg book number")
    g.add_argument("--pdf", help="open-licence PDF URL (allowed hosts only)")
    g.add_argument("--own-epub", metavar="PATH", help="a DRM-free EPUB the user bought and uploaded (no public-domain check)")
    g.add_argument("--finalize", metavar="BOOK_ID")
    ap.add_argument("--title")
    ap.add_argument("--author", default="")
    ap.add_argument("--license")
    ap.add_argument("--death", action="append", help="'Name:role:YEAR' checked by hand; replaces catalog people")
    ap.add_argument("--asset-id")
    ap.add_argument("--asset-url")
    ap.add_argument("--why")
    ap.add_argument("--suggestion")
    ap.add_argument("--tags")
    a = ap.parse_args()
    if a.finalize:
        return finalize(a.finalize, a.asset_id, a.asset_url, a.why, a.suggestion, a.tags)
    if a.pdf:
        doc = build_pdf_book(a.pdf, a.title or "Untitled", a.author, a.license)
    else:
        src = from_own(a.own_epub, a.title, a.author) if a.own_epub else from_se(a.se) if a.se else from_pg(a.pg)
        if a.title:
            src["title"] = a.title
        doc = build_text_book(src, a.death)
    print(json.dumps({k: doc[k] for k in ("id", "title", "author", "format", "pages", "words", "minutes", "license", "file", "file_bytes") if k in doc}, ensure_ascii=False, indent=2))
    print(f"Upload {BOOKS / doc['file']} as an asset, then run --finalize {doc['id']} --asset-id <id> --asset-url <url>.")


if __name__ == "__main__":
    main()
