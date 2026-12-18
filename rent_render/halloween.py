"""Insert Halloween with straight picture and audio cuts."""

from .edits import Insertion, frame_settings


def plan(config):
    cut, start, end = frame_settings(config, "halloween", "theatrical_insert_frame", "start_frame", "end_frame")
    return Insertion(cut, cut, start, end)
