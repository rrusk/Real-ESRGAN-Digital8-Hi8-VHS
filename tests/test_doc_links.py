"""tests/check_doc_links.py: each rule, and each way a link could slip past it."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tests/check_doc_links.py"

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git is required")


def write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def check(cwd, *files):
    return subprocess.run([sys.executable, str(TOOL), *map(str, files)], cwd=cwd,
                          capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)


def reported(result):
    """(file, line, destination, reason) for each broken link, in report order."""
    found = []
    for line in result.stdout.splitlines()[:-1]:
        place, _, rest = line.partition(": (")
        file, _, number = place.rpartition(":")
        destination, _, reason = rest.partition(") -- ")
        found.append((file, int(number), destination, reason))
    return found


@pytest.fixture(autouse=True)
def no_repository_above(tmp_path, monkeypatch):
    """git must not find a repository above a test's scratch directory."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    write(repo, ".gitignore", "*_wrapper.md\n")
    write(repo, "local_wrapper.md", "# Local only\n")
    write(repo, "tools/run.sh", "#!/bin/sh\necho one\necho two\n")
    write(repo, "docs/other.md", '# Other heading\n\n<a id="custom-place"></a>\n')
    write(repo, "notes/with space.md", "# Notes\n")
    return repo


GOOD = """\
# Guide

## Choose quality with `--crf`

## Setup

## Setup

Intro text
==========

## Hi8 → DV & VHS

## `enhance_tape_distribution.sh`

## *Emphasis* and __strong__

## [Linked](other.md) heading

## C# notes ##

[quality](#choose-quality-with---crf) [second setup](#setup-1) [setext](#intro-text)
[arrow](#hi8--dv--vhs) [code](#enhance_tape_distributionsh) [emphasis](#emphasis-and-strong)
[linked](#linked-heading) [closing hashes](#c-notes)
[directory](../tools/) [line](../tools/run.sh#L2) [range](../tools/run.sh#L1-L3)
[angle](<../notes/with space.md>) [encoded](../notes/with%20space.md)
[titled](other.md "Title") [from root](/docs/other.md#other-heading) [html id](other.md#custom-place)
[wrapped
text](other.md) [![badge](../tools/run.sh)](other.md) [top](#) [web](https://example.com)
<a href="other.md">html</a> [ref]

[ref]: other.md#other-heading
"""


def test_every_supported_form_resolves(repo):
    write(repo, "docs/guide.md", GOOD)
    result = check(repo, "docs/guide.md")
    assert result.returncode == 0, result.stdout + result.stderr
    # 23 checked: the link in a heading, the image inside a link and the
    # reference definition are each counted.
    assert result.stdout == ("Checked 23 links in 1 Markdown files: 0 broken. "
                             "1 external links were not checked (offline).\n")


@pytest.mark.parametrize("headings, anchors", [
    (["Setup", "Setup-1", "Setup"], ["setup", "setup-1", "setup-2"]),
    (["Setup", "Setup", "Setup-1", "Setup"], ["setup", "setup-1", "setup-1-1", "setup-2"]),
    (["Setup", "Setup-1", "Setup-2", "Setup", "Setup"],
     ["setup", "setup-1", "setup-2", "setup-3", "setup-4"]),
])
def test_numbered_headings_and_generated_suffixes_have_unique_anchors(repo, headings, anchors):
    text = "\n\n".join(f"## {heading}" for heading in headings)
    text += "\n\n" + " ".join(f"[section {i}](#{anchor})" for i, anchor in enumerate(anchors))
    write(repo, "headings.md", text + "\n")
    result = check(repo, "headings.md")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"Checked {len(anchors)} links" in result.stdout


@pytest.mark.parametrize("code", [
    '`<a id="ghost"></a>`',
    '``<a name="ghost">`</a>``',
    '`<span id="ghost"></span>`',
])
def test_inline_code_does_not_create_an_html_anchor(repo, code):
    write(repo, "anchors.md", f'''# Anchors

{code}

<a id="real"></a>
<a name="also-real"></a>
[real](#real) [also real](#also-real) [literal tag](#ghost)
''')
    result = check(repo, "anchors.md")
    assert result.returncode == 1, result.stdout + result.stderr
    assert reported(result) == [
        ("anchors.md", 7, "#ghost", "no heading in anchors.md gives #ghost"),
    ]


BROKEN = """\
# Broken

[missing](missing.md)
[anchor](other.md#nope)
[ignored](../local_wrapper.md)
[outside](../../elsewhere.md)
[non-markdown anchor](../tools/run.sh#intro)
[past the end](../tools/run.sh#L9)
[directory anchor](../tools/#x)
[deleted](gone.md)
[fenced heading](#only-in-a-fence)
![image](missing.png)
<a href="missing.html">html</a>
[empty]()
[an image inside a link: ![x](absent.png)](other.md)

[ref]: missing-ref.md

```text
## Only in a fence
```
"""


def test_each_broken_form_is_reported_at_its_line(repo):
    write(repo, "docs/broken.md", BROKEN)
    gone = write(repo, "docs/gone.md", "# Gone\n")
    subprocess.run(["git", "-C", str(repo), "add", "docs/gone.md"], check=True)
    gone.unlink()
    # Run from a subdirectory: the file argument is relative to it, the report
    # to the repository root.
    result = check(repo / "docs", "broken.md")
    assert result.returncode == 1
    f = "docs/broken.md"
    assert reported(result) == [
        (f, 3, "missing.md", "no such file: docs/missing.md"),
        (f, 4, "other.md#nope", "no heading in docs/other.md gives #nope"),
        (f, 5, "../local_wrapper.md",
         "local_wrapper.md exists here but git ignores it, so it is not published"),
        (f, 6, "../../elsewhere.md", "points outside the repository"),
        (f, 7, "../tools/run.sh#intro", "#intro cannot be checked in tools/run.sh, which is not Markdown"),
        (f, 8, "../tools/run.sh#L9", "tools/run.sh has 3 lines, so #L9 is past its end"),
        (f, 9, "../tools/#x", "#x cannot name a place in a directory"),
        (f, 10, "gone.md", "no such file: docs/gone.md"),
        (f, 11, "#only-in-a-fence", "no heading in docs/broken.md gives #only-in-a-fence"),
        (f, 12, "missing.png", "no such file: docs/missing.png"),
        (f, 13, "missing.html", "no such file: docs/missing.html"),
        (f, 14, "", "the link is empty"),
        (f, 15, "absent.png", "no such file: docs/absent.png"),
        (f, 17, "missing-ref.md", "no such file: docs/missing-ref.md"),
    ]
    assert result.stdout.splitlines()[-1].startswith("Checked 15 links in 1 Markdown files: 14 broken.")


CONTEXTS = """\
# Contexts

```bash
[fenced](missing-1.md)
```

~~~
[tilde fenced](missing-2.md)
~~~

1. A step:

   ```bash
   [indented fence](missing-3.md)
   ```

Inline `[code](missing-4.md)` and ``[double `tick`](missing-5.md)``.

<!-- [comment](missing-6.md) -->
<!--
[multi-line comment](missing-7.md)
-->

````markdown
```
[nested fence](missing-8.md)
```
````

[the one rendered link](missing-9.md)
"""


def test_text_that_is_not_rendered_as_a_link_is_not_checked(repo):
    write(repo, "contexts.md", CONTEXTS)
    result = check(repo, "contexts.md")
    line = CONTEXTS.splitlines().index("[the one rendered link](missing-9.md)") + 1
    assert reported(result) == [("contexts.md", line, "missing-9.md", "no such file: missing-9.md")]


def test_default_checks_what_git_would_publish(repo):
    write(repo, "docs/new.md", "[untracked but not ignored](missing.md)\n")
    write(repo, "notes_wrapper.md", "[ignored, so never published](missing.md)\n")
    result = check(repo)
    assert result.returncode == 1
    assert [r[0] for r in reported(result)] == ["docs/new.md"]
    # docs/other.md, notes/with space.md and docs/new.md; neither ignored file.
    assert "in 3 Markdown files" in result.stdout


def test_version_and_command_line_errors(tmp_path, repo):
    for flag in ("-V", "--version"):
        result = check(repo, flag)
        assert (result.returncode, result.stdout) == (0, "check_doc_links.py 1.0.0\n")
    assert "--version" in check(repo, "--help").stdout
    assert check(repo, "--definitely-not-an-option").returncode == 2
    result = check(repo, "absent.md")
    assert result.returncode == 2
    assert "[ERROR] not a file: absent.md" in result.stderr
    assert "Try 'check_doc_links.py --help'" in result.stderr
    outside = write(tmp_path, "elsewhere.md", "# Elsewhere\n")
    result = check(repo, outside)
    assert result.returncode == 2 and "outside the repository" in result.stderr


def test_outside_a_work_tree_is_an_error(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    result = check(plain)
    assert result.returncode == 1
    assert f"[ERROR] not inside a git work tree: {plain}" in result.stderr
