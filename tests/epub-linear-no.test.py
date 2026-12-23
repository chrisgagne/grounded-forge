#!/usr/bin/env python3
"""EPUB conversion tests: a `linear="no"` copyright page survives, and the gate sees it go missing.

pandoc leaves spine documents marked `linear="no"` out of its output, and
publishers mark title, copyright, series and dedication pages that way. The
fixture EPUB, built here, has a nav document, a non-linear copyright page and
one chapter, in that spine order. These cases lock in:

- scripts/epub-keep-notes.py's copy drops `linear="no"` from the OPF and keeps
  the spine order;
- run end to end, it keeps the copyright page's text, before the chapter
  (skipped when pandoc isn't installed);
- scripts/check-epub-coverage.py fails a conversion that lacks the copyright
  page, and names the copyright page, even though the gap starts in the nav
  document.

No test framework, matching tests/refile.test.py: each case succeeds silently
or raises; the runner collects failures, prints a summary, exits non-zero.

Usage:
    python3 tests/epub-linear-no.test.py
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CONVERTER = REPO_ROOT / 'scripts' / 'epub-keep-notes.py'
GATE = REPO_ROOT / 'scripts' / 'check-epub-coverage.py'

spec = importlib.util.spec_from_file_location('epub_keep_notes', CONVERTER)
keep_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keep_notes)

LICENCE = ('Copyright 2026 by the Fixture Press. This work is licensed under a Creative Commons '
           'Attribution NonCommercial licence, which lets readers share and adapt the material for '
           'any purpose other than commercial gain, provided that they credit the original author '
           'and say plainly what changes they made to it.')
CHAPTER = ('The river ran past the mill where the old keeper counted every barrel that left the yard '
           'before dawn. Nobody in the village could remember a morning when the wheel had stopped '
           'turning, not even the oldest woman, who claimed she had watched it built.')


def page(title: str, body: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
            f'<head><title>{title}</title></head><body>{body}</body></html>')


def build_fixture(path: Path) -> None:
    opf = ('<?xml version="1.0" encoding="utf-8"?>'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">fixture</dc:identifier>'
           '<dc:title>Fixture</dc:title><dc:language>en</dc:language>'
           '<meta property="dcterms:modified">2026-12-23T00:00:00Z</meta></metadata>'
           '<manifest>'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           '<item id="copy" href="copyright.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
           '</manifest>'
           '<spine><itemref idref="nav"/><itemref idref="copy" linear="no"/><itemref idref="ch1"/></spine>'
           '</package>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        z.writestr('META-INF/container.xml',
                   '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr('OEBPS/content.opf', opf)
        z.writestr('OEBPS/nav.xhtml', page('Contents', '<nav epub:type="toc"><ol>'
                                       '<li><a href="ch1.xhtml">Chapter One</a></li></ol></nav>'))
        z.writestr('OEBPS/copyright.xhtml', page('Copyright', f'<section epub:type="copyright-page"><p>{LICENCE}</p></section>'))
        z.writestr('OEBPS/ch1.xhtml', page('Chapter One', f'<h1>Chapter One</h1><p>{CHAPTER}</p>'))


def gate(epub: Path, md: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GATE), str(epub), str(md)], capture_output=True, text=True)


def test_copy_drops_linear_no_and_keeps_spine_order(tmp: Path) -> None:
    src, dst = tmp / 'book.epub', tmp / 'copy.epub'
    build_fixture(src)
    _, linear = keep_notes.keep_notes_copy(src, dst)
    assert linear == 1, linear
    with zipfile.ZipFile(dst) as z:
        opf = z.read('OEBPS/content.opf').decode()
        assert z.namelist()[0] == 'mimetype'
    assert 'linear' not in opf, opf
    assert re.findall(r'idref="(\w+)"', opf) == ['nav', 'copy', 'ch1'], opf


def test_converter_keeps_copyright_page(tmp: Path) -> None:
    if not shutil.which('pandoc'):
        print('  skip: pandoc not installed')
        return
    src, out = tmp / 'book.epub', tmp / 'book.md'
    build_fixture(src)
    subprocess.run([sys.executable, str(CONVERTER), str(src), str(out)], check=True, capture_output=True)
    md = ' '.join(out.read_text().split())
    assert 'Creative Commons Attribution NonCommercial licence' in md, md
    assert md.index('Fixture Press') < md.index('# Chapter One'), md
    result = gate(src, out)
    assert result.returncode == 0, result.stdout


def test_gate_flags_missing_copyright_page(tmp: Path) -> None:
    src, md = tmp / 'book.epub', tmp / 'lossy.md'
    build_fixture(src)
    md.write_text(f'# Chapter One\n\n{CHAPTER}\n')
    result = gate(src, md)
    assert result.returncode == 1, result.stdout
    gap = next(line for line in result.stdout.splitlines() if 'words:' in line)
    assert 'OEBPS/copyright.xhtml' in gap, gap


def main() -> int:
    cases = [v for k, v in globals().items() if k.startswith('test_') and callable(v)]
    failed = []
    for case in cases:
        with tempfile.TemporaryDirectory() as d:
            try:
                case(Path(d))
                print(f'ok    {case.__name__}')
            except Exception as e:  # noqa: BLE001
                print(f'FAIL  {case.__name__}: {type(e).__name__}: {e}')
                failed.append(case.__name__)
    print(f'\n{len(cases) - len(failed)}/{len(cases)} passed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
