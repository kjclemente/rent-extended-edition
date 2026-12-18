"""Optional NumPy filter for a single luma crop."""

import numpy as np


def fix(Y, top, bottom, *, wide=False):
    a = Y.astype(float)
    h, w = a.shape
    r = np.arange(h)
    # Locate the first sustained rise from dark background into lit skin.
    # The window in the wide shot can be brighter than the usual background.
    low, high = (106, 106) if wide else (76, 86)
    x = np.argmax((a[:, 50:-24] > low) & (a[:, 53:-21] > high), axis=1) + 50

    def smooth(v, s):
        k = np.arange(-3 * s, 3 * s + 1)
        weight = np.exp(-0.5 * (k / s) ** 2)
        return np.convolve(np.pad(v, 3 * s, mode='edge'), weight / weight.sum(), 'valid')
    med = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(x, 5, mode='edge'), 11), axis=1)
    x = np.where(abs(x - med) > 6, med, x)
    edge = smooth(x, 5)
    col = np.clip(np.rint(edge).astype(int)[:, None] + np.arange(-16, 17), 0, w - 1)
    dst = a[r[:, None], col]
    acc = 0
    denom = 0
    # Sample along the smoothed contour, never across adjacent frames.
    for dy in range(-10, 11):
        j = np.clip(r + dy, 0, h - 1)
        u = np.clip(col + (edge[j] - edge)[:, None], 0, w - 2)
        i = u.astype(int)
        weight = np.exp(-0.5 * (dy / 4.5) ** 2)
        acc += weight * ((1 - (u - i)) * a[j[:, None], i] + (u - i) * a[j[:, None], i + 1])
        denom += weight
    b = acc / denom
    for _ in range(3):
        b = (np.roll(b, 1, 1) + 2 * b + np.roll(b, -1, 1)) / 4
    mask = np.clip((14 - abs(col - edge[:, None])) / 6, 0, 1) * np.clip(np.minimum(r - top, bottom - r) / 14, 0, 1)[:, None]
    mask *= np.clip((dst[:, 23:26].mean(1) - dst[:, 6:9].mean(1) - 30) / 45, 0, 1)[:, None]
    out = Y.copy()
    out[r[:, None], col] = np.rint(dst + mask * (b - dst))
    return out


def repair(frame, shot, offset):
    """Modify only a narrow strip of the luma plane in a YUV420 crop."""
    y = np.frombuffer(frame, np.uint8, count=shot.width * shot.height).reshape(shot.height, shot.width)
    times, starts, ends = zip(*shot.keys)
    top, bottom = [round(np.interp(offset, times, k)) - shot.y for k in (starts, ends)]
    left = 1206 - shot.x if shot.mimi else 0
    if shot.wide:
        # Anchor the search to the lit cheek, excluding the nearby window frame.
        light = y[top - 2:top + 13, 150:315].mean(0) > 104
        if not light.any():
            return
        left = 150 + int(light.argmax()) - 64
    region = y[top - 24:bottom + 24, left:]
    filtered = fix(region, 24, len(region) - 24, wide=shot.wide)
    if shot.mimi or shot.wide:
        threshold = 78 if shot.mimi else 106
        cheek = np.argmax(region[:, 50:110] > threshold, axis=1) + 50
        radius = 4 if shot.mimi else 3
        windows = np.lib.stride_tricks.sliding_window_view(np.pad(cheek, radius, mode="edge"), 2 * radius + 1)
        distance = np.arange(region.shape[1]) - np.median(windows, axis=1)[:, None]
        if shot.mimi:
            # Keep the earring outside the blend on the shadow side of the cheek.
            weight = np.clip(np.minimum((distance + 3) / 3, (10 - distance) / 5), 0, 1)
        else:
            # The smaller face leaves only a few pixels between the outline and lips.
            weight = np.clip((5 - abs(distance)) / 3, 0, 1)
        filtered = np.rint(region * (1 - weight) + filtered * weight)
    region[:] = filtered
