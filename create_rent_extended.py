"""Render the complete Rent Extended Edition or preview an individual scene."""

import argparse
from pathlib import Path
import sys

from rent_shared.config import CONFIG_PATH, numbered_path
from rent_render.movie import SCENES, render_movie
from rent_render.preview import render_preview


def render_path(args):
    root = CONFIG_PATH.parent
    if args.movie:
        return root / (args.output or "Rent (2005) - Extended Edition.mkv")
    folder = root / "Previews"
    name = args.preview.replace("-", " ").title() + ".mkv"
    return folder / args.output if args.output else numbered_path(folder / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--movie", action="store_true", help="Smart render all four edits into a complete MKV.")
    action.add_argument("--preview", choices=SCENES, help="Render an insertion with theatrical context.")
    parser.add_argument("--output", type=Path, help="Override the automatic filename in the project root (movie) "
                        "or in Previews/. Absolute paths are accepted.")
    args = parser.parse_args()

    try:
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
