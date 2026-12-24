#!/usr/bin/env python3
"""Install BasicSR 1.4.2 from its PyPI source, built against the installed torch.

BasicSR 1.4.2 is published only as source, so pip must run its setup.py to
build it. That setup.py reads its own version with

    exec(compile(f.read(), version_file, 'exec'))
    return locals()['__version__']

From Python 3.13, locals() in a function no longer sees names bound by exec()
without an explicit namespace (PEP 667), so the build stops with
KeyError: '__version__' before pip has read the package metadata. pip cannot
even download the source then, because downloading runs the same setup.py.

This tool fetches the release archive itself and checks it against the SHA-256
that PyPI publishes. It rewrites that one function to exec into a dictionary
and installs the result with pip. The rewritten function returns the same
version on every supported Python, so they all install BasicSR the same way.

The build runs without isolation and without dependencies. BasicSR's setup.py
imports torch, and an isolated build would download a second torch to satisfy
it. Install numpy, cython and the pinned torch first; `pip install -r
requirements.txt` adds BasicSR's runtime dependencies afterwards, and
dev_tools/patch_basicsr.py then repairs the installed package's imports.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from importlib import metadata
from pathlib import Path

__version__ = "1.0.0"

BASICSR_VERSION = "1.4.2"
SDIST_NAME = f"basicsr-{BASICSR_VERSION}.tar.gz"
SDIST_URL = ("https://files.pythonhosted.org/packages/86/41/"
             "00a6b000f222f0fa4c6d9e1d6dcc9811a374cabb8abb9d408b77de39648c/" + SDIST_NAME)
# The digest PyPI publishes for SDIST_NAME. A download that differs is refused.
SDIST_SHA256 = "b89b595a87ef964cda9913b4d99380ddb6554c965577c0c10cb7b78e31301e87"
DOWNLOAD_TIMEOUT_SECONDS = 60

STOCK_GET_VERSION = """\
def get_version():
    with open(version_file, 'r') as f:
        exec(compile(f.read(), version_file, 'exec'))
    return locals()['__version__']
"""
FIXED_GET_VERSION = """\
def get_version():
    namespace = {}
    with open(version_file, 'r') as f:
        exec(compile(f.read(), version_file, 'exec'), namespace)
    return namespace['__version__']
"""


class InstallError(RuntimeError):
    """BasicSR could not be installed; the message says why."""


class ArgumentParser(argparse.ArgumentParser):
    def format_help(self):
        return super().format_help().replace("usage:", "Usage:", 1)

    def format_usage(self):
        return super().format_usage().replace("usage:", "Usage:", 1)

    def error(self, message):
        self.exit(
            2,
            f"[ERROR] {message}\n"
            f"Try '{self.prog} --help' for more information.\n",
        )


def build_parser():
    parser = ArgumentParser(
        prog=Path(sys.argv[0]).name,
        usage="%(prog)s [OPTIONS]",
        description=(
            "Description:\n"
            f"  Download BasicSR {BASICSR_VERSION}'s source from PyPI, check its "
            "SHA-256, fix\n"
            "  its setup.py for Python 3.13 and later, and install it into this\n"
            "  interpreter's virtual environment without build isolation or\n"
            f"  dependencies. An installed BasicSR {BASICSR_VERSION} is left "
            "alone."
        ),
        epilog=(
            "Exit status:\n"
            "  0  installed, or already installed\n"
            "  1  not installed: see the [ERROR] line\n"
            "  2  command-line error\n\n"
            "Dependencies:\n"
            "  Python 3.10.12, 3.11.4 or later, for tarfile's extraction "
            "filters;\n"
            "  pip, and numpy, cython and torch already installed in the "
            "environment"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    options = parser.add_argument_group("Options")
    options.add_argument("-h", "--help", action="help", help="show this help and exit")
    options.add_argument(
        "-V",
        "--version",
        action="version",
        version="%(prog)s " + __version__,
        help="show version and exit",
    )
    return parser


def running_in_venv():
    """True when this interpreter is a virtual environment's own.

    The same test verify_env.py and video_upscale_pipeline.py use.
    """
    return sys.prefix != sys.base_prefix or "VIRTUAL_ENV" in os.environ


def installed_version():
    try:
        return metadata.version("basicsr")
    except metadata.PackageNotFoundError:
        return None


def torch_available():
    return importlib.util.find_spec("torch") is not None


def tar_filters_available():
    """True when tarfile has extraction filters (Python 3.10.12, 3.11.4 and later)."""
    return hasattr(tarfile, "data_filter")


def fetch(url, destination):
    """Download url to destination."""
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response, \
                open(destination, "wb") as out:
            while True:
                block = response.read(1 << 16)
                if not block:
                    break
                out.write(block)
    except (urllib.error.URLError, OSError) as exc:
        raise InstallError(f"could not download {url}: {exc}") from exc


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def extract(archive, destination):
    """Unpack the source archive; return its top-level source directory.

    The "data" filter refuses members that would land outside destination,
    links that point out of it, and device files.
    """
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(destination, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise InstallError(f"could not unpack {SDIST_NAME}: {exc}") from exc
    source = Path(destination) / f"basicsr-{BASICSR_VERSION}"
    if not (source / "setup.py").is_file():
        raise InstallError(f"{SDIST_NAME} has no basicsr-{BASICSR_VERSION}/setup.py")
    return source


def fix_setup(setup_py):
    """Replace setup.py's get_version() with one that works on Python 3.13+.

    Refuses a setup.py that has neither form of the function, since rewriting
    an unfamiliar file could build a different package than the one pinned.
    """
    text = Path(setup_py).read_text(encoding="utf-8")
    if FIXED_GET_VERSION in text:
        return
    if text.count(STOCK_GET_VERSION) != 1:
        raise InstallError(
            f"{setup_py} does not contain BasicSR {BASICSR_VERSION}'s get_version(); "
            "it was not changed or installed")
    Path(setup_py).write_text(text.replace(STOCK_GET_VERSION, FIXED_GET_VERSION),
                              encoding="utf-8")


def run_pip(source):
    """Build and install source into this environment. Returns pip's exit status."""
    command = [sys.executable, "-m", "pip", "install",
               "--no-build-isolation", "--no-deps", str(source)]
    # pip writes straight to the terminal or log; flush so its lines follow ours.
    sys.stdout.flush()
    return subprocess.run(command).returncode


def install():
    """Install BasicSR; raise InstallError on any failure."""
    with tempfile.TemporaryDirectory(prefix="install_basicsr.") as work:
        archive = Path(work) / SDIST_NAME
        print(f"[INFO] Downloading {SDIST_URL}")
        fetch(SDIST_URL, archive)
        actual = sha256_of(archive)
        if actual != SDIST_SHA256:
            raise InstallError(
                f"{SDIST_NAME} has SHA-256 {actual}, but PyPI publishes "
                f"{SDIST_SHA256}; nothing was installed")
        print(f"[OK]   SHA-256 matches PyPI's: {actual}")
        source = extract(archive, Path(work) / "source")
        fix_setup(source / "setup.py")
        print("[INFO] setup.py get_version() now reads the version into a dictionary "
              "(needed on Python 3.13 and later)")
        print(f"[INFO] Building basicsr {BASICSR_VERSION} against the installed torch "
              "(no build isolation, no dependencies)")
        status = run_pip(source)
        if status != 0:
            raise InstallError(f"pip could not build basicsr {BASICSR_VERSION} (exit {status})")


def main(argv=None):
    build_parser().parse_args(argv)

    if not running_in_venv():
        print(f"[ERROR] Not running inside a virtual environment: {sys.executable}", file=sys.stderr)
        print("        Run it with the environment's own interpreter:", file=sys.stderr)
        print("          venv/bin/python dev_tools/install_basicsr.py", file=sys.stderr)
        return 1

    version = installed_version()
    if version == BASICSR_VERSION:
        print(f"[SKIP] basicsr {BASICSR_VERSION} is already installed; nothing was built.")
        return 0
    if not tar_filters_available():
        print(f"[ERROR] Python {sys.version.split()[0]} lacks tarfile extraction filters, which "
              "unpack the source safely.", file=sys.stderr)
        print("        Use Python 3.10.12, 3.11.4 or a later release.", file=sys.stderr)
        return 1
    if not torch_available():
        print("[ERROR] torch is not installed in this environment, and BasicSR's setup.py "
              "imports it.", file=sys.stderr)
        print("        Install numpy, cython and torch first (INSTALL.md, Python packages).",
              file=sys.stderr)
        return 1

    try:
        install()
    except InstallError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    print(f"[OK]   Installed basicsr {BASICSR_VERSION}"
          + (f" in place of {version}" if version else ""))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[ERROR] Interrupted; the temporary download was removed.", file=sys.stderr)
        sys.exit(130)
