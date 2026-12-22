"""Build FFmpeg graphs for comparison footage, edition labels and cards."""

from .comparison_plan import OMISSION_FRAMES
from .letterbox import letterbox_filter
from .scene_media import video_range
from .smart_video import Span, patch_graph, patch_inputs, seek
from .timeline import picture_graph
from .video_transitions import FRAME_CLOCK, PICTURE_FORMAT


STILL = f"scale=in_range=full:out_range=tv,format=yuv420p,setsar=1,{FRAME_CLOCK}"


def still_graph(index, frames, name):
    return f"[{index}:v]{STILL},loop=loop={frames - 1}:size=1:start=0,{FRAME_CLOCK}[{name}]"


def footage_graph(config_path, config, movie, inputs, window, extended, directory):
    if movie.uses_clips:
        if extended:
            paths, graph = picture_graph(config_path, config, window, directory)
        else:
            paths, filters = [], []
            label = video_range(movie, window.first_frame, window.stop_frame - window.first_frame,
                                "original", paths, filters)
            filters.append(f"{label}{FRAME_CLOCK}[picture]")
            graph = ";".join(filters)
        return [arg for path in paths for arg in ("-i", path)], graph
    if extended:
        span = Span(window.first_frame, window.stop_frame, window.edit)
        return patch_inputs(inputs, span, directory), patch_graph(span, letterbox_filter(config))
    args = ["-ss", seek(window.first_frame), "-i", inputs.theatrical_movie]
    count = window.stop_frame - window.first_frame
    return args, f"[0:V:0]trim=end_frame={count},{PICTURE_FORMAT},{FRAME_CLOCK}[picture]"


def excerpt_graph(args, picture, ranges, label, omission):
    index = args.count("-i")
    args.extend(["-i", label])
    graph = [picture, f"[{index}:v]{STILL}[label]"]
    # Drop the middle before overlaying. Both the label and the picture cut to the silent card.
    selection = "+".join(f"between(n,{r.start},{r.stop - 1})" for r in ranges)
    graph.append(f"[picture]select='{selection}',{FRAME_CLOCK}[clips]")
    graph.append("[clips][label]overlay=x=0:y=H-h[marked]")
    if len(ranges) == 1:
        graph.append(f"[marked]{FRAME_CLOCK}[out]")
    else:
        args.extend(["-i", omission])
        graph.extend([still_graph(index + 1, OMISSION_FRAMES, "omitted"),
                      "[marked]split[a][b]",
                      f"[a]trim=end_frame={len(ranges[0])},{FRAME_CLOCK}[head]",
                      f"[b]trim=start_frame={len(ranges[0])},{FRAME_CLOCK}[tail]",
                      f"[head][omitted][tail]concat=n=3:v=1:a=0,{FRAME_CLOCK}[out]"])
    return ";".join(graph)
