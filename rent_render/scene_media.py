"""FFmpeg helpers shared by the render stages."""

from rent_shared.config import inside_input_files

from .video_transitions import PICTURE_FORMAT


def destination(path, suffix):
    output = path.parent.resolve() / path.name
    if output.suffix.lower() != suffix or inside_input_files(output):
        raise ValueError(f"Choose a {suffix} output outside Input Files/.")
    if output.exists() or output.is_symlink():
        raise ValueError(f"Destination already exists: {output}")
    return output


def video_range(source, start, count, name, inputs, filters):
    """Add one frame-counted video range to a filter graph, including clip joins."""
    parts = []
    for path, local, size in source.iter_ranges(start, count):
        index = len(inputs)
        inputs.append(path)
        label = f"[{name}{index}]"
        filters.append(
            f"[{index}:V:0]trim=start_frame={local}:end_frame={local + size},"
            f"setpts=PTS-STARTPTS,{PICTURE_FORMAT}{label}"
        )
        parts.append(label)
    if not parts:
        raise ValueError(f"Empty video range for {name}.")
    if len(parts) == 1:
        return parts[0]
    filters.append(f"{''.join(parts)}concat=n={len(parts)}:v=1:a=0[{name}]")
    return f"[{name}]"
