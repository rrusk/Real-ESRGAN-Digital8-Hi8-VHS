"""PCIe diagnostic must report completed transfers and follow the CUDA device."""
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "pipeline_tools/pcie_transfer_diagnostic.py"
spec = importlib.util.spec_from_file_location("pcie_transfer_diagnostic", TOOL)
diagnostic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagnostic)


@pytest.mark.parametrize("flag", ["--help", "--version"])
def test_help_and_version_work_without_pytorch(flag):
    result = subprocess.run([sys.executable, "-S", str(TOOL), flag], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "pcie_transfer_diagnostic.py" in result.stdout


@pytest.mark.parametrize("argv", [
    ["--seconds", "nan"], ["--seconds", "inf"], ["--seconds", "0"],
    ["--buffer-mib", "0"], ["--buffer-mib", "-1"], ["--trials", "0"], ["--device", "-1"],
    ["--unknown-option"], ["--seconds"],
])
def test_invalid_options_are_rejected_before_cuda_initialization(argv):
    with pytest.raises(SystemExit) as exc:
        diagnostic.parse_args(argv)
    assert exc.value.code == 2


def test_missing_pytorch_names_the_environment_to_use(tmp_path):
    # A standalone copy has no repository environment to switch into.
    tool = tmp_path / TOOL.name
    shutil.copyfile(TOOL, tool)
    result = subprocess.run([sys.executable, "-S", str(tool)], capture_output=True, text=True)
    assert result.returncode == 1
    assert "INSTALL.md" in result.stderr and "Traceback" not in result.stderr
    assert not result.stdout


def test_pci_address_comes_from_current_context_not_cuda_or_nvml_ordinal(monkeypatch):
    def get_device(pointer):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_int))[0] = 5
        return 0

    def get_bus_id(buffer, size, device):
        assert size >= 17 and device.value == 5
        buffer.value = b"00000000:65:00.0"
        return 0

    driver = SimpleNamespace(cuCtxGetDevice=get_device, cuDeviceGetPCIBusId=get_bus_id)
    monkeypatch.setattr(diagnostic.ctypes, "CDLL", lambda name: driver)
    assert diagnostic.current_pci_bus_id() == "0000:65:00.0"


def test_unavailable_pci_lookup_is_nonfatal(monkeypatch):
    driver = SimpleNamespace(cuCtxGetDevice=lambda pointer: 3)
    monkeypatch.setattr(diagnostic.ctypes, "CDLL", lambda name: driver)
    assert diagnostic.current_pci_bus_id() is None


@pytest.mark.parametrize("telemetry", [True, False])
def test_throughput_times_completed_copies_and_handles_missing_sysfs(tmp_path, monkeypatch, telemetry):
    if telemetry:
        (tmp_path / "current_link_speed").write_text("16.0 GT/s PCIe\n")
        (tmp_path / "current_link_width").write_text("8\n")
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(diagnostic.time, "perf_counter", lambda: clock.now)

    def transfer():
        clock.now += 0.5  # Represents a copy followed by synchronization.

    result = diagnostic.measure_transfer(transfer, 100_000_000, 1.0, tmp_path)
    assert result["copies"] == 2
    assert result["seconds"] == 1.0
    assert result["GB_per_second"] == 0.2  # Decimal GB/s, not GiB/s.
    label = "16.0 GT/s PCIe x8" if telemetry else "unavailable"
    assert result["link_samples"] == {label: 2}


def test_no_cuda_is_a_clear_failure_before_buffers_are_allocated():
    torch = SimpleNamespace(set_num_threads=lambda n: None, cuda=SimpleNamespace(is_available=lambda: False))
    with pytest.raises(RuntimeError, match="CUDA is unavailable"):
        diagnostic.run(torch, diagnostic.parse_args([]))


def test_bootstrap_preserves_arguments_and_sets_activation_environment(tmp_path, monkeypatch):
    tool = tmp_path / "project with spaces & ü" / "pipeline_tools" / TOOL.name
    python = tool.parents[1] / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(diagnostic, "__file__", str(tool))
    monkeypatch.setattr(diagnostic.sys, "prefix", "/base")
    monkeypatch.setattr(diagnostic.sys, "base_prefix", "/base")
    monkeypatch.setenv("PYTHONHOME", "/incompatible")
    monkeypatch.setenv("PATH", "/usr/bin")
    calls = []
    monkeypatch.setattr(diagnostic.os, "execve", lambda *args: calls.append(args))
    diagnostic.ensure_virtualenv(["--json", "--seconds", "1"])
    executable, argv, env = calls[0]
    assert executable == str(python)
    assert argv == [str(python), str(tool), "--json", "--seconds", "1"]
    assert env["VIRTUAL_ENV"] == str(python.parents[1])
    assert env["PATH"] == f"{python.parent}{os.pathsep}/usr/bin"
    assert "PYTHONHOME" not in env
    assert os.environ["PYTHONHOME"] == "/incompatible"  # The parent environment is unchanged.


def test_explicit_virtual_environment_is_respected(monkeypatch):
    monkeypatch.setattr(diagnostic.sys, "prefix", "/chosen/venv")
    monkeypatch.setattr(diagnostic.sys, "base_prefix", "/base")
    monkeypatch.setattr(diagnostic.os, "execve", lambda *args: pytest.fail("unexpected re-execution"))
    diagnostic.ensure_virtualenv([])


def test_bootstrap_reaches_repository_python_without_running_gpu_work(tmp_path):
    root = tmp_path / "project with spaces & ü"
    tool = root / "pipeline_tools" / TOOL.name
    tool.parent.mkdir(parents=True)
    shutil.copyfile(TOOL, tool)
    venv = root / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    python = venv / "bin/python"
    site = subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                          capture_output=True, text=True, check=True).stdout.strip()
    (Path(site) / "torch.py").write_text(
        "import json, os, sys\n"
        "from types import SimpleNamespace\n"
        "print('BOOTSTRAP=' + json.dumps({'prefix': sys.prefix, 'venv': os.environ.get('VIRTUAL_ENV'),\n"
        "                                'argv': sys.argv[1:]}), file=sys.stderr)\n"
        "def set_num_threads(n): pass\n"
        "cuda = SimpleNamespace(is_available=lambda: False)\n")
    system_python = Path(sys.base_prefix) / "bin/python3"
    argv = ["--seconds", "0.01", "--json"]
    result = subprocess.run([str(system_python), str(tool), *argv], capture_output=True, text=True, timeout=15)
    assert result.returncode == 1 and "CUDA is unavailable" in result.stderr
    record = next(line.removeprefix("BOOTSTRAP=") for line in result.stderr.splitlines()
                  if line.startswith("BOOTSTRAP="))
    assert json.loads(record) == {"prefix": str(venv), "venv": str(venv), "argv": argv}
    assert not result.stdout  # Interpreter-switch notices must not contaminate JSON.


@pytest.fixture
def report_records():
    return [
        {"event": "environment", "version": "1.1.0", "gpu": "Test GPU", "device": 0,
         "pci_bus_id": "0000:65:00.0", "max_link_speed": "16.0 GT/s PCIe", "max_link_width": "8",
         "driver": "test-driver", "torch": "test-torch", "cuda": "test-cuda", "buffer_MiB": 256,
         "trials": 2, "seconds_per_direction": 3.0},
        {"event": "transfer", "trial": 1, "direction": "HtoD", "GB_per_second": 12.17,
         "link_samples": {"2.5 GT/s PCIe x8": 1, "16.0 GT/s PCIe x8": 135}},
        {"event": "transfer", "trial": 1, "direction": "DtoH", "GB_per_second": 13.08,
         "link_samples": {"unavailable": 146}},
        {"event": "complete", "verification": "passed"},
    ]


def test_default_report_explains_directions_and_preserves_link_transitions(report_records, capsys):
    assert not diagnostic.parse_args([]).json
    for record in report_records:
        diagnostic.emit(record)
    text = capsys.readouterr().out
    for expected in ["Test GPU", "Maximum link: Gen 4 x8", "CPU -> GPU", "GPU -> CPU", "12.17", "13.08",
                     "Gen 1 x8 (1)", "Gen 4 x8 (135)", "unavailable (146)", "Data verification: PASSED"]:
        assert expected in text


def test_json_mode_keeps_records_machine_readable(report_records, capsys):
    assert diagnostic.parse_args(["--json"]).json
    for record in report_records:
        diagnostic.emit(record, json_output=True)
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == report_records
