"""Turn the SRD 5.2.1 PDF into Markdown, one file per chapter, for the rules database (``srd.rules``).

The System Reference Document 5.2.1 is © Wizards of the Coast LLC, licensed CC-BY-4.0
(https://creativecommons.org/licenses/by/4.0/legalcode); every file carries the attribution.

Usage:
    python -I scripts/build_srd_rules.py path/to/SRD_CC_v5.2.1.pdf
    -> backend/srd/rules/NN-<chapter>.md (and README.md)

How: the PDF's text comes out in reading order with headings on lines of their own; the bookmark outline says which
lines are headings and how deep (outline depth 1 = a chapter = a file, 2 = ``##``, 3 = ``###``...). Each heading
is looked for as a whole line from where the last one was found, on its page or the next. Lines are joined back into
paragraphs (a line starting with a space, or after a heading, starts one; ``at-`` + ``tack`` = ``attack``). Tables
come out as plain lines: readable, not tabular.
"""
from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "backend" / "srd" / "rules"
ATTRIBUTION = (
    "This work includes material from the System Reference Document 5.2.1 (\"SRD 5.2.1\") by Wizards of "
    "the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative "
    "Commons Attribution 4.0 International License, available at "
    "https://creativecommons.org/licenses/by/4.0/legalcode."
)
RUNNING_HEAD = "System Reference Document 5.2.1"
ABILITIES = {"str", "dex", "con", "int", "wis", "cha"}  # a stat block's score rows stay on one line (from Str on)
STAT_LINES = {"str", "skills", "gear", "senses", "languages", "cr", "resistances", "immunities", "vulnerabilities",
              "saving throws"}  # a stat block's lines that start a line of their own
STAT_PARTS = {"traits", "actions", "bonus actions", "reactions", "legendary actions"}  # a stat block's parts
END_PUNCT = tuple(".:!?)”\"'")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s.replace("–", "-").replace("—", "-")).strip().lower()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", norm(s)).strip("-")


def outline(reader: PdfReader) -> list[tuple[int, str, int]]:
    """(depth, title, page index) in document order; depth 1 = chapter (the book's own title is depth 0)."""
    out: list[tuple[int, str, int]] = []

    def walk(items, depth):
        for it in items:
            if isinstance(it, list):
                walk(it, depth + 1)
            else:
                try:
                    page = reader.get_destination_page_number(it)
                except Exception:  # noqa: BLE001
                    page = -1
                out.append((depth, it.title.strip(), page))
    walk(reader.outline, 0)
    return [o for o in out if o[0] >= 1 and o[2] >= 0]


HEADING_PT = 11.5  # GillSans SemiBold at this size or more: a heading (14 sections, 12 spells, glossary terms...)
TABLE_PT = 10.2  # SemiBold 10.5: a table's title


def runs(reader: PdfReader) -> list[tuple[str, str, int]]:
    """Every text run as (style, text): style H<size> heading, T table title, B bold, I italic, L label, or "" body.
    The running head and page number at the top of each page are left out."""
    out: list[tuple[str, str, int]] = []
    for pno, page in enumerate(reader.pages):
        got: list[tuple[str, str]] = []

        def visit(text, cm, tm, font, size, got=got):
            if not text:
                return
            name = str(font.get("/BaseFont", "")) if hasattr(font, "get") else ""
            pt = size * (tm[0] or 1)
            if "SC700" in name:
                style = "T"  # a sidebar's small-caps title
            elif "GillSans-SemiBold" in name:
                style = f"H{pt:.1f}" if pt >= HEADING_PT else "T" if pt >= TABLE_PT else "L"
            elif "Bold" in name:
                style = "B"
            elif "Italic" in name:
                style = "I"
            elif "GillSans" in name:
                style = "S"  # sans body: stat blocks, tables, sidebars
            else:
                style = ""
            got.append((style, text))
        page.extract_text(visitor_text=visit)
        # the running head ("System Reference Document 5.2.1" and the page number) opens every page
        while got and (got[0][1].strip() in ("", RUNNING_HEAD) or got[0][1].strip().isdigit()):
            got.pop(0)
        out.extend((st, tx, pno) for st, tx in got)
        out.append(("", "\n", pno))
    return out


def blocks(stream: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """Runs into blocks: ("H<size>", heading text, page) or ("P", a paragraph in Markdown, page)."""
    out: list[tuple[str, str, int]] = []
    page = 0
    head_page = 0
    para = ""
    head = ""
    head_pt = ""

    def flush_para():
        nonlocal para
        text = re.sub(r"\s+", " ", para).strip()
        text = re.sub(r"\*\*\s*\*\*", " ", text).replace("** **", " ")
        if text:
            out.append(("P", text, page))
        para = ""

    def flush_head():
        nonlocal head, head_pt
        if head.strip():
            out.append(("H" + head_pt, re.sub(r"\s+", " ", head).strip(), head_page))
        head = ""

    def add(text: str):
        nonlocal para
        piece = text.replace("\n", " ")
        if para.rstrip().endswith("-") and piece.strip()[:1].islower():
            para = para.rstrip()[:-1] + piece.lstrip()  # at- tack
        elif para.endswith("*") and piece[:1].isalnum():
            para += " " + piece  # **Range:**150 feet
        else:
            para += piece

    prev = ""
    at_line_start = True
    for style, text, page in stream:
        if not text.strip():  # a bare line break or space: it ends the line, nothing else
            at_line_start = at_line_start or "\n" in text
            if not prev.startswith("H"):
                para += " "
            continue
        line_start, at_line_start = at_line_start, text.endswith("\n")
        if style == "S" and text.strip() in ("MOD", "SAVE"):
            continue  # a stat block's column heads
        word = text.strip().lower()
        if style == "T" and word in ABILITIES:
            style = "B"
            text = text.strip().title()
        if style in ("S", "T", "") and word in STAT_PARTS and line_start:
            flush_para()
            out.append(("P", f"**{text.strip()}**", page))
            prev = "T"
            continue
        if style.startswith("H"):
            if prev.startswith("H") and style != prev and text.strip():
                flush_head()  # "Playing the Game" (26 pt) then "Rhythm of Play" (18 pt): two headings
                head_pt, head_page = style[1:], page
            elif not prev.startswith("H"):
                flush_para()
                head_pt, head_page = style[1:], page
            if not text.strip():
                continue
            head += " " + text.replace("\n", " ")
            prev = style
            continue
        if prev.startswith("H"):
            flush_head()
        if style == "T":
            flush_para()
            out.append(("P", f"**{text.strip()}**", page))
        elif para.strip() and text.strip() and (word not in ABILITIES or word in STAT_LINES) and (
                (style == "B" and word in STAT_LINES) or
                ({style, prev} == {"", "S"})  # from a stat line back to prose, or into a table
                or line_start and (
                    (text.startswith(" ") and style in ("", "S"))  # an indented line opens a paragraph
                    or style == "L"  # "Casting Time:", "Armor Class" ...
                    or (style == "B" and (para.rstrip().endswith(END_PUNCT) or prev == "I")))):  # "**Speed 0.** ..."
            flush_para()
            if style in ("B", "L"):
                para = f"**{text.strip()}**"
            else:
                add(text)
        elif style in ("B", "L"):
            bare = text.strip()
            if bare:
                if para.endswith("-**") and prev in ("B", "L") and bare[:1].islower():
                    para = para[:-3] + bare + "**"  # **Adventur- ers'**
                elif para.endswith("**") and prev in ("B", "L"):
                    para = para[:-2] + " " + bare + "**"
                else:
                    para += f" **{bare}**"
        elif style == "I":
            bare = text.strip()
            if bare:
                if para.endswith("-*") and prev == "I" and bare[:1].islower():
                    para = para[:-2] + bare + "*"  # *Fail- ure:*
                elif para.endswith("*") and prev == "I":
                    para = para[:-1] + " " + bare + "*"
                else:
                    para += f" *{bare}*"
        else:
            add(text)
        prev = style
    flush_head()
    flush_para()
    return out


def build(pdf: Path, out: Path = OUT) -> list[Path]:
    reader = PdfReader(str(pdf))
    heads = outline(reader)
    found = blocks(runs(reader))

    # outline headings in order give depth (1 = a chapter = a file); other headings sit one under the last one
    chapters: list[tuple[str, list[str]]] = []
    nxt = 0
    depth_now = 1
    placed = 0
    missed: list[tuple[int, str, int]] = []
    for kind, text, pg in found:
        if kind == "P":
            if chapters:
                chapters[-1][1].append(text)
            continue
        want = norm(text)
        hit = next((j for j in range(nxt, min(nxt + 60, len(heads)))
                    if norm(heads[j][1]) == want and abs(heads[j][2] - pg) <= 1), None)
        if hit is not None:
            depth, title = heads[hit][0], heads[hit][1]
            missed.extend(heads[nxt:hit])
            nxt, depth_now = hit + 1, heads[hit][0]
            placed += 1
            if depth == 1:
                chapters.append((title, [f"# {title}"]))
                continue
        else:
            if not chapters:
                continue
            depth, title = min(6, depth_now + 1), text
        if chapters:
            chapters[-1][1].append("#" * max(2, depth) + " " + title)

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.md"):
        old.unlink()
    written = []
    for n, (title, parts) in enumerate(chapters, 1):
        path = out / f"{n:02d}-{slug(title)}.md"
        text = "\n\n".join(p for p in parts if p.strip())
        path.write_text(f"<!-- {ATTRIBUTION} -->\n\n{text}\n", encoding="utf-8", newline="\n")
        written.append(path)
    (out / "README.md").write_text(
        "# SRD 5.2.1 rules, as Markdown\n\nMade by `scripts/build_srd_rules.py` from the official PDF; loaded into the "
        "rules database at start-up (`srd/rules.py`) for Ask to search.\n\n" + ATTRIBUTION + "\n",
        encoding="utf-8", newline="\n")
    print(f"{len(written)} chapters, {sum(p.stat().st_size for p in written) // 1024} KB; "
          f"{placed} of {len(heads)} outline headings placed, "
          f"{sum(1 for k, _, _ in found if k != 'P')} headings in all", file=sys.stderr)
    for d, t, pg in missed + heads[nxt:]:
        print(f"  not placed: {t} (depth {d}, page {pg + 1})", file=sys.stderr)
    return written


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    build(a.pdf, a.out)
