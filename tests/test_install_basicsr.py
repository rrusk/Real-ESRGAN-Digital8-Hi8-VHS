"""dev_tools/install_basicsr.py fixes BasicSR's setup.py and builds it with the installed stack.

Nothing here downloads or runs pip: fetching and pip's subprocess are replaced,
and the archive is a small stand-in built by the test. The get_version tests run
the real function text under the interpreter running the suite, so each Python
the CI matrix covers exercises them.
"""
import ast
import hashlib
import importlib.util
import io
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "dev_tools" / "install_basicsr.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("install_basicsr", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_sdist(path, setup_text, extra=()):
    """Write a stand-in basicsr-1.4.2.tar.gz; return its SHA-256."""
    with tarfile.open(path, "w:gz") as tar:
        for name, text in (("basicsr-1.4.2/setup.py", setup_text),
                           ("basicsr-1.4.2/basicsr/version.py", "__version__ = '1.4.2'\n"),
                           *extra):
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Pip:
    """Stands in for subprocess.run; records each command and the setup.py it would build."""

    def __init__(self, status=0):
        self.status = status
        self.commands = []
        self.setup_text = None

    def __call__(self, command, *args, **kwargs):
        self.commands.append(command)
        self.setup_text = (Path(command[-1]) / "setup.py").read_text()
        return subprocess.CompletedProcess(command, self.status)


@pytest.fixture
def tool(monkeypatch):
    module = load_tool()
    monkeypatch.setattr(module, "running_in_venv", lambda: True)
    monkeypatch.setattr(module, "installed_version", lambda: None)
    monkeypatch.setattr(module, "torch_available", lambda: True)
    return module


@pytest.fixture
def sdist(tmp_path, tool, monkeypatch):
    """Serve a stand-in archive with the stock get_version(); .fetched lists the URLs asked for."""
    archive = tmp_path / "basicsr-1.4.2.tar.gz"
    setup_text = "version_file = 'basicsr/version.py'\n\n\n" + tool.STOCK_GET_VERSION
    monkeypatch.setattr(tool, "SDIST_SHA256", write_sdist(archive, setup_text))
    served = SimpleNamespace(path=archive, fetched=[])

    def fetch(url, destination):
        served.fetched.append(url)
        shutil.copyfile(archive, destination)

    monkeypatch.setattr(tool, "fetch", fetch)
    return served


def test_builds_the_fixed_source_without_isolation_or_dependencies(tool, sdist, monkeypatch, capsys):
    pip = Pip()
    monkeypatch.setattr(tool.subprocess, "run", pip)
    assert tool.main([]) == 0
    assert sdist.fetched == [tool.SDIST_URL]
    [command] = pip.commands
    assert command[:4] == [sys.executable, "-m", "pip", "install"]
    assert "--no-build-isolation" in command
    assert "--no-deps" in command
    assert tool.FIXED_GET_VERSION in pip.setup_text
    assert tool.STOCK_GET_VERSION not in pip.setup_text
    assert "[OK]   Installed basicsr 1.4.2" in capsys.readouterr().out


def test_checksum_mismatch_stops_before_pip(tool, sdist, monkeypatch, capsys):
    pip = Pip()
    monkeypatch.setattr(tool.subprocess, "run", pip)
    monkeypatch.setattr(tool, "SDIST_SHA256", "0" * 64)
    assert tool.main([]) == 1
    assert pip.commands == []
    assert "but PyPI publishes" in capsys.readouterr().err


def test_unfamiliar_setup_py_is_not_rewritten_or_built(tool, tmp_path, monkeypatch, capsys):
    archive = tmp_path / "other.tar.gz"
    monkeypatch.setattr(tool, "SDIST_SHA256", write_sdist(archive, "print('a different release')\n"))
    monkeypatch.setattr(tool, "fetch", lambda url, destination: shutil.copyfile(archive, destination))
    pip = Pip()
    monkeypatch.setattr(tool.subprocess, "run", pip)
    assert tool.main([]) == 1
    assert pip.commands == []
    assert "does not contain BasicSR 1.4.2's get_version()" in capsys.readouterr().err


def test_member_outside_the_archive_root_is_refused(tool, tmp_path, monkeypatch, capsys):
    archive = tmp_path / "escape.tar.gz"
    setup_text = "version_file = 'basicsr/version.py'\n\n\n" + tool.STOCK_GET_VERSION
    digest = write_sdist(archive, setup_text, extra=(("../escape.txt", "outside\n"),))
    monkeypatch.setattr(tool, "SDIST_SHA256", digest)
    monkeypatch.setattr(tool, "fetch", lambda url, destination: shutil.copyfile(archive, destination))
    pip = Pip()
    monkeypatch.setattr(tool.subprocess, "run", pip)
    assert tool.main([]) == 1
    assert pip.commands == []
    assert "could not unpack" in capsys.readouterr().err


def test_pip_failure_is_reported(tool, sdist, monkeypatch, capsys):
    monkeypatch.setattr(tool.subprocess, "run", Pip(status=1))
    assert tool.main([]) == 1
    assert "pip could not build basicsr 1.4.2 (exit 1)" in capsys.readouterr().err


def test_installed_release_is_skipped_without_downloading(tool, monkeypatch, capsys):
    monkeypatch.setattr(tool, "installed_version", lambda: "1.4.2")
    monkeypatch.setattr(tool, "fetch", lambda *args: pytest.fail("downloaded although installed"))
    assert tool.main([]) == 0
    assert "[SKIP] basicsr 1.4.2 is already installed" in capsys.readouterr().out


def test_refuses_to_install_outside_a_virtual_environment(tool, monkeypatch, capsys):
    monkeypatch.setattr(tool, "running_in_venv", lambda: False)
    monkeypatch.setattr(tool, "fetch", lambda *args: pytest.fail("downloaded outside a venv"))
    assert tool.main([]) == 1
    assert "Not running inside a virtual environment" in capsys.readouterr().err


def test_missing_torch_is_reported_before_downloading(tool, monkeypatch, capsys):
    monkeypatch.setattr(tool, "torch_available", lambda: False)
    monkeypatch.setattr(tool, "fetch", lambda *args: pytest.fail("downloaded without torch"))
    assert tool.main([]) == 1
    assert "torch is not installed" in capsys.readouterr().err


def test_python_without_tar_filters_is_refused_before_downloading(tool, monkeypatch, capsys):
    """Python before 3.10.12 and 3.11.4 has no tarfile extraction filters."""
    monkeypatch.delattr(tool.tarfile, "data_filter")
    monkeypatch.setattr(tool, "fetch", lambda *args: pytest.fail("downloaded without tar filters"))
    monkeypatch.setattr(tool.subprocess, "run", lambda *args, **kwargs: pytest.fail("ran pip"))
    assert tool.main([]) == 1
    err = capsys.readouterr().err
    assert "lacks tarfile extraction filters" in err
    assert "3.10.12, 3.11.4 or a later release" in err


def test_fix_is_idempotent(tool, tmp_path):
    setup_py = tmp_path / "setup.py"
    setup_py.write_text("version_file = 'v.py'\n" + tool.FIXED_GET_VERSION)
    before = setup_py.read_text()
    tool.fix_setup(setup_py)
    assert setup_py.read_text() == before


def get_version_from(source, version_file):
    """Run a get_version() definition, as text, against version_file."""
    namespace = {"version_file": str(version_file)}
    exec(compile(source, "<get_version>", "exec"), namespace)
    return namespace["get_version"]()


@pytest.fixture
def version_file(tmp_path):
    path = tmp_path / "version.py"
    path.write_text("__version__ = '9.8.7'\n")
    return path


def test_fixed_get_version_reads_the_version(version_file):
    assert get_version_from(load_tool().FIXED_GET_VERSION, version_file) == "9.8.7"


def test_stock_get_version_fails_from_python_3_13(version_file):
    """The reason the tool exists: exec() bindings vanish from locals() under PEP 667."""
    stock = load_tool().STOCK_GET_VERSION
    if sys.version_info >= (3, 13):
        with pytest.raises(KeyError, match="__version__"):
            get_version_from(stock, version_file)
    else:
        assert get_version_from(stock, version_file) == "9.8.7"


def test_repository_setup_py_get_version_reads_the_version(version_file):
    tree = ast.parse((ROOT / "setup.py").read_text())
    function = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == "get_version")
    assert get_version_from(ast.unparse(function), version_file) == "9.8.7"


def run_tool(*args):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True)


def test_help_and_version():
    result = run_tool("--help")
    assert result.returncode == 0
    assert result.stdout.startswith("Usage: install_basicsr.py [OPTIONS]")
    assert "Exit status:" in result.stdout
    result = run_tool("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"install_basicsr.py {load_tool().__version__}"


def test_unknown_option_is_a_usage_error():
    result = run_tool("--bogus")
    assert result.returncode == 2
    assert "Try 'install_basicsr.py --help' for more information." in result.stderr
    assert "Exit status:" not in result.stderr
