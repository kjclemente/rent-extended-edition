"""FFmpeg filters for deleted-scene audio."""


LOWPASS_TAPS = 1023
LOWPASS_KAISER_BETA = 8.6


def deleted_audio_lowpass_ir(sample_rate, cutoff_hz):
    """Return the FFmpeg source that generates the renderer's FIR coefficients."""
    return f"sinc=r={sample_rate}:lp={cutoff_hz}:lptaps={LOWPASS_TAPS}:beta={LOWPASS_KAISER_BETA}"


def deleted_audio_lowpass_graph(input_label, output_label, sample_rate, cutoff_hz):
    """Filter a stereo stream while keeping its sample count and alignment."""
    if cutoff_hz == 0:
        return f"[{input_label}]asetpts=N/SR/TB[{output_label}]"

    # The symmetric FIR delays audio by half its order. Keep the last
    # samples by padding the input before trimming the delay from the output.
    delay = (LOWPASS_TAPS - 1) // 2
    return (
        f"{deleted_audio_lowpass_ir(sample_rate, cutoff_hz)}[cutoff_ir];"
        f"[{input_label}]apad=pad_len={delay}[cutoff_padded];"
        "[cutoff_padded][cutoff_ir]afir=irfmt=mono:irnorm=-1:precision=double,"
        f"atrim=start_sample={delay},asetpts=N/SR/TB[{output_label}]"
    )
