"""Render Rent Extended Edition, a scene preview, or comparison videos."""

import argparse
from pathlib import Path
import sys

from rent_shared.config import CONFIG_PATH, numbered_path
from rent_render.comparison import render_comparison
from rent_render.movie import SCENES, render_movie
from rent_render.preview import render_preview


def render_path(args):
    root = CONFIG_PATH.parent
    if args.movie:
        return root / (args.output or "Rent (2005) - Extended Edition.mkv")
    folder = root / "Previews"
    name = args.preview.replace("-", " ").title() + ".mkv"
    return folder / args.output if args.output else numbered_path(folder / name)


def comparisons(args):
    folder = CONFIG_PATH.parent / "Edition Comparisons"
    if args.comparison == "both" and args.output:
        folder /= args.output
        if folder.suffix.lower() == ".mp4" or (folder.exists() and not folder.is_dir()):
            raise ValueError("Choose an output folder when rendering both comparisons.")
    for mode, name in (("showcase", "Extended Edition - Deleted Scene Integration"),
                       ("endings", "Alternate Ending Comparison")):
        if args.comparison not in ("both", mode):
            continue
        if args.output and args.comparison != "both":
            output = folder / args.output
        else:
            output = numbered_path(folder / f"RENT (2005) - {name}.mp4")
        render_comparison(CONFIG_PATH, output, private=mode == "endings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--movie", action="store_true", help="Smart render all edits into a complete MKV.")
    action.add_argument("--preview", choices=SCENES, help="Render an insertion with theatrical context.")
    action.add_argument("--comparison", nargs="?", const="both", choices=("both", "showcase", "endings"),
                        help="Render both comparisons or just one MP4 in Edition Comparisons/.")
    parser.add_argument("--output", type=Path, help="Choose a filename for one video or a folder for both comparisons.")
    args = parser.parse_args()

    try:
        if args.comparison:
            comparisons(args)
            return 0
        output = render_path(args)
        if args.movie:
            render_movie(CONFIG_PATH, output)
        else:
            render_preview(CONFIG_PATH, output, SCENES[args.preview])
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
