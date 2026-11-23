#!/usr/bin/env python3
"""Check that the links in this repository's Markdown files lead somewhere.

Every relative link, image and reference definition must name a file or
directory the repository publishes, and an anchor must name a heading that
GitHub generates in the target. A file git ignores exists only on the machine
that made it, so a link to one is broken for every other reader. Links with a
scheme, such as https:, are counted but not fetched: the check runs offline.

The repository is the git work tree containing the current directory, as for
git itself. With no FILE, every Markdown file git would publish is checked:
tracked files, and untracked ones that are not ignored.

Text in fenced code blocks, inline code and HTML comments is not rendered as
links, so it is not checked; headings inside fenced blocks give no anchors.
"""
from __future__ import annotations

import argparse
import bisect
import os
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

__version__ = "1.0.0"

FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
COMMENT = re.compile(r"<!--.*?-->", re.S)
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)")

# Each link pattern captures its destination as dest1 or dest2, whichever of
# the two spellings it has.
#
# [text](destination "optional title"). Link text may wrap onto following
# lines but not across a blank line, and may hold one level of brackets, such
# as an image inside a link. The destination is <anything but angle brackets>
# or a run without spaces whose parentheses balance.
INLINE_LINK = re.compile(
    r"!?\[(?P<text>(?:[^\[\]\n]|\n(?![ \t]*\n)|\[[^\[\]\n]*\])*)\]"
    r"\([ \t]*\n?[ \t]*(?:<(?P<dest1>[^<>\n]*)>|(?P<dest2>(?:[^()\s]|\([^()\s]*\))*))"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?[ \t]*\)")
# [label]: destination. A label starting with ^ is a footnote, not a link.
DEFINITION = re.compile(
    r"^ {0,3}\[(?!\^)(?:[^\]\\\n]|\\.)+\]:[ \t]*(?:<(?P<dest1>[^<>\n]*)>|(?P<dest2>\S+))", re.M)
HTML_LINK = re.compile(
    r"<(?:a|img)\b[^>]*?\b(?:href|src)[ \t]*=[ \t]*(?:\"(?P<dest1>[^\"]*)\"|'(?P<dest2>[^']*)')", re.I)
HTML_ANCHOR = re.compile(r"<[a-z][^>]*?\b(?:id|name)[ \t]*=[ \t]*(?:\"([^\"]+)\"|'([^']+)')", re.I)

ATX_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
SETEXT_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
# A line that cannot be the text of a setext heading: blank, or opening some
# other block (heading, quote, list item, table row, rule).
NOT_SETEXT_TEXT = re.compile(r"^\s*$|^ {0,3}(?:#|>|[-*+][ \t]|\d+[.)][ \t]|\||(?:=+|-+)[ \t]*$)")

SCHEME = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)")
LINE_ANCHOR = re.compile(r"L(\d+)(?:-L(\d+))?")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="check_doc_links.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit status: 0 when every link resolves, 1 when any is broken or the\n"
               "current directory is not in a git work tree, 2 for a command-line error.\n\n"
               "Examples:\n"
               "  tests/check_doc_links.py\n"
               "  tests/check_doc_links.py README.md pipeline_docs/video-terms.md")
    parser.add_argument("files", nargs="*", metavar="FILE",
                        help="Markdown files to check (default: every published one)")
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def blank(match: re.Match) -> str:
    """The matched text with everything but its newlines turned into spaces."""
    return re.sub(r"[^\n]", " ", match.group(0))


def mask_blocks(text: str) -> str:
    """The text with fenced code blocks and HTML comments blanked.

    Blanking keeps every other character at its offset, so a match's line
    number is still its line in the file.
    """
    lines = text.split("\n")
    fence = ""
    for i, line in enumerate(lines):
        opener = FENCE.match(line)
        if fence:
            lines[i] = " " * len(line)
            if (opener and opener.group(1)[0] == fence[0] and len(opener.group(1)) >= len(fence)
                    and not line[opener.end():].strip()):
                fence = ""
        elif opener and not (opener.group(1)[0] == "`" and "`" in line[opener.end():]):
            fence = opener.group(1)
            lines[i] = " " * len(line)
    return COMMENT.sub(blank, "\n".join(lines))


def code_span_text(match: re.Match) -> str:
    content = match.group(2)
    if len(content) > 1 and content[0] == content[-1] == " " and content.strip():
        content = content[1:-1]
    return content


def rendered_heading(raw: str) -> str:
    """The text GitHub renders for a heading's source, which its anchor is made from."""
    def plain(part: str) -> str:
        part = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", part)
        part = re.sub(r"<[^>]+>", "", part)
        part = re.sub(r"\\(.)", r"\1", part)
        return re.sub(r"(?<!\w)[*_]+|[*_]+(?!\w)", "", part)

    pieces, pos = [], 0
    for span in CODE_SPAN.finditer(raw):
        pieces += [plain(raw[pos:span.start()]), code_span_text(span)]
        pos = span.end()
    pieces.append(plain(raw[pos:]))
    return "".join(pieces).strip()


def slug(text: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")


def anchors_in(text: str) -> set[str]:
    """Every anchor a Markdown file provides: one per heading, plus HTML ids and names."""
    lines = mask_blocks(text).split("\n")
    headings = []
    for i, line in enumerate(lines):
        atx = ATX_HEADING.match(line)
        if atx:
            headings.append(atx.group(1) or "")
        elif i and SETEXT_UNDERLINE.match(line) and not NOT_SETEXT_TEXT.match(lines[i - 1]):
            headings.append(lines[i - 1].strip())
    found, seen = set(), {}
    for heading in headings:
        base = slug(rendered_heading(heading))
        anchor = base
        while anchor in found:
            seen[base] = seen.get(base, 0) + 1
            anchor = f"{base}-{seen[base]}"
        found.add(anchor)
    # Code in headings contributes to their slugs, but a literal HTML tag in
    # an inline code span creates no HTML anchor in the rendered document.
    html = CODE_SPAN.sub(blank, "\n".join(lines))
    for match in HTML_ANCHOR.finditer(html):
        found.add(match.group(1) or match.group(2))
    return found


def destination(match: re.Match) -> str:
    return match["dest1"] if match["dest1"] is not None else match["dest2"] or ""


def inline_links(masked: str, start: int, end: int) -> list[tuple[int, str]]:
    """Inline links between two offsets, including any inside a link's text."""
    found = []
    for match in INLINE_LINK.finditer(masked, start, end):
        found.append((match.start(), destination(match)))
        found += inline_links(masked, match.start("text"), match.end("text"))
    return found


def links_in(text: str) -> list[tuple[int, str]]:
    """(offset, destination) for every link the file renders."""
    masked = CODE_SPAN.sub(blank, mask_blocks(text))
    found = inline_links(masked, 0, len(masked))
    for pattern in (DEFINITION, HTML_LINK):
        found += [(match.start(), destination(match)) for match in pattern.finditer(masked)]
    return sorted(found)


class Repository:
    """The files git would publish from one work tree, and their anchors."""

    def __init__(self, root: str) -> None:
        self.root = root
        listing = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=True).stdout
        # The index still lists a tracked file deleted from the work tree.
        self.files = {f for f in listing.split("\0") if f and os.path.lexists(os.path.join(root, f))}
        self.directories = {"."}
        for f in self.files:
            parent = posixpath.dirname(f)
            while parent and parent not in self.directories:
                self.directories.add(parent)
                parent = posixpath.dirname(parent)
        self._texts: dict[str, str] = {}
        self._anchors: dict[str, set[str]] = {}

    def text(self, rel: str) -> str:
        if rel not in self._texts:
            with open(os.path.join(self.root, rel), encoding="utf-8", errors="replace") as handle:
                self._texts[rel] = handle.read()
        return self._texts[rel]

    def anchors(self, rel: str) -> set[str]:
        if rel not in self._anchors:
            self._anchors[rel] = anchors_in(self.text(rel))
        return self._anchors[rel]

    def problem(self, document: str, destination: str) -> str | None:
        """Why a relative link from document to destination is broken, or None."""
        if not destination:
            return "the link is empty"
        path, _, anchor = destination.partition("#")
        path, anchor = unquote(path.split("?", 1)[0]), unquote(anchor)
        if not path:
            rel = document
        elif path.startswith("/"):
            rel = posixpath.normpath(path.lstrip("/") or ".")
        else:
            rel = posixpath.normpath(posixpath.join(posixpath.dirname(document), path))
        if rel == ".." or rel.startswith("../"):
            return "points outside the repository"
        if rel in self.directories:
            return f"#{anchor} cannot name a place in a directory" if anchor else None
        if rel not in self.files:
            if os.path.lexists(os.path.join(self.root, rel)):
                return f"{rel} exists here but git ignores it, so it is not published"
            return f"no such file: {rel}"
        if not anchor:
            return None
        if rel.lower().endswith(".md"):
            if anchor in self.anchors(rel):
                return None
            return f"no heading in {rel} gives #{anchor}"
        lines = LINE_ANCHOR.fullmatch(anchor)
        if not lines:
            return f"#{anchor} cannot be checked in {rel}, which is not Markdown"
        count = self.text(rel).count("\n") + (not self.text(rel).endswith("\n"))
        last = int(lines.group(2) or lines.group(1))
        if last > count:
            return f"{rel} has {count} lines, so #{anchor} is past its end"
        return None


def work_tree() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    root = work_tree()
    if root is None:
        print(f"[ERROR] not inside a git work tree: {os.getcwd()}", file=sys.stderr)
        return 1
    repository = Repository(root)
    if args.files:
        documents = []
        for name in args.files:
            rel = os.path.relpath(os.path.abspath(name), root).replace(os.sep, "/")
            error = (f"not a file: {name}" if not os.path.isfile(name)
                     else f"outside the repository at {root}: {name}" if rel.startswith("../")
                     else "")
            if error:
                print(f"[ERROR] {error}", file=sys.stderr)
                print("Try 'check_doc_links.py --help' for more information.", file=sys.stderr)
                return 2
            documents.append(rel)
    else:
        documents = sorted(f for f in repository.files if f.lower().endswith(".md"))

    checked = external = broken = 0
    for document in documents:
        text = repository.text(document)
        line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        for offset, destination in links_in(text):
            if SCHEME.match(destination):
                external += 1
                continue
            checked += 1
            problem = repository.problem(document, destination)
            if problem:
                broken += 1
                line = bisect.bisect_right(line_starts, offset)
                print(f"{document}:{line}: ({destination}) -- {problem}")
    print(f"Checked {checked} links in {len(documents)} Markdown files: {broken} broken. "
          f"{external} external links were not checked (offline).")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
