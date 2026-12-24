# Installation

The supported pipeline environment is Linux with GNU command-line tools, Bash,
Python **3.10 or 3.11** (Ubuntu 22.04) or **3.14** (Ubuntu 26.04), and an NVIDIA
GPU with a working CUDA driver. Each of these Pythons has its own pinned NumPy
and OpenCV; see [Python package sets](#python-package-sets). Python 3.12 and 3.13
have none, and setup refuses them. Commands below run from the repository root.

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

The system `python3` of Ubuntu 22.04 (3.10) and of Ubuntu 26.04 (3.14) is
supported. Elsewhere, select a supported interpreter with `--python`, for example
`--python python3.11`. An
existing environment uses its own interpreter; `--force` recreates it with the
selected interpreter after checking that it is safe to remove. Unsupported
interpreters are rejected before the environment is created or removed.

```bash
dev_tools/setup_env.sh --python python3.11 --dry-run
```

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

These configurations have been exercised by the project:

| GPU | Driver | Python stack |
|---|---|---|
| RTX 4060 Ti 8 GB | 595.99.02 | torch 2.11.0 + CUDA 12.8, torchvision 0.26.0, torchaudio 2.11.0 |
| GTX 1060 6 GB | Not recorded | torch 2.0.1 + CUDA 11.7, torchvision 0.15.2, torchaudio 2.0.2 |

`requirements.txt` installs the RTX configuration. `verify_env.py` recognizes
both, but setup does not install the GTX configuration. CUDA 12.8 is the
validated stack here, not an intrinsic requirement of the RTX 4060 Ti.
[NVIDIA's Ada compatibility guide](https://docs.nvidia.com/cuda/ada-compatibility-guide/)
describes compatibility with earlier CUDA builds.

Standard-definition 2× processing has been exercised without tiling (splitting
a picture into smaller areas to fit GPU memory) on these cards. GPU memory is
called VRAM and is separate from the computer's main RAM. Memory needs depend
on the model, dimensions, scale and other GPU users.
Test a representative clip before committing to a long capture.

## Python package sets

`requirements.txt` pins NumPy and OpenCV for each supported Python, and
`verify_env.py` checks the same versions. Both sets use the same torch, BasicSR
and model weights.

| Python | NumPy | OpenCV (`opencv-python`) | System `python3` of |
|---|---|---|---|
| 3.10 or 3.11 | 1.25.0 | 4.9.0.80 | Ubuntu 22.04 (3.10) |
| 3.14 | 2.5.5 | 5.1.0.95 | Ubuntu 26.04 |

NumPy 1.25 has no Python 3.14 build, so Python 3.14 uses NumPy 2. Python 3.12
and 3.13 have no validated set; setup and `setup.py` refuse them.

Python 3.10 must be release 3.10.12 or later, and 3.11 must be 3.11.4 or later.
BasicSR's source is unpacked with tarfile's extraction filters, which those
releases added. An updated Ubuntu 22.04 has 3.10.12. Setup refuses earlier
releases before it creates or removes the environment.

The 3.14 set has been exercised on Ubuntu 22.04, with a standalone Python 3.14.3
build and the RTX 4060 Ti configuration above. That covered verification, the
GPU smoke test, the Python and shell test suites, and a 30-second Hi8 capture
prepared and then upscaled with the `hi8dv` profile in three chunks. The master
and the upscale matched those made with Python 3.10, frame for frame and packet
for packet. Ubuntu 26.04 itself, with its FFmpeg 8 and a source-built MP4Box,
has not been exercised.

## Manual installation

### 1. System tools

The package names below are for Debian/Ubuntu systems; availability varies by
release. Ubuntu 22.04 is the CI platform.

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
where the release has none. The pipeline has been exercised only with Ubuntu
22.04's GPAC 2.0, so run the test suites after installing another build.

Required commands are `ffmpeg`, `ffprobe`, `python3`, `curl`, `jq`, `mkvmerge`
and `MP4Box`. `mediainfo` is optional because CRF checks have a byte-scan
fallback. Model-comparison grids also need FFmpeg's `drawtext` filter.

### 2. Python packages

Choose a supported interpreter: Python 3.10, 3.11 or 3.14, at the releases
[Python package sets](#python-package-sets) gives. The system `python3` of an
updated Ubuntu 22.04 or of 26.04 is one. For example:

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
function, and installs the result with pip. It does the same on every
supported Python, and leaves an installed BasicSR 1.4.2 alone.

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
| Unsupported Python | Select Python 3.10, 3.11 or 3.14 with setup's `--python` option. |
| Interpreter lacks tarfile extraction filters | Update to Python 3.10.12, 3.11.4 or later (on Ubuntu 22.04, `sudo apt upgrade`), or select another with `--python`. |
| BasicSR build stops with `KeyError: '__version__'` | Build it with `python dev_tools/install_basicsr.py`, not with pip directly. |
| `MP4Box` missing on Ubuntu 26.04 | Build it from GPAC source; see [System tools](#1-system-tools). |
| Missing `torchvision.transforms.functional_tensor` | Run `python dev_tools/patch_basicsr.py` inside the environment. |
| SciPy deprecated-import warning from BasicSR | Rerun the same patch script for its SciPy import repair. |
| Cannot import `realesrgan` | Run the editable install from the repository root. |
| CUDA unavailable | Check `nvidia-smi`, driver/runtime compatibility, GPU access, and that a CUDA wheel was installed. |
| Missing weights | Run `dev_tools/fetch_models.sh`. |
| Torchvision `pretrained=` warning in model tests | BasicSR's training tests use the deprecated VGG argument; the test configuration filters those specific warnings. |
| Missing system command | Install its named package or use `--system-deps`. |
