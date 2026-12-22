# Rent Extended Edition

> **AI disclosure**  
> AI was used to write the code. A human made the editing decisions.

## Overview

This project renders an extended cut of *Rent* (2005) using the theatrical movie and footage from up to five deleted scenes.

- My Cat Fell (optional, included by default)
- Halloween
- Goodbye Love (extended)
- She Still Loves You
- Alternate Ending

My Cat Fell is optional because Mark appears suddenly at the start of the inserted footage, creating a slight continuity issue. To omit the scene from the full movie, set `enabled = false` under `[edits.my_cat_fell]` in `config.toml`.

This script is intended for use with legally obtained copies of the theatrical movie and deleted scenes. The public release contains no source media. Supply both files to render the extended cut.

## Video Showcase

[Watch Deleted Scene Integration on YouTube](https://youtu.be/YfD_UT8iRzs)

## Requirements and source files

- **Python 3.11 or later.** Installing NumPy from `requirements.txt` requires **Python 3.12 or later**.
- **FFmpeg and FFprobe 9.1 or later** on your `PATH`. Use an FFmpeg build with the `libx264` encoder and the `zscale` filter used by the default letterbox settings. Comparison videos also require the `drawtext` filter.
- **NumPy** for optional features. See [Optional NumPy installation](#optional-numpy-installation).

| Default filename | Required contents |
| --- | --- |
| `Rent (2005).mkv` | The full-quality theatrical cut of *Rent* (2005) from the 1080p Blu-ray, with a 5.1 main audio track. The full-movie render requires 8-bit H.264 video in `yuv420p`. |
| `Rent Deleted Scenes.mkv` | The 1080p file containing the deleted scenes from the 20th Anniversary 4K Blu-ray. Preserve the disc's scene order and timing, with a single audio track containing the original stereo mix. |

Both files must contain exactly one playable 1920 × 1080 progressive video stream at `24000/1001` fps (about 23.976 fps). For a full-movie render, both video streams need a continuous frame clock starting at zero. Any specified color metadata must match limited-range BT.709.

## Setup

Open a terminal in the project folder to run the commands below. Some macOS and Linux installations use `python3` in place of `python`.

Copy `config.example.toml` to `config.toml` in the project folder. Open `config.toml` and check the following settings under `[inputs]`.

- `theatrical_movie` points to the theatrical movie file.
- `deleted_scenes` points to the file containing the deleted scenes.
- `theatrical_audio_track` selects the main 5.1 track, counting only audio tracks from 1. Use `python rent_tools.py list-audio-tracks` to look up the track number if needed.

Place both source files in `Input Files/` to use the default paths. Relative input paths resolve from that folder, and absolute paths are supported.

Run `python rent_tools.py validate-inputs` to check that both files can be opened and have the expected video and audio tracks. The full-movie render also checks video timing, color settings, and whether it can safely join the edits.

The default edit points are based on the Blu-ray sources listed above. If the same shots appear at different times in your files, see [Adjust frame offsets and edit points](#adjust-frame-offsets-and-edit-points).

### Optional NumPy installation

NumPy enables optional facial anti-aliasing, a video fix that smooths jagged edges along faces in the deleted footage for Goodbye Love. It also enables `inspect-tones`, which helps identify unwanted high-pitched tones in the audio from the deleted scenes.

To install NumPy, create a virtual environment in the project folder with Python 3.12 or later.

```sh
python -m venv .venv
```

Activate the environment in your shell.

- **Windows PowerShell** `.\.venv\Scripts\Activate.ps1`
- **macOS or Linux (Bash or Zsh)** `source .venv/bin/activate`

Then install NumPy with the command below. Run the project commands from the same environment.

```sh
python -m pip install -r requirements.txt
```

### Optional theatrical clips and audio cache

Run `python rent_tools.py split-clips` to copy the theatrical video into shorter clips in `Theatrical Clips/`. These can speed up scene previews and fade analysis with `inspect-fade`.

Run `python rent_tools.py cache-audio` to save a reusable copy of the selected theatrical audio track in `Audio Cache/`. This can speed up `inspect-audio`.

Allow extra disk space for both commands and plenty of time to prepare the theatrical clips.

The example config lets previews, comparisons, and inspection commands use matching clips or cached audio when available. They read from the theatrical movie if the prepared files are missing, out of date, or disabled with `enabled = false` in `[clips]` or `[audio_cache]`. Full-movie renders use the original theatrical video and audio.

A rerun keeps the theatrical clips if they match the configured movie and keeps the audio cache if it matches both the movie and the selected audio track.

## Render the full movie

```sh
python create_rent_extended.py --movie
```

The script saves `Rent (2005) - Extended Edition.mkv` in the project folder.

The renderer re-encodes the video around each edit and directly copies the rest of the theatrical H.264 video. Allow roughly twice the expected size of the finished MKV on the output drive for the temporary video segments, soundtrack, and assembled movie.

The finished movie contains H.264 video and uses the edited 48 kHz, 24-bit LPCM 5.1 soundtrack as the default audio track. With the example configuration, it also includes a 640 kbps AC-3 5.1 compatibility track with the same mix.

## Preview individual scenes

Use `--preview <scene>` to render one edit with surrounding theatrical footage so you can review the picture and audio transitions.

```sh
python create_rent_extended.py --preview my-cat-fell
```

The available scene names are `my-cat-fell`, `halloween`, `goodbye-love`, `she-still-loves-you`, and `alternate-ending`.

By default, previews are saved in `Previews/` and named after the scene.

## Compare the theatrical and extended editions

- **Deleted Scene Integration** pairs clips from the two editions to show where the deleted scenes fit into the film.
- **Alternate Ending Comparison** shows both endings in full, starting with the theatrical version.

Run this command to save both videos as 1080p MP4 files in `Edition Comparisons/`.

```sh
python create_rent_extended.py --comparison
```

To render just one video, add `showcase` for Deleted Scene Integration or `endings` for the Alternate Ending Comparison.

```sh
python create_rent_extended.py --comparison showcase
python create_rent_extended.py --comparison endings
```

The renderer looks for Arial in your system fonts for titles and labels. If Arial is unavailable, FFmpeg may use a different font.

## Audio from the deleted scenes

Full-movie renders, previews and comparisons automatically filter the original stereo audio from the deleted scenes to reduce high-pitched noise, then upmix it to 5.1 surround sound. The example config sets the cutoff to 15,300 Hz (`cutoff_hz` under `[deleted_audio]`). Set it to `0` to turn off the filter. Use [`inspect-tones`](#inspection-and-analysis-tools) to compare the original and filtered audio.

## Command help and output files

Run `python create_rent_extended.py --help` for movie, preview and comparison options, or `python rent_tools.py --help` for the list of tools. Add `--help` after a tool name for its options.

Use `--output <path>` to choose a filename or location. Relative paths start in the folder shown below. If the filename or path contains spaces, put double quotes around the entire value. Choose a location outside `Input Files/`, which is reserved for source media.

| Output | Folder | Required extension |
| --- | --- | --- |
| Full movie | Project folder | `.mkv` |
| Scene preview | `Previews/` | `.mkv` |
| Comparison | `Edition Comparisons/` | `.mp4` |
| HTML analysis report | `Analysis Reports/` | `.html` |

If the default filename is taken, previews, comparisons and analysis reports add a number, such as `Halloween (2).mkv`. A full-movie render or any command with an explicit filename rejects a destination that already exists.

## Advanced configuration

Make these changes in `config.toml`.

### Adjust frame offsets and edit points

If all edit points in one source are off by the same number of frames, set `theatrical_frames` or `deleted_frames` under `[offsets]`. Find the same shot in your file and subtract its reference frame number from your frame number. For example, if the first frame after “I'll Cover You (Reprise)” is 159612 in your theatrical movie and 159600 in the example config, set `theatrical_frames = 12`. Positive values move the edit points later, and negative values move them earlier. The theatrical offset also moves the theatrical audio cues.

To adjust scenes individually, edit their sections, such as `[edits.halloween]`, using the comments in `config.example.toml` as a guide. Frame numbering starts at `0` in each file, and the ranges for deleted scenes include their first and last frames. Goodbye Love and Alternate Ending also have separate theatrical audio timestamps. The script adds any source-wide offset to the frame numbers you enter.

### Match letterbox bars

The script matches the black bars on the deleted footage to the theatrical movie. Under `[video]`, set `theatrical_letterbox_height` and `deleted_letterbox_height` to the height of **one** bar in each source. The top and bottom bars must be the same height within each file. Use even pixel counts from `0` to `538`, with `0` for a source without bars. The example config uses `140` for the theatrical movie and `146` for the deleted scenes. Equal heights skip the adjustment.

### Enable the Goodbye Love facial repair

Install [NumPy](#optional-numpy-installation) and set `enable_facial_antialiasing = true` under `[deleted_video.goodbye_love]` to smooth jagged edges along faces in the scene. The `antialiasing_reference_frame` marks the first frame of the shot where Roger changes rooms while packing.

### Configure the AC-3 compatibility track

Under `[movie]`, set `include_compatibility_track` to `true` (the default) to include the AC-3 5.1 compatibility track, or `false` to leave it out.

## Inspection and analysis tools

Replace the placeholders in angle brackets with your own values.

To speed up theatrical fade and audio inspection, see [Optional theatrical clips and audio cache](#optional-theatrical-clips-and-audio-cache) in Setup.

### Convert frames and timestamps

```sh
python rent_tools.py convert-time <frame-or-timestamp>
```

Supply a frame number or a timestamp in `HH:MM:SS[.sss]` format. Run `python rent_tools.py convert-time` for an interactive prompt and enter `q` to quit.

### Inspect fades and audio levels

```sh
python rent_tools.py inspect-fade <frame-or-timestamp>
```

The fade tool measures darkness for 24 frames by default, starting at the specified frame or timestamp.

```sh
python rent_tools.py inspect-audio <timestamp>
```

The audio tool reports the loudest channel's average level (`Max RMS`) and the peak audio level in each 10 ms interval. It measures one second by default. Supply a timestamp in `HH:MM:SS` format with optional fractional seconds. Timestamps can include fractions of a millisecond, and the tool rounds the starting point to the nearest audio sample.

Both tools print a table. Use `--source <source>` to choose `theatrical` (the default) or `deleted`. Add `--output` by itself to also save `Fade Report.html` or `Audio Report.html` in `Analysis Reports/`.

### Inspect unwanted high-pitched tones

After [installing NumPy](#optional-numpy-installation), run this command.

```sh
python rent_tools.py inspect-tones
```

Open the report in your browser using the path printed by the command. The report compares the original and filtered audio. The default is `Analysis Reports/Tone Report.html`. Add `--cutoff-hz <frequency>` to try a different cutoff in Hz for the report.
