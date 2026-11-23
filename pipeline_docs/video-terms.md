# Video and AI terms

These definitions cover the preparation and upscaling guides. For commands
and source-specific settings, start with the
[single-capture workflow](../README.md#prepare-and-upscale-one-capture).

## Files and encoding settings

| Term | Meaning and why it matters |
|---|---|
| Capture / transfer | A digital recording or copy of a tape playback. A native digital recording and an analog tape transferred through a digital converter may use the same file format. Choose settings from the original recording and capture path. |
| DV / raw DV / DV-in-AVI | DV is the digital video format used by MiniDV and Digital8. A raw `.dv` stores its frames directly; DV-in-AVI wraps those frames in an AVI container. Digitizing an analog tape to DV applies DV compression. |
| Codec / container / stream | A codec encodes and decodes picture or sound: H.264, DV and MPEG-2 are video codecs; AAC is an audio codec. MP4, Matroska (MKV) and AVI are containers holding those streams, chapters and metadata. The extension alone does not tell you how the picture was compressed. |
| Encode / transcode / re-encode | Make a new encoded representation of picture or sound. Lossy compression discards some information, so encoding again can lose detail even without changing dimensions. |
| Lossless / lossy | Lossless compression reproduces the data fed into it exactly; lossy compression saves space by discarding some information. Neither restores data lost in the original recording or an earlier encode. FFV1 and HuffYUV are examples of lossless video codecs. |
| Master / intermediate / deliverable | The prepared master is a temporary, high-quality input to the AI stage. An intermediate is any file passed between processing steps. The deliverable is the final viewing copy. “Master” here does not mean a replacement for the untouched capture. |
| CRF | Constant Rate Factor, the H.264 compression-quality setting used here. Lower values generally retain more detail and make larger files; higher values save space with more loss. It is not a bitrate or percentage. Preparation defaults to 12; the final pipeline output defaults to 23 and accepts whole numbers from 10 to 30. See [which stage to change](../README.md#choose-final-quality-and-size). |
| Preset / profile | A preset such as `fast` selects encoding effort. A pipeline profile such as `hi8dv` selects cleanup filters before AI processing. Neither is the AI model or the CRF setting. A codec profile such as H.264 High instead describes encoding features a player must support. |
| Bitrate / Mbps | Data per second. Mbps means megabits per second; storage in MB is megabytes, with eight bits per byte. Higher bitrate alone does not establish better quality. |
| Mux / remux / stream copy / concatenate | Muxing packages picture and sound into a container; remuxing rewrites or changes that container. Stream copy keeps already-encoded data without another encode. Concatenation joins clips in sequence. These operations can change file size, metadata and timing without changing the encoded pictures. |
| Near-transparent | A compressed intermediate intended to look very close to its input. This describes the quality goal, not mathematically lossless storage. |

## Picture, colour and motion

| Term | Meaning and why it matters |
|---|---|
| NTSC / PAL / SD / HD | Television systems and resolution terms. This pipeline supports NTSC standard definition (SD), normally 720×480 at about 29.97 interlaced frames per second. PAL is normally 720×576 at 25 frames per second. High definition (HD) includes 1280×720 and 1920×1080. PAL and HD sources are outside this pipeline's supported scope. |
| SDR / HDR | Standard Dynamic Range / High Dynamic Range: how brightness is represented, not resolution. NTSC tape and DVD video are SDR. HDR10, HLG and Dolby Vision are HDR formats. Upscaling increases dimensions; it does not by itself convert SDR to HDR. |
| Frame / field / interlaced / progressive | A frame is a stored picture. An interlaced frame has two fields of alternating rows, usually recorded at different moments. Progressive video presents complete pictures. |
| Deinterlace / `bwdif` / field rate / fps | Deinterlacing converts fields into complete pictures. `bwdif` is the FFmpeg filter used here. Its default mode 1 outputs one picture per field: about 59.94 frames per second (fps) for NTSC. Mode 0 outputs about 29.97, showing fewer moments of motion. |
| Field order / TFF / BFF | Which field was recorded first: top-field-first or bottom-field-first. A wrong order can make motion jump backward and forward. Preparation assumes bottom-field-first for DV, which NTSC DV always is, and detects the order for other sources; `--field-order` overrides either. |
| Luma / chroma / YUV | Luma (`Y`) represents brightness; chroma (`U` and `V`, often called Cb and Cr) represents colour differences. Colour can be stored at lower resolution than brightness. |
| `yuv444p` / `yuv420p` / 4:1:1 | Colour-sampling formats. 4:4:4 keeps colour samples for every pixel; 4:2:0 halves colour resolution horizontally and vertically; 4:1:1 quarters it horizontally. NTSC DV uses 4:1:1. Preparation uses 4:4:4 to avoid another reduction before AI; the final copy uses 4:2:0 for compatibility and size. Upsampling does not recover colour detail already lost. |
| Colour tags / SMPTE 170M / BT.709 / BT.470BG | Metadata telling players how to interpret colour values. This pipeline labels outputs as NTSC SD colour (SMPTE 170M); it does not convert other colour standards. A source labelled BT.709 or BT.470BG is refused. Changing a label alone does not convert the colours. |
| SAR / DAR / display geometry | Sample Aspect Ratio (SAR) is the displayed shape of one pixel; Display Aspect Ratio (DAR) is the width relative to height of the whole picture. A 720×480 DV frame can display as 4:3 because its pixels are not square. Preserving SAR keeps the picture's shape when it is enlarged. |
| Scale / upscale / downsample | Scale changes dimensions. `--scale 2` doubles width and height; `--scale 4` quadruples both. Downsampling reduces dimensions. Enlarging a picture does not establish that its new details were present in the recording. |
| Head-switching noise / bottom mask | Analog tape playback often shows a disturbed band along the bottom edge. A mask replaces selected rows with black. Inspect the capture: too little mask leaves noise; too much covers real picture. Native digital recordings normally need no mask. |
| Spatial / temporal denoise | Spatial filters compare nearby pixels within a picture; temporal filters compare neighbouring pictures over time. Both reduce noise but can also remove texture or smear motion. |
| Deblock / dering / halo / combing | Deblocking reduces compression-block boundaries; deringing reduces ripples around edges. A halo is a bright or dark outline, often exaggerated by sharpening. Combing is a toothed edge on moving objects caused by showing different fields together. |

## AI and computer hardware

| Term | Meaning and why it matters |
|---|---|
| Model / weights / inference | A model is the trained system that predicts an enlarged picture. Weights are the downloaded files containing its learned parameters. Inference means running that trained model on your footage; it is different from training a new model. |
| Pre-filter / model choice | Pre-filters clean the picture before it reaches the AI. `--profile hi8dv` chooses those filters; `--model` chooses the neural upscaler. Holding the profile fixed helps compare models fairly. |
| RIFE / interpolation | RIFE is an optional tool that synthesizes pictures between existing ones to increase frame rate. It is different from using each field's captured moment of motion. The normal 59.94 fps route does not use RIFE. |
| GPU / CUDA / VRAM | A Graphics Processing Unit performs the AI calculations. CUDA is NVIDIA's GPU-computing platform. VRAM is the graphics card's own memory, separate from the computer's main RAM. More VRAM does not automatically mean faster processing. |
| Tiling | Process a picture in smaller areas to reduce memory requirements. The pipeline does not expose this option; direct `inference_realesrgan_video.py` use does. |
| Checkpoint / chunk | A chunk is one section of the video processed separately. A checkpoint is retained processing progress that can be reused after interruption. Keep the run's state and work files while you still need to resume. |
| Driver / runtime / wheel / virtual environment | The driver gives software access to the GPU. The runtime supplies libraries used while processing. A wheel is a packaged Python installation file. A virtual environment keeps this project's Python packages separate; activate `venv/` before running its commands. |
| Smoke test | A small end-to-end run that checks installation and basic processing. It does not establish the quality of a long tape's output. |

## Audio, timing and saved records

| Term | Meaning and why it matters |
|---|---|
| PCM / AAC / AC-3 / MP2 | PCM (Pulse-Code Modulation) stores uncompressed sound here. AAC (Advanced Audio Coding), AC-3 (Dolby Digital) and MP2 (MPEG Audio Layer II) are compressed audio formats. AAC is the normal final MP4 format; `--pcm` retains PCM in an MKV prepared master. |
| kHz / audio sample | An audio sample is one measurement of the sound waveform. 48 kHz means 48,000 samples per second in each channel, not 48,000 video pictures or bits per second. |
| A/V alignment / offset / drift | A/V means audio/video. Alignment describes how sound and picture line up. An offset is a time difference; drift is a difference that changes during playback. |
| Priming / encoder delay / padding | Audio encoders can add startup samples before the intended soundtrack and padding at its end. Playback metadata must account for them. Copying the sound but losing that metadata can shift it; see [AAC delay](av-timing.md#aac-encoder-delay-is-a-separate-problem). |
| PTS / edit list | A Presentation Timestamp says when a picture or audio packet should play. An MP4 edit list tells a player which interval of a track to present. Correct packet counts alone do not prove the player will show every picture. |
| DV subcode | Metadata inside DV frames that can include camcorder recording dates and times. On an analog-to-DV transfer those dates describe conversion, not the original footage. |
| Run / manifest / provenance | A run groups one job's outputs, settings, logs and restart information. Its manifests (`run.json` and `run.md`) describe what ran. Provenance is the record of where a file came from and what was done to it. |
| JSON / TSV / stem | JSON stores structured text records; TSV stores tables with tabs between columns. A stem is a filename without its final extension, such as `capture` in `capture.dv`. |
| Dry run / preflight | A dry run shows the plan without processing media; it may still write planning reports. Preflight checks and displays inputs and settings before a long job starts. |

For how these steps fit together, see the
[enhancement process](../Enhancement_Process.md). For saved results and restart
instructions, see [outputs and resume](storage-layout.md).
