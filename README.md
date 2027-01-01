# Real-ESRGAN for Digital8, Hi8 and VHS

A [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) fork for restoring
camcorder and analog-tape captures. It prepares video for AI processing,
applies cleanup settings for the recording type, and enlarges the picture
using trained AI models. Long videos are processed in smaller sections
(chunks), with saved progress so interrupted work can resume.

The primary use case is NTSC Hi8 played through a Digital8 camcorder and
captured as DV over FireWire. Native Digital8/MiniDV, VHS transferred through a
DV converter, and DVD-derived MPEG-2 are also supported, with less field testing.

Sources must be NTSC standard definition: normally 720×480 video at about
29.97 interlaced frames per second. PAL sources, which use different timing
and colour, and high-definition (HD) sources are not supported.

Masters and outputs carry colour labels (SMPTE 170M) telling a player to
interpret the picture as NTSC colour. The colours are not converted, so
preparation refuses a source labelled with another standard, such as BT.709
(HD and many H.264 recordings) or BT.470BG (PAL). Changing a label is not a
colour conversion. The [video and AI terms](pipeline_docs/video-terms.md)
page explains formats, interlacing, compression settings and AI terms used
in these guides.

## Requirements and installation

This version is for Ubuntu 26.04, with FFmpeg 8. For Ubuntu 22.04, with FFmpeg
4.4 and Python 3.10 or 3.11, or for an older graphics card such as a GTX 1060,
use the
[ubuntu-22.04 branch](https://github.com/rrusk/Real-ESRGAN-Digital8-Hi8-VHS/tree/ubuntu-22.04).

Use Linux with GNU command-line tools, Bash, an NVIDIA graphics processor
(GPU) supporting CUDA, NVIDIA's platform for running calculations on that
processor, and **Python 3.14**, which Ubuntu 26.04 provides. The pinned
dependencies (fixed package versions) are tested only with that Python.
Ubuntu 26.04 has no package for GPAC's `MP4Box`, which the pipeline needs;
build it first as [INSTALL.md](INSTALL.md#1-system-tools) describes.
Run commands from the repository root.

```bash
git clone https://github.com/rrusk/Real-ESRGAN-Digital8-Hi8-VHS.git
cd Real-ESRGAN-Digital8-Hi8-VHS
dev_tools/setup_env.sh --system-deps
source venv/bin/activate
```

Setup installs required packages, repairs compatibility with the BasicSR
restoration library, downloads model weights (files holding the AI's learned
settings), and runs an isolated GPU smoke test (a small end-to-end processing
check). System package installation uses `sudo`;
omit `--system-deps` if the packages are already installed. Use `--python` to
select a Python 3.14 that is not the system `python3`. See [INSTALL.md](INSTALL.md) for manual
installation, supported configurations, and troubleshooting.

## Prepare and upscale one capture

### Choose by the original recording

DV is the digital video format used by MiniDV and Digital8. A `.dv` file can
also hold an analog Hi8 or VHS transfer. Choose by what was originally
recorded on the tape and how it was captured, not just the file extension.
A Hi8 tape played through a Digital8 camcorder is still the Hi8 row below.

A **profile** is a named set of cleanup filters applied before AI upscaling;
it is separate from the AI model. A **bottom mask** covers rows with black to
hide the disturbed band called head-switching noise on analog tape captures.

| Source | AI-stage profile | Typical preparation mask (pixels) |
|---|---|---|
| Hi8 via Digital8/FireWire DV capture | `hi8dv` | 8 |
| Native Digital8 or MiniDV | `dv` | 0 |
| VHS via S-Video to DV converter | `vhsdv` | 8 |
| VHS via composite to DV converter | `vhsdv_composite` | 8 |
| DVD-derived MPEG-2 | `balanced` (`aggressive` below 3 Mbps) | Inspect source |
| Any other capture path | `balanced` | 8 for analog tape, 0 for a digital recording |

FireWire is the computer connection, also called i.LINK or IEEE 1394.
S-Video carries brightness and colour separately; composite combines them.
The VHS profile depends on the connection **into the DV converter**.

### Preview and check preparation

Start with `--test`: it prepares only the first 30 seconds for inspection.
To preview AI processing too, pass that test master's reported path to the
pipeline. Check the mask and motion before processing the full tape. For the
full tape, repeat preparation without `--test` and use the new master's path
for upscaling.

Preparation detects whether the capture is interlaced and which field comes
first, and its pre-flight summary states the result. It stops and asks for the
order when a capture is interlaced but shows neither. If a `--test` master
shows jerky motion or comb-like edges, set the order with `--field-order tff`
(top field first), `--field-order bff` (bottom field first), or
`--field-order progressive` (already complete pictures); see
[when the detected field order is wrong](pipeline_docs/prepare-video.md#when-the-detected-field-order-is-wrong).

**Masking is explicit.** `prepare_video.sh` defaults to `--mask 0`, regardless
of filename or profile. Use a suitable even value for analog head-switching
noise; native digital recordings normally need no mask. Profile suggestions
use codec and bitrate, which cannot establish whether a DV file contains an
analog transfer.

### Run preparation, then upscaling

The commands below use the Hi8 row. Replace `capture.dv` with your capture's
path. For another source, substitute its mask number in the first command
and its profile in the second. Run both from the repository root.

```bash
./prepare_video.sh --mask 8 --test capture.dv
```

Preparation makes a **master**, an intermediate file ready for AI processing,
and prints its exact path. Replace `/path/to/prepared_master.mp4` below with
that reported path; do not give the second command the raw capture:

```bash
python video_upscale_pipeline.py --profile hi8dv /path/to/prepared_master.mp4
```

When the preview looks right, run the preparation command again without
`--test`, then upscale the new master using its reported path.

An interlaced frame contains two fields, alternating rows normally recorded
at different moments. Preparation's `bwdif` deinterlacing filter turns each
field into a complete picture: progressive video at 59.94 frames per second
(fps), also called field-rate output. The master uses H.264 compression at
CRF 12 and `yuv444p`, which keeps a colour sample for every pixel.

H.264 is the method used to compress the pictures; MP4 is the file container
holding those pictures and the audio tracks. The final viewing copy defaults
to 2× the stored width and height, in an MP4 with H.264 video at CRF 23 and
`yuv420p`. This pixel format stores colour at lower resolution than brightness
for smaller, widely playable files. Source audio
and pixel shape (sample aspect ratio) are preserved, so the displayed picture
keeps its proportions. Retain the original capture for preservation.

### Choose final quality and size

CRF (Constant Rate Factor) controls compression quality: lower numbers generally
retain more detail and make larger files; higher numbers save space with more
loss. It is not a percentage or an upscale factor.

The two stages have separate settings:

| Command | Default CRF | What its `--crf` changes |
|---|---|---|
| `prepare_video.sh` | 12 | The intermediate master fed to the AI; normally keep this default. |
| `video_upscale_pipeline.py` | 23 | The final viewing copy; it does not change the prepared master or the internal CRF-12 pre-filter file. |

Use `--crf N` on the **pipeline command** to choose a final quality from 10 to
30, replacing `N` with your chosen whole number. For example, this Hi8 command
selects CRF 18 instead of the default 23:

```bash
python video_upscale_pipeline.py --profile hi8dv --crf 18 /path/to/prepared_master.mp4
```

`--scale 2` doubles width and height; `--scale 4` quadruples them. These are
the supported final scales, with 2 as the default. Scale controls dimensions;
CRF controls compression quality. The original capture remains unchanged.

**Not a DV file or a DVD? Use `balanced`.** The `dv`, `hi8dv` and `vhsdv`
profiles are tuned for captures that passed through a DV codec. A capture made
any other way does not have DV's compression artefacts: for example, a USB or
PCIe capture device, a lossless AVI (HuffYUV, FFV1, UtVideo, Lagarith), or an
H.264 file from a capture box or transfer service.

Such a file must still be NTSC standard definition; H.264 recordings are often
tagged BT.709 and are then refused (see the colour note at the top).

`balanced` is the pipeline's default, and preparation suggests it for every
codec except DV and low-bitrate MPEG-2, so `--profile` can be left out:

```bash
./prepare_video.sh --mask 8 capture.avi
python video_upscale_pipeline.py /path/to/prepared_master.mp4
```

The mask follows the tape, not the capture device. Analog tape carries
head-switching noise however it was digitised, so start at 8 and check it with
`--test`. Footage a camera recorded digitally needs no mask.

If `balanced` leaves heavy noise, compare `aggressive`. If it shows white ghost
lines or ringing around dark edges, compare `halo`. To compare, cut a short
clip with [`extract_test_clip.py`](ai_model_tests/README.md) and run the
pipeline on it once per profile.

Pass `--profile` explicitly for DV captures. `--help` lists all profiles and
model options. Adapt the
[example wrappers](examples/README.md) if you want filenames to select a mask
and profile for your own collection.

## Interrupt and resume

Resume the current standalone pipeline run with its saved input and settings:

```bash
python video_upscale_pipeline.py --resume
```

Select a particular unfinished run when another run has become current:

```bash
python video_upscale_pipeline.py --resume --run-dir /path/to/run
```

Use these resume commands even if the prepared master is gone. A standalone
run can delete a verified disposable master once its audio, measurements, and
video checkpoint are durable. `--keep-input` retains it. Starting again with
only the original input command creates a new standalone run.

Ctrl+C stops processing and preserves resumable work. Touch
`<run-dir>/work/processing_chunks/STOP` to stop between chunks, or use
`--max-runtime HOURS`. For a run started by `examples/enhance_tape.sh`, resume
with that wrapper's `--resume` instead.

## Batch native DV captures by recording day

The batch driver searches recursively for `dv.*.avi`, resolves recording times,
upscales each capture with profile `dv` and mask 0, and assembles a chaptered MP4
for each day. Use it for native digital recordings: an analog transfer's DV
subcode dates the transfer rather than the original footage.

```bash
./upscale_dv_batch.sh --input-root /path/to/dv --dry-run
./upscale_dv_batch.sh --input-root /path/to/dv
```

The default `--group-by recording-time` uses resolved recording timestamps.
`--group-by directory` uses enclosing `YYYYMMDD[_Description]` directories.
`--time-source auto` prefers a usable filename timestamp and checks DV subcode.
To plan from subcode and exclude unusable subcode timestamps:

```bash
./upscale_dv_batch.sh --input-root /path/to/dv --dry-run \
  --time-source subcode --on-anomaly prefer-subcode
```

Plans contain `day-tree.txt`, `day-plan.tsv`, and `run.json` under
`${TMPDIR:-/tmp}/upscale-dv-plan-<group-by>-<time-source>`. Each invocation
replaces the plan for that combination. Dry runs do not process media and
cannot take `--run-dir` or `--run-id`. See `--help` for anomaly policies and
`pipeline_tools/check_dv_date.py --help` for an all-frame subcode audit.

Rerun the same batch command to adopt matching unfinished work. After correcting
a recorded failure, add `--retry-failed`. A batch also accepts top-level `STOP`
and `STOP_DAY` files to stop after the current capture or day.

## Output and verification

Runs live under `~/VideoPreservation/ai/<source>_<YYYYMMDD-HHMMSS>/`, with
`videos/`, `logs/`, resume `state/`, and temporary `work/`. Manifests `run.json`
and `run.md` record settings and sources. Set `VIDEO_PRESERVATION_ROOT` to
relocate the root, or `--run-dir` to select a run directory. Single-source output
names include processing settings; assembled day videos use their day name.

Your input files can remain wherever you keep them. A separate capture tree,
DVD transfer, companion checkout or second archive drive is not required for
the single-capture workflow.

Delivery checks cover picture counts, timing, audio priming and A/V alignment,
color tags, CRF, pixel format, and display geometry. The [audio and picture
timing guide](pipeline_docs/av-timing.md) explains why these checks are
separate, how chunking preserves sync, and when repairs apply.

Add `--verify-full-decode` to decode every final video frame as well. Copying,
checksum comparison, master cleanup, and run ownership are documented in the
[storage guide](pipeline_docs/storage-layout.md).

RIFE interpolation is optional. It synthesizes intermediate pictures and can
introduce motion or overlay artifacts. Use `--rife` only with a frame-rate
master made with `prepare_video.sh --mode0`; the pipeline rejects it on inputs
above 45 fps. The normal workflow preserves field-rate motion without RIFE.
See [installation](INSTALL.md#optional-rife-interpolation) for the binary.

## Further documentation

| Guide | Contents |
|---|---|
| [Video and AI terms](pipeline_docs/video-terms.md) | Plain-language definitions of CRF, colour formats, fields, models, GPU terms and saved-run records |
| [Enhancement process](Enhancement_Process.md) | Processing stages, quality, models and validation |
| [Preparation](pipeline_docs/prepare-video.md) | Deinterlacing, masking, audio alignment and masters |
| [Audio and picture timing](pipeline_docs/av-timing.md) | Source offsets, AAC delay, chunking, MP4 edit windows and validation limits |
| [Outputs and resume](pipeline_docs/storage-layout.md) | Find results, resume work, copy and verify a finished run |
| [DV filtering](pipeline_docs/dv_profile.md) | Profile parameters and tradeoffs |
| [Pipeline tools](pipeline_tools/README.md) | Probing, audits, GPU transfer diagnostics and repair utilities |
| [Model comparisons](ai_model_tests/README.md) | Controlled clips and comparison grids |
| [Contributing](docs/CONTRIBUTING.md) | Development checks and pull requests |

The optional companion project `video-preservation-tools` provides capture
guides, a CPU Lanczos alternative, chapters and comparison playback. These tools
are maintained separately and are not bundled here. This pipeline has no runtime
dependency on that checkout. See [external references](EXTERNAL_REFERENCES.md).

## License and upstream project

Distributed under the [BSD 3-Clause license](LICENSE). The Real-ESRGAN code and
research are by Xintao Wang and the upstream contributors. Retained upstream
research and training documentation starts at [README_Original.md](README_Original.md);
it describes upstream interfaces, not this fork's installation procedure.
