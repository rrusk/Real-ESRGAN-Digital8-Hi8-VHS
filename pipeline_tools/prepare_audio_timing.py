#!/usr/bin/env python3
"""Plan and verify sample-based audio alignment to the first decoded picture.

Input audio must already be continuous. Timing correction here is limited to
trimming leading samples, adding leading silence, and making the audio span
exactly the pictures: an overrun is clipped and a source whose audio ends
before its last picture is padded with trailing silence.

Raw DV stores each picture's sound with that picture, in a number of samples that
need not average the nominal rate. Those samples are kept as they are, and
their timestamps are spread evenly over the pictures, so the sound stays with
its pictures instead of running ahead of them. A DV picture without its sound
is refused.

No resampling or interior gap repair is used.
"""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys


def probe(path, *args):
    return json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', *args, '-of', 'json', str(path)], text=True))


def metadata(path):
    return probe(path, '-show_streams', '-show_format')


def picture_bounds(path, meta):
    video = next(s for s in meta['streams'] if s['codec_type'] == 'video')
    # FFmpeg 4.4 names a frame's duration pkt_duration_time, FFmpeg 8 duration_time.
    entries = 'frame=best_effort_timestamp_time,duration_time,pkt_duration_time'
    first_frames = probe(path, '-select_streams', 'v:0', '-read_intervals', '%+#128',
                         '-show_frames', '-show_entries', entries)['frames']
    if not first_frames or 'best_effort_timestamp_time' not in first_frames[0]:
        raise ValueError('first decoded picture has no usable timestamp')
    first = Fraction(first_frames[0]['best_effort_timestamp_time'])
    duration = video.get('duration', meta.get('format', {}).get('duration'))
    if duration in (None, 'N/A'):
        raise ValueError('cannot locate the final picture without a usable video/container duration')
    seek = max(first, first + Fraction(duration) - 10)
    # Seeking even to the first picture can land on a later MPEG-2 GOP and
    # reconstruct a different timeline when PES timestamps are sparse. If the
    # tail window starts at the beginning, decode from there without seeking.
    # The interval ends an hour past its start, so it always reaches the end of
    # the file: FFmpeg 8 reads nothing for an interval without an end.
    tail_options = ('-read_intervals', f'{float(seek):.6f}%+3600') if seek > first else ()
    tail = probe(path, '-select_streams', 'v:0', *tail_options,
                 '-show_frames', '-show_entries', entries)['frames']
    rate = Fraction(video['r_frame_rate'])
    # A picture decoded without any timestamp still occupies the timeline:
    # the encode shows it one picture after the one before it. MPEG-2 in a
    # program stream can end on such a picture, because a missing timestamp
    # is reconstructed only when a later anchor picture arrives, and none
    # follows the last.
    ends = []
    for f in tail:
        length = Fraction(f.get('duration_time') or f.get('pkt_duration_time') or str(1 / rate))
        if 'best_effort_timestamp_time' in f:
            ends.append(Fraction(f['best_effort_timestamp_time']) + length)
        elif ends:
            ends.append(ends[-1] + length)
    if not ends or max(ends) <= first:
        raise ValueError('could not determine the last decoded picture boundary')
    return first, max(ends), rate


def decoded_audio(path):
    return probe(path, '-select_streams', 'a:0', '-show_frames', '-show_entries',
                 'frame=best_effort_timestamp,nb_samples,pkt_pos')['frames']


def dv_sound_by_picture(meta, stream, frames, video_rate):
    """Samples stored with each picture of raw DV, or None for any other source.

    Only raw DV is certain to hold each picture's sound inside that picture. In
    a container the sound is a stream of its own, whose timestamps may place it
    late or leave a gap, so it is checked like any other audio.
    """
    if meta['format']['format_name'] != 'dv':
        return None
    counts = [int(f.get('nb_samples', 0)) for f in frames]
    nominal = int(stream['sample_rate']) / video_rate
    # The DV formats allow a picture about 1.3% either side of the nominal count.
    usual = [abs(n - nominal) <= nominal * Fraction(3, 200) for n in counts]
    size = {Fraction(30000, 1001): 120000, Fraction(25): 144000}.get(video_rate)
    if size is None:
        raise ValueError(f'unsupported raw DV picture rate {video_rate}')
    pictures = int(meta['format']['size']) // size
    held = [int(f['pkt_pos']) // size for f in frames]
    missing = sorted(set(range(pictures)) - set(held))
    if missing:
        raise ValueError(f'{len(missing)} DV pictures have no sound, the first at '
                         f'{float(missing[0] / video_rate):.3f}s (picture {missing[0]}); repair the input first')
    if len(held) != pictures:
        raise ValueError(f'{len(held)} blocks of DV sound for {pictures} pictures')
    if not all(usual):
        odd = usual.index(False)
        raise ValueError(f'DV picture {odd} at {float(odd / video_rate):.3f}s holds {counts[odd]} samples, '
                         f'not about {float(nominal):.0f}; its audio format differs from the start of the tape')
    return counts


def dv_spread_error(counts, video_rate):
    """Greatest distance between a picture and its sound once spread evenly."""
    per_sample = Fraction(len(counts), sum(counts)) / video_rate
    held = 0
    worst = Fraction(0)
    for picture, count in enumerate(counts):
        worst = max(worst, abs(held * per_sample - picture / video_rate))
        held += count
    return worst


def audio_frames(frames, stream, stretch=Fraction(1)):
    """Check the decoded audio against its sample clock and return its extent.

    stretch is the time each sample takes, relative to the nominal rate.
    """
    rate = int(stream['sample_rate'])
    tb = Fraction(stream['time_base'])
    # MKV labels audio in milliseconds. Sample counts provide the finer clock,
    # but comparison must respect the precision actually available in the
    # container's timestamps.
    tolerance = max(tb, Fraction(1, rate)) + Fraction(1, 1000000)
    if stretch != 1:
        # FFmpeg stretches the timestamp of each DV picture's block of samples,
        # rounded to a sample. Within a block, samples run at the nominal rate.
        # A block is never longer than one picture at 25 a second.
        tolerance += Fraction(1, rate) + abs(stretch - 1) / 25
    count = 0
    first = None
    previous = None
    for frame in frames:
        if 'best_effort_timestamp' not in frame or int(frame.get('nb_samples', 0)) <= 0:
            raise ValueError('audio frame has missing timestamp or sample count')
        pts = int(frame['best_effort_timestamp']) * tb
        if first is None:
            first = pts
        if previous is not None and pts <= previous:
            raise ValueError(f'non-increasing audio timestamps at {float(pts):.6f}s')
        deviation = pts - first - count * stretch / rate
        if abs(deviation) > tolerance:
            raise ValueError(f'discontinuous audio at {float(pts):.6f}s: '
                             f'{float(deviation):+.6f}s from the sample clock; repair the input first')
        count += int(frame['nb_samples'])
        previous = pts
    if first is None:
        raise ValueError('audio stream contains no decoded samples')
    return first, count, rate, tolerance


def rounded(value):
    # Symmetric nearest-sample rounding, avoiding binary floating-point ties.
    if value < 0:
        return -rounded(-value)
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def plan(args):
    meta = metadata(args.input)
    start, end, video_rate = picture_bounds(args.input, meta)
    span = end - start
    if args.test:
        span = min(span, Fraction(30))
    result = dict(input=str(Path(args.input).resolve()), picture_start_seconds=str(start),
                  picture_end_seconds=str(end), picture_span_seconds=str(span),
                  video_frame_seconds=str(1 / video_rate), test=args.test)
    audio = next((s for s in meta['streams'] if s['codec_type'] == 'audio'), None)
    if audio is None:
        result.update(audio_present=False, ffmpeg_audio_args=['-an'])
        return result
    frames = decoded_audio(args.input)
    full_span = end - start
    by_picture = dv_sound_by_picture(meta, audio, frames, video_rate)
    if by_picture:
        return plan_dv_sound(args, result, audio, by_picture, full_span, video_rate)
    first, count, rate, _ = audio_frames(frames, audio)
    shift = rounded((first - start) * rate)
    trim, pad = max(0, -shift), max(0, shift)
    picture_samples = rounded(span * rate)
    available = max(0, count - trim) + pad
    if available <= 0:
        raise ValueError('source audio has no samples overlapping the selected pictures')
    # The master's audio spans exactly the pictures. Audio running past the
    # last picture is clipped; audio ending before it (a DVD recorder stops
    # the audio track a few hundred milliseconds before the picture) is padded
    # with silence, so every later length check compares two streams of one
    # extent instead of failing on a source-shaped shortfall.
    expected = picture_samples
    tail_pad = max(0, picture_samples - available)
    codec = audio['codec_name']
    preserve_pcm = args.pcm and codec.startswith('pcm_')
    copy = (not args.test and shift == 0 and
            ((codec == 'aac' and picture_samples <= count <= picture_samples + 1023) or
             (preserve_pcm and count == picture_samples)))
    if copy:
        audio_args = ['-c:a', 'copy']
    else:
        filters = ['asetpts=N/SR/TB']
        if trim:
            filters.append(f'atrim=start_sample={trim}')
        if pad:
            filters.append(f'adelay={pad}S:all=1')
        if tail_pad:
            filters.append(f'apad=whole_len={picture_samples}')
        filters += [f'atrim=end_sample={picture_samples}', 'asetpts=N/SR/TB']
        audio_args = ['-af', ','.join(filters), '-c:a', codec if preserve_pcm else 'aac']
        if not preserve_pcm:
            audio_args += ['-b:a', '192k']
    result.update(audio_present=True, source_audio_start_seconds=str(first),
                  source_offset_seconds=str(first - start), source_samples=count,
                  sample_rate=rate, trim_samples=trim, pad_samples=pad,
                  tail_pad_samples=tail_pad, expected_samples=expected,
                  picture_samples=picture_samples,
                  output_codec=codec if preserve_pcm else 'aac', copy=copy,
                  ffmpeg_audio_args=audio_args)
    return result


def plan_dv_sound(args, result, audio, by_picture, full_span, video_rate):
    """Keep every DV sample and spread the timestamps over the pictures."""
    rate = int(audio['sample_rate'])
    count = sum(by_picture)
    worst = dv_spread_error(by_picture, video_rate)
    if worst > 1 / video_rate:
        raise ValueError(f'DV sound cannot be spread evenly: it would be {float(worst) * 1000:.1f} ms '
                         'from its picture, more than one picture')
    span = Fraction(result['picture_span_seconds'])
    stretch = full_span * rate / count
    kept = rounded(count * span / full_span)
    codec = audio['codec_name']
    preserve_pcm = args.pcm and codec.startswith('pcm_')
    # asetpts evaluates in double precision, whose rounding here is a tiny
    # fraction of one sample.
    audio_args = ['-af', f'asetpts=N/SR/TB,atrim=end_sample={kept},'
                  f'asetpts=N*{stretch.numerator}/{stretch.denominator}/SR/TB',
                  '-c:a', codec if preserve_pcm else 'aac']
    if not preserve_pcm:
        audio_args += ['-b:a', '192k']
    result.update(audio_present=True, source_audio_start_seconds='0', source_offset_seconds='0',
                  source_samples=count, sample_rate=rate, trim_samples=0, pad_samples=0,
                  tail_pad_samples=0, expected_samples=kept, picture_samples=rounded(span * rate),
                  timestamp_stretch=str(stretch), dv_pictures=len(by_picture),
                  dv_sound_to_picture_max_seconds=str(worst),
                  output_codec=codec if preserve_pcm else 'aac', copy=False,
                  ffmpeg_audio_args=audio_args)
    return result


def verify(args):
    planned = json.loads(Path(args.plan).read_text())
    meta = metadata(args.output)
    video_start, video_end, _ = picture_bounds(args.output, meta)
    video_tb = Fraction(next(s for s in meta['streams'] if s['codec_type'] == 'video')['time_base'])
    if abs(video_start) > video_tb:
        raise ValueError(f'first master picture is not at zero: {float(video_start):.6f}s')
    if abs(video_end - Fraction(planned['picture_span_seconds'])) > Fraction(planned['video_frame_seconds']) + video_tb:
        raise ValueError('master picture end differs from the selected source span')
    audio = next((s for s in meta['streams'] if s['codec_type'] == 'audio'), None)
    if not planned['audio_present']:
        if audio is not None:
            raise ValueError('master unexpectedly contains audio')
        return dict(verified=True, audio_present=False)
    if audio is None:
        raise ValueError('master lost its audio stream')
    first, count, rate, tolerance = audio_frames(decoded_audio(args.output), audio,
                                                 Fraction(planned.get('timestamp_stretch', 1)))
    if rate != planned['sample_rate']:
        raise ValueError('master audio sample rate differs from the plan')
    if audio['codec_name'] != planned['output_codec']:
        raise ValueError('master audio codec differs from the plan')
    if abs(first) > tolerance:
        raise ValueError(f'first decoded master audio is not at zero: {float(first):.6f}s')
    # AAC decoding can expose the unused samples in the final 1024-sample
    # block. Encoder priming must already be removed by the container/decoder.
    padding = 1023 if audio['codec_name'] == 'aac' else 0
    expected = planned['expected_samples']
    if not expected <= count <= expected + padding:
        raise ValueError(f'master has {count} decoded audio samples; expected {expected}'
                         f' plus at most {padding} final AAC padding samples')
    return dict(verified=True, audio_present=True, decoded_samples=count,
                expected_samples=expected, trailing_padding_samples=count - expected,
                decoded_audio_start_seconds=float(first), picture_end_seconds=float(video_end),
                trim_samples=planned['trim_samples'], pad_samples=planned['pad_samples'],
                tail_pad_samples=planned['tail_pad_samples'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('plan')
    p.add_argument('input')
    p.add_argument('--output', required=True)
    p.add_argument('--pcm', action='store_true')
    p.add_argument('--test', action='store_true')
    v = sub.add_parser('verify')
    v.add_argument('--plan', required=True)
    v.add_argument('--output', required=True)
    v.add_argument('--report', required=True)
    args = parser.parse_args()
    try:
        result = plan(args) if args.command == 'plan' else verify(args)
        target = args.output if args.command == 'plan' else args.report
        Path(target).write_text(json.dumps(result, indent=2) + '\n')
        if result.get('audio_present'):
            print(f"[INFO] Audio timing {args.command}: trim {result['trim_samples']} leading samples; "
                  f"add {result['pad_samples']} leading and {result['tail_pad_samples']} "
                  f"trailing silence samples.")
            if args.command == 'verify':
                print(f"[INFO] Audio verified: {result['decoded_samples']} decoded samples; "
                      f"{result['trailing_padding_samples']} samples of final AAC padding.")
        else:
            print('[INFO] Audio timing: no audio stream.')
        return 0
    except (ValueError, KeyError, StopIteration, OSError, subprocess.CalledProcessError) as exc:
        print(f'[ERROR] Audio timing {args.command} failed: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
