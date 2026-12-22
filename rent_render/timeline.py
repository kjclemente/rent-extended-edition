"""Apply one edit to a theatrical window, independent of the output container."""

from array import array

from rent_shared.config import DELETED_SCENES_KEY, THEATRICAL_MOVIE_KEY
from rent_shared.frame_source import resolve_frame_source

from .audio import CHANNELS, RATE, SAMPLES_PER_FRAME, focus_dialogue
from .audio_transitions import crossfade, equal_power_gain, fade
from .edits import AudioHandoff, AudioPrelap, CutToBlack, Dissolve, FadeThroughBlack, FromBlack
from .facial_antialiasing import overlay_crops, prepare_crops
from .letterbox import letterbox_filter
from .scene_media import video_range
from .video_transitions import BLACK_FRAMES, FADE_IN, FRAME_CLOCK, dissolve, fade_from_black, fade_to_black, hold_black


ANTI_CLICK = RATE * 5 // 1000  # Samples per channel, inside each retained edge.


def write_audio(audio, window, stream, *, context=None):
    """Append interleaved float64 samples, preserving the theatrical source clock."""
    edit = window.edit
    stride = CHANNELS * SAMPLES_PER_FRAME
    # Read across the replaced frames once to keep both theatrical joins sample-aligned.
    if context is None:
        context = audio.theatrical(window.first_frame, window.stop_frame - window.first_frame)
    first, skip = edit.start_frame, 0
    if isinstance(edit.entrance, AudioHandoff):
        first, skip = divmod(edit.deleted_audio_start_sample, SAMPLES_PER_FRAME)
    scene = memoryview(audio.scene(first, edit.end_frame + 1 - first))
    if edit.focus_center:
        focus_dialogue(scene)
    resume = len(context) - window.follow * stride
    prelap = 0
    if isinstance(edit.exit, CutToBlack):
        prelap = (edit.resume * SAMPLES_PER_FRAME - edit.exit.audio_resume_sample) * CHANNELS
    # Keep any audio before the first returning picture in the same fade.
    returning = array("d", context[resume - prelap:])
    keep = window.lead * stride
    if isinstance(edit.entrance, AudioHandoff):
        # The two tracks share the same clock here. Mix corresponding samples
        # once and continue straight through the picture cut.
        keep = (edit.entrance.first_sample - window.first_frame * SAMPLES_PER_FRAME) * CHANNELS
        length = edit.entrance.length
        outgoing = context[keep:keep + length * CHANNELS]
        incoming = scene[skip * CHANNELS:]
        crossfade(outgoing, incoming, CHANNELS, length, curve=equal_power_gain)
    elif isinstance(edit.entrance, Dissolve):
        outgoing = context[window.lead * stride:(window.lead + edit.overlap) * stride]
        stop = edit.entrance.outgoing_samples
        fade(outgoing, CHANNELS, stop - ANTI_CLICK, ANTI_CLICK, fade_in=False)
        crossfade(outgoing, scene, CHANNELS, edit.overlap * SAMPLES_PER_FRAME,
                  curve=edit.entrance.audio_gain, outgoing_samples=stop)
    else:
        fade_in_samples = ANTI_CLICK
        if isinstance(edit.entrance, FromBlack):
            fade_in_samples = FADE_IN * SAMPLES_PER_FRAME  # Match the cemetery picture fade.
            keep = (edit.entrance.audio_end_sample + 1 - window.first_frame * SAMPLES_PER_FRAME) * CHANNELS
        fade(context, CHANNELS, keep // CHANNELS - ANTI_CLICK, ANTI_CLICK, fade_in=False)
        fade(scene, CHANNELS, 0, fade_in_samples, fade_in=True)
    if isinstance(edit.exit, AudioPrelap):
        # Mix the theatrical lead into the last deleted frames without
        # shifting the first sample played under the returning picture.
        transition = edit.exit
        incoming = context[resume - transition.lead * CHANNELS:resume]
        fade(incoming, CHANNELS, 0, transition.fade_in, fade_in=True)
        fade(scene, CHANNELS, len(scene) // CHANNELS - transition.fade_out, transition.fade_out, fade_in=False)
        tail = scene[-len(incoming):]
        for i, sample in enumerate(incoming):
            tail[i] += sample
    elif isinstance(edit.exit, FadeThroughBlack):
        length = edit.exit.fade_out * SAMPLES_PER_FRAME
        fade(scene, CHANNELS, edit.scene_frames * SAMPLES_PER_FRAME - length, length, fade_in=False)
        delay = edit.exit.return_delay * SAMPLES_PER_FRAME
        returning[:delay * CHANNELS] = array("d", [0]) * (delay * CHANNELS)
        fade(returning, CHANNELS, delay, edit.exit.return_fade * SAMPLES_PER_FRAME, fade_in=True)
    else:
        fade(scene, CHANNELS, len(scene) // CHANNELS - ANTI_CLICK, ANTI_CLICK, fade_in=False)
        fade(returning, CHANNELS, 0, ANTI_CLICK, fade_in=True)

    array("d", context[:keep]).tofile(stream)
    if isinstance(edit.entrance, FromBlack):
        stream.write(bytes(((window.lead + BLACK_FRAMES) * stride - keep) * 8))
    stream.write(scene[skip * CHANNELS:])
    if isinstance(edit.exit, CutToBlack):
        stream.write(bytes((edit.exit.black_frames * stride - prelap) * 8))
    elif isinstance(edit.exit, FadeThroughBlack):
        stream.write(bytes(BLACK_FRAMES * stride * 8))
    returning.tofile(stream)


def picture_graph(config_path, config, window, directory=None):
    edit = window.edit
    letterbox = letterbox_filter(config)
    movie = resolve_frame_source(config, config_path, THEATRICAL_MOVIE_KEY)
    deleted = resolve_frame_source(config, config_path, DELETED_SCENES_KEY)
    inputs, graph = [], []
    before = video_range(movie, window.first_frame, window.lead + edit.overlap, "before", inputs, graph)
    scene = video_range(deleted, edit.start_frame, edit.scene_frames, "scene", inputs, graph)
    after = video_range(movie, edit.resume, window.follow, "after", inputs, graph)
    scene = overlay_crops(edit, scene, graph, len(inputs))
    inputs.extend(prepare_crops(edit, deleted.media_path, directory))
    parts = picture_parts(edit, window.lead, before, scene, after, graph, letterbox)
    graph.append(f"{''.join(parts)}concat=n={len(parts)}:v=1:a=0,{FRAME_CLOCK}[picture]")
    return inputs, ";".join(graph)


def picture_parts(edit, lead_frames, before, scene, after, graph, letterbox):
    """Apply the same transition filters to preview inputs or movie segments."""

    def effect(expression, name):
        label = f"[{name}]"
        graph.append(expression + label)
        return label

    if letterbox:
        scene = effect(f"{scene}{letterbox}", "letterboxed")

    parts = [before]
    if isinstance(edit.entrance, FromBlack):
        parts = [effect(f"{before}{FRAME_CLOCK},{hold_black()}", "lead")]
        scene = effect(f"{scene}{FRAME_CLOCK},{fade_from_black()}", "body")
    elif isinstance(edit.entrance, Dissolve):
        graph.append(f"{before}split[pre][outgoing]")
        lead = effect(f"[pre]trim=end_frame={lead_frames},{FRAME_CLOCK}", "lead")
        left = effect(f"[outgoing]trim=start_frame={lead_frames},{FRAME_CLOCK}", "left")
        graph.append(f"{scene}split[incoming][rest]")
        right = effect(f"[incoming]trim=end_frame={edit.overlap},{FRAME_CLOCK}", "right")
        parts = [lead, effect(f"{left}{right}{dissolve(edit.overlap)}", "overlap")]
        scene = effect(f"[rest]trim=start_frame={edit.overlap},{FRAME_CLOCK}", "body")
    if isinstance(edit.exit, CutToBlack):
        scene = effect(f"{scene}{hold_black(edit.exit.black_frames)}", "ending")
    elif isinstance(edit.exit, FadeThroughBlack):
        scene = effect(f"{scene}{fade_to_black(edit.scene_frames - edit.overlap, edit.exit.fade_out)}", "ending")
        after = effect(f"{after}{FRAME_CLOCK},{fade_from_black()}", "return")
    parts.extend([scene, after])
    return parts
