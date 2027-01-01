#!/usr/bin/env python3
"""Measure CPU/GPU transfer throughput and sample the active PCIe link.

Uses the repository's venv automatically when started outside a virtual
environment; nvcc is not required. Run while other GPU work is stopped.
Prints a readable report by default, or JSON lines with --json. No clocks,
power limits or driver settings are changed.
"""
import argparse
from collections import Counter
import ctypes
import json
import math
import os
from pathlib import Path
import sys
import time

__version__ = "1.1.0"


class DiagnosticParser(argparse.ArgumentParser):

    def error(self, message):
        self.exit(2, f"[ERROR] {message}\nTry '{self.prog} --help' for more information.\n")


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def positive_seconds(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be finite and greater than zero")
    return number


def parse_args(argv=None):
    parser = DiagnosticParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n"
               "  python3 pipeline_tools/pcie_transfer_diagnostic.py\n"
               "  python3 pipeline_tools/pcie_transfer_diagnostic.py --seconds 5 --trials 3\n"
               "  python3 pipeline_tools/pcie_transfer_diagnostic.py --json\n\n"
               "Dependencies:\n"
               "  CUDA-enabled PyTorch and a working NVIDIA driver. Linux sysfs supplies link telemetry.\n"
               "  No separate CUDA development toolkit is required.")
    parser.add_argument("--device", type=int, default=0,
                        help="PyTorch CUDA device index, respecting CUDA_VISIBLE_DEVICES (default: 0)")
    parser.add_argument("--buffer-mib", type=positive_int, default=256,
                        help="size of each transfer buffer in MiB (default: 256)")
    parser.add_argument("--seconds", type=positive_seconds, default=3.0,
                        help="minimum timed seconds per direction per trial (default: 3)")
    parser.add_argument("--trials", type=positive_int, default=2,
                        help="number of trials, each testing both directions (default: 2)")
    parser.add_argument("--json", action="store_true", help="print JSON lines instead of the readable report")
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if args.device < 0:
        parser.error("--device must be zero or greater")
    return args


def ensure_virtualenv(argv):
    """Re-execute with the repository interpreter; respect an explicit other venv."""
    if sys.prefix != sys.base_prefix:
        return
    venv = Path(__file__).resolve().parents[1] / "venv"
    python = venv / "bin/python"
    if not python.is_file():
        return
    env = os.environ.copy()
    env["VIRTUAL_ENV"] = str(venv)
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
    env.pop("PYTHONHOME", None)
    print(f"[INFO] Using repository virtual environment: {venv}", file=sys.stderr, flush=True)
    os.execve(str(python), [str(python), str(Path(__file__).resolve()), *argv], env)


def normalize_bus_id(bus_id):
    """CUDA uses up to eight domain digits; Linux sysfs uses four or more."""
    domain, bus, slot_function = bus_id.strip().split(":")
    slot, function = slot_function.split(".")
    return f"{int(domain, 16):04x}:{int(bus, 16):02x}:{int(slot, 16):02x}.{int(function, 16):x}"


def current_pci_bus_id():
    """Query the initialized CUDA context so device masking/reordering is honored."""
    try:
        driver = ctypes.CDLL("libcuda.so.1")
        device = ctypes.c_int()
        if driver.cuCtxGetDevice(ctypes.byref(device)) != 0:
            return None
        bus_id = ctypes.create_string_buffer(32)
        if driver.cuDeviceGetPCIBusId(bus_id, len(bus_id), device) != 0:
            return None
        return normalize_bus_id(bus_id.value.decode("ascii"))
    except (OSError, AttributeError, ValueError, UnicodeError):
        return None


def read_attribute(directory, name):
    if directory is None:
        return None
    try:
        return (directory / name).read_text().strip() or None
    except OSError:
        return None


def measure_transfer(transfer, buffer_bytes, seconds, link_path):
    """Time completed transfers, including Python and link-sampling overhead."""
    samples = Counter()
    count = 0
    start = time.perf_counter()
    while count == 0 or time.perf_counter() - start < seconds:
        transfer()
        count += 1
        speed = read_attribute(link_path, "current_link_speed")
        width = read_attribute(link_path, "current_link_width")
        samples[f"{speed} x{width}" if speed and width else "unavailable"] += 1
    elapsed = time.perf_counter() - start
    return {
        "copies": count,
        "seconds": round(elapsed, 6),
        "GB_per_second": round(count * buffer_bytes / elapsed / 1e9, 3),
        "link_samples": dict(samples),
    }


def format_link(speed, width):
    if not speed or not width:
        return "unavailable"
    try:
        generation = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5, 64.0: 6, 128.0: 7}[float(speed.split()[0])]
    except (KeyError, ValueError, IndexError):
        return f"{speed} x{width}"
    return f"Gen {generation} x{width}"


def emit(record, json_output=False):
    if json_output:
        text = json.dumps(record)
    elif record["event"] == "environment":
        link = format_link(record["max_link_speed"], record["max_link_width"])
        text = (
            f"PCIe transfer diagnostic {record['version']}\n"
            f"GPU:          {record['gpu']} (CUDA device {record['device']})\n"
            f"PCI address:  {record['pci_bus_id'] or 'unavailable'}\n"
            f"Maximum link: {link}\n"
            f"Driver:       {record['driver'] or 'unavailable'}\n"
            f"PyTorch:      {record['torch']} | CUDA {record['cuda']}\n"
            f"Test:         {record['buffer_MiB']} MiB buffers, {record['trials']} trials, "
            f"{record['seconds_per_direction']:g} seconds per direction\n\n"
            f"Trial  Direction       GB/s  PCIe link (samples)"
        )
    elif record["event"] == "transfer":
        links = []
        for label, count in record["link_samples"].items():
            speed, separator, width = label.rpartition(" x")
            link = format_link(speed, width) if separator else label
            links.append(f"{link} ({count})")
        direction = {"HtoD": "CPU -> GPU", "DtoH": "GPU -> CPU"}[record["direction"]]
        text = f"{record['trial']:>5}  {direction:<12} {record['GB_per_second']:>6.2f}  {', '.join(links)}"
    else:
        text = "\nData verification: PASSED\nThroughput uses decimal GB/s and includes host/sampling overhead."
    print(text, flush=True)


def run(torch, args):
    torch.set_num_threads(2)
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable; use the pipeline's CUDA-enabled PyTorch environment")
    if args.device >= torch.cuda.device_count():
        raise RuntimeError(f"CUDA device {args.device} is not visible")
    torch.cuda.set_device(args.device)
    size = args.buffer_mib * 1024 * 1024
    source = torch.full((size,), 43, dtype=torch.uint8, pin_memory=True)
    destination = torch.empty_like(source, pin_memory=True)
    gpu = torch.empty((size,), dtype=torch.uint8, device=f"cuda:{args.device}")
    bus_id = current_pci_bus_id()
    link_path = Path("/sys/bus/pci/devices") / bus_id if bus_id else None
    emit({
        "event": "environment",
        "version": __version__,
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "driver": read_attribute(Path("/sys/module/nvidia"), "version"),
        "device": args.device,
        "gpu": torch.cuda.get_device_name(args.device),
        "pci_bus_id": bus_id,
        "max_link_speed": read_attribute(link_path, "max_link_speed"),
        "max_link_width": read_attribute(link_path, "max_link_width"),
        "buffer_MiB": args.buffer_mib,
        "seconds_per_direction": args.seconds,
        "trials": args.trials,
    }, args.json)
    if read_attribute(link_path, "current_link_speed") is None:
        print("[WARNING] PCIe link information unavailable; throughput will still be measured.", file=sys.stderr)

    for trial in range(1, args.trials + 1):
        for direction in ("HtoD", "DtoH"):

            def transfer():
                if direction == "HtoD":
                    gpu.copy_(source, non_blocking=True)
                else:
                    destination.copy_(gpu, non_blocking=True)
                torch.cuda.synchronize(args.device)

            for _ in range(3):
                transfer()
            result = measure_transfer(transfer, size, args.seconds, link_path)
            if direction == "DtoH":
                # Verify the entire returned buffer, outside the timed interval.
                if not torch.equal(destination, source):
                    raise RuntimeError(f"transfer data verification failed in trial {trial}")
                result["verification"] = "passed"
            emit({"event": "transfer", "trial": trial, "direction": direction, **result}, args.json)
    emit({"event": "complete", "verification": "passed"}, args.json)


def main(argv=None):
    args = parse_args(argv)
    try:
        ensure_virtualenv(sys.argv[1:] if argv is None else argv)
        import torch
        run(torch, args)
    except ImportError:
        print("[ERROR] CUDA-enabled PyTorch is required; set up the pipeline's venv (see INSTALL.md).", file=sys.stderr)
        return 1
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
