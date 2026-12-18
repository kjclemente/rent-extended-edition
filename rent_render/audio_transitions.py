"""Sample-accurate fades for interleaved floating-point audio."""

from math import cos, pi, sin, sqrt


def equal_power_gain(position):
    return sin(pi * position / 2)


def raised_cosine(position):
    """Gain from zero to unity, with flat ends."""
    return 0.5 - 0.5 * cos(pi * position)


def fade(samples, channels, start, length, *, fade_in):
    """Apply a raised-cosine fade in place. Indices are per channel."""
    if length < 2 or start < 0 or (start + length) * channels > len(samples):
        raise ValueError("Audio fade does not fit the supplied samples.")
    for i in range(length):
        gain = raised_cosine(i / (length - 1))
        if not fade_in:
            gain = 1 - gain
        base = (start + i) * channels
        for index in range(base, base + channels):
            samples[index] *= gain


def crossfade(outgoing, incoming, channels, length, *, curve, outgoing_samples=None):
    """Use complementary power unless the outgoing track has its own faded endpoint."""
    size = channels * length
    if length < 2 or size > min(len(outgoing), len(incoming)):
        raise ValueError("Audio crossfade does not fit both tracks.")
    if outgoing_samples is not None and not 0 <= outgoing_samples <= length:
        raise ValueError("Outgoing audio must end within the dissolve.")
    offset = len(outgoing) - size
    for i in range(length):
        gain = curve(i / (length - 1))
        remaining = sqrt(1 - gain * gain) if outgoing_samples is None else float(i < outgoing_samples)
        for index in range(i * channels, (i + 1) * channels):
            incoming[index] = outgoing[offset + index] * remaining + incoming[index] * gain
