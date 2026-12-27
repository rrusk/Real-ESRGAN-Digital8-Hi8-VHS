# Installation

These instructions are for Ubuntu 26.04, with FFmpeg 8. For Ubuntu 22.04, or an
older graphics card such as a GTX 1060, use the
[ubuntu-22.04 branch](https://github.com/rrusk/Real-ESRGAN-Digital8-Hi8-VHS/tree/ubuntu-22.04)
and its own instructions.

The supported pipeline environment is Linux with GNU command-line tools, Bash,
Python **3.14**, and an NVIDIA GPU with a working CUDA driver. Setup refuses
other Pythons; see [Python packages](#python-package-versions). Commands below
run from the repository root.

GPU means graphics processor; CUDA is NVIDIA's platform for running
calculations on it. Model weights are downloaded files containing the AI's
learned parameters, and inference means using that trained model on a video.
See [video and AI terms](pipeline_docs/video-terms.md) for VRAM, tiling and
other terms in the installation and processing guides.

## Automated setup

```bash
dev_tools/setup_env.sh --system-deps
source venv/bin/activate
```

Setup checks prerequisites, creates or reuses `venv/`, installs dependencies,
builds and patches BasicSR, installs this package, downloads weights, verifies the
environment, and runs an isolated GPU smoke test: a small end-to-end job that
checks basic processing. `venv/` is a virtual environment keeping this
project's Python packages separate; `source venv/bin/activate` selects it for
commands in the current terminal. Setup stops on failure.

The system `python3` of Ubuntu 26.04 is Python 3.14. Elsewhere, select a Python
3.14 with `--python`.

An existing environment uses its own interpreter; `--force` recreates it with
the selected interpreter after checking that it is safe to remove. Unsupported
interpreters are rejected before the environment is created or removed. Add
`--dry-run` to see the steps without running them.

Omit `--system-deps` when system packages are already installed. Missing commands
are reported with their package names. `--skip-models` skips weights and the
smoke test; `--skip-smoke` skips only the GPU test. Both are setup options, not
proof that inference works. See `--help` for all options.

## Hardware and driver

Check the driver before installing:

```bash
nvidia-smi
```

The reported CUDA version is the newest CUDA API supported by the driver,
not the runtime installed in Python. PyTorch wheels include their CUDA runtime;
the driver must support that runtime. The driver gives software access to the
GPU; the runtime supplies libraries used while processing. A wheel is a
packaged Python installation file.

This configuration has been exercised by the project:

| GPU | Driver | Python stack |
|---|---|---|
| RTX 4060 Ti 8 GB | 595.99.02 | torch 2.11.0 + CUDA 12.8, torchvision 0.26.0, torchaudio 2.11.0 |

`requirements.txt` installs it and `verify_env.py` checks for it. CUDA 12.8 is the
validated stack here, not an intrinsic requirement of the RTX 4060 Ti.
[NVIDIA's Ada compatibility guide](https://docs.nvidia.com/cuda/ada-compatibility-guide/)
describes compatibility with earlier CUDA builds.

Standard-definition 2× processing has been exercised without tiling (splitting
a picture into smaller areas to fit GPU memory) on this card. GPU memory is
called VRAM and is separate from the computer's main RAM. Memory needs depend
on the model, dimensions, scale and other GPU users.
Test a representative clip before committing to a long capture.

## Python package versions

`requirements.txt` pins NumPy 2.5.5 and OpenCV (`opencv-python`) 5.1.0.95, and
`verify_env.py` checks the same versions. They have been validated only with
Python 3.14, so setup and `setup.py` refuse other Pythons.

On Ubuntu 26.04, with its own Python 3.14 and FFmpeg 8 and a source-built
MP4Box, the GPU smoke test and the Python, shell and functional test suites
pass. Two 30-second clips, one from a DVD and one from a Hi8 DV capture, were
prepared and upscaled with the `hi8dv` profile and matched earlier upscales of
the same recordings frame for frame in timing, with no significant visible
difference. A two-hour Hi8 DV capture was prepared in full, though not
upscaled; its sound stays within 5 ms of its pictures throughout.

## Manual installation

### 1. System tools

The package names below are for Debian/Ubuntu systems; availability varies by
release. CI runs on Ubuntu 26.04.

```bash
sudo apt install ffmpeg python3-venv python3-pip curl jq mkvtoolnix gpac
sudo apt install mediainfo  # optional: faster CRF inspection
```

Ubuntu 26.04 has no `gpac` package, and GPAC's own APT repository had no 26.04
suite when checked in December 2026. There, leave `gpac` out of the command
above and build `MP4Box` with GPAC's
[minimal static build](https://wiki.gpac.io/Build/build/GPAC-Build-Guide-for-Linux/#mp4box-gpac-only-minimal-static-build),
which needs only build tools and `zlib1g-dev`; its `sudo make install` puts
`MP4Box` on `PATH`. `setup_env.sh --system-deps` leaves `gpac` out by itself
where the release has none. The test suites have been run with GPAC 26.07; run
them after installing another build.

Required commands are `ffmpeg`, `ffprobe`, `python3`, `curl`, `jq`, `mkvmerge`
and `MP4Box`. `mediainfo` is optional because CRF checks have a byte-scan
fallback. Model-comparison grids also need FFmpeg's `drawtext` filter.

### 2. Python packages

Use Python 3.14. On Ubuntu 26.04 that is the system `python3`; elsewhere, name
your Python 3.14 in the first command:

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -c requirements.txt numpy cython torch torchvision torchaudio
python dev_tools/install_basicsr.py
python -m pip install -r requirements.txt
python dev_tools/patch_basicsr.py
python -m pip install -e . --no-deps
```

The CUDA wheel index is in `requirements.txt`; other packages come from PyPI.
`-c requirements.txt` applies its pins and index while installing only the
named packages.

Install BasicSR's build requirements first. `dev_tools/install_basicsr.py` then
builds BasicSR 1.4.2 against that stack without isolation, which avoids a
separate Torch download for its build environment. BasicSR is published only
as source, and from Python 3.13 its `setup.py` stops with
`KeyError: '__version__'`, so pip cannot build it unaided. The tool downloads
the source, checks its SHA-256 against the one PyPI publishes, corrects that
function, and installs the result with pip. It leaves an installed BasicSR 1.4.2 alone.

The final `-r requirements.txt` installs and checks all runtime dependencies,
including BasicSR's dependencies omitted by `--no-deps`.

The model and subprocess paths require running the pipeline from this checkout.

### 3. BasicSR import compatibility

`dev_tools/patch_basicsr.py` repairs two imports in BasicSR 1.4.2:

| File | Installed import | Compatible import |
|---|---|---|
| `data/degradations.py` | `torchvision.transforms.functional_tensor` | `torchvision.transforms.functional` |
| `metrics/niqe.py` | `scipy.ndimage.filters` | `scipy.ndimage` |

Torchvision 0.26 lacks `functional_tensor`, so an unpatched BasicSR cannot load
in the validated environment. BasicSR imports its dataset modules during
startup, including code that reaches this import. The SciPy patch uses the
public namespace and avoids its deprecated alias. `scipy<2` remains a dependency
constraint; the import patch alone does not establish SciPy 2 compatibility.

The patch is idempotent and refuses unfamiliar source. Run it again after
reinstalling BasicSR. `--check` reports status without writing files.

### 4. Weights and verification

```bash
dev_tools/fetch_models.sh
python verify_env.py
dev_tools/smoke_test.sh
```

Weights come from upstream releases and are ignored by Git. Downloads skip
nonempty existing files; use `--force` to replace them. Temporary downloads
are renamed into place only after successful transfer.

Verification checks imports, versions, CUDA and available weights. The smoke
test generates a tiny audio/video clip, runs the pipeline at 2×, and verifies
output dimensions and audio. All smoke-test files and its active-run pointer
use a private temporary root. `--keep` retains that root for diagnosis.

## Optional RIFE interpolation

RIFE needs its own Vulkan binary and a working Vulkan GPU driver. It is not
installed by setup and is not used by default. From the repository root:

```bash
curl -fLO https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-ubuntu.zip
unzip rife-ncnn-vulkan-20221029-ubuntu.zip
ln -s rife-ncnn-vulkan-20221029-ubuntu rife-ncnn-vulkan
chmod u+x rife-ncnn-vulkan/rife-ncnn-vulkan
```

Use a roughly 25/30 fps master prepared with `--mode0`, then add `--rife` to the
pipeline. The binary is a separate project; see its
[upstream repository](https://github.com/nihui/rife-ncnn-vulkan) for platform support.

## Troubleshooting

| Symptom | Action |
|---|---|
| Unsupported Python | Select a Python 3.14 with setup's `--python` option. |
| BasicSR build stops with `KeyError: '__version__'` | Build it with `python dev_tools/install_basicsr.py`, not with pip directly. |
| `MP4Box` missing on Ubuntu 26.04 | Build it from GPAC source; see [System tools](#1-system-tools). |
| Missing `torchvision.transforms.functional_tensor` | Run `python dev_tools/patch_basicsr.py` inside the environment. |
| SciPy deprecated-import warning from BasicSR | Rerun the same patch script for its SciPy import repair. |
| Cannot import `realesrgan` | Run the editable install from the repository root. |
| CUDA unavailable | Check `nvidia-smi`, driver/runtime compatibility, GPU access, and that a CUDA wheel was installed. |
| Missing weights | Run `dev_tools/fetch_models.sh`. |
| Torchvision `pretrained=` warning in model tests | BasicSR's training tests use the deprecated VGG argument; the test configuration filters those specific warnings. |
| Missing system command | Install its named package or use `--system-deps`. |
