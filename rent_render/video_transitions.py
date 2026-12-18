"""Frame-counted FFmpeg transitions at the project frame rate."""

from rent_shared.frame_timing import VIDEO_FRAME_RATE


# The theatrical source may omit color tags. Label every branch consistently
# before concat negotiates zscale's output. setparams does not convert pixels.
COLOR_TAGS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
PICTURE_FORMAT = f"setsar=1,format=yuv420p,{COLOR_TAGS}"

SHORT_FADE_OUT = 48
LONG_FADE_OUT = 96
BLACK_FRAMES = 72
FADE_IN = 48
# Give every segment an exact time base, including after FFmpeg concat.
FRAME_CLOCK = f"settb=1/({VIDEO_FRAME_RATE}),setpts=N"


def dissolve(frames):
    """Blend two equal-length streams, with a pure shot on either side."""
    if frames < 1:
        raise ValueError("A dissolve needs a positive frame count.")
    weight = f"((T*{VIDEO_FRAME_RATE}+1)/{frames + 1})"
    return f"blend=all_expr='A*(1-{weight})+B*{weight}':shortest=1"


def hold_black(frames=BLACK_FRAMES):
    return f"tpad=stop_mode=add:stop={frames}:color=black"


def fade_to_black(length, duration):
    """Fade the final frames of a shot, then append the full black interval."""
    if duration not in (SHORT_FADE_OUT, LONG_FADE_OUT) or length < duration:
        raise ValueError("Choose a 48- or 96-frame fade that fits the shot.")
    return f"fade=out:s={length - duration}:n={duration - 1},{hold_black()}"


def fade_from_black():
    return f"fade=in:s=0:n={FADE_IN}"
