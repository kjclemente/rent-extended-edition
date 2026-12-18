"""Match deleted picture to the theatrical aperture before transitions."""


def letterbox_filter(config):
    video = config.get("video")
    if not isinstance(video, dict):
        raise ValueError("[video] must be a TOML table.")

    def height(key):
        value = video.get(key)
        if type(value) is not int or not 0 <= value < 540 or value % 2:
            raise ValueError(f"video.{key} must be an even pixel count from 0 through 538.")
        return value

    target = height("theatrical_letterbox_height")
    source = height("deleted_letterbox_height")
    if source == target:
        return ""

    active = 1080 - 2 * target
    filters = []
    if source > target:
        # Fit the height, rounding width to the nearest chroma-aligned pair.
        original = 1080 - 2 * source
        width = 2 * round(960 * active / original)
        left = (width - 1920) // 4 * 2
        filters.extend([
            f"crop=1920:{original}:0:{source}",
            f"zscale=w={width}:h={active}:filter=spline36",
            f"crop=1920:{active}:{left}:0",
        ])
    else:
        # The source already fills the target. Keep the center without resampling.
        filters.append(f"crop=1920:{active}:0:{target}")
    filters.extend([f"pad=1920:1080:0:{target}:black", "setsar=1"])
    return ",".join(filters)
