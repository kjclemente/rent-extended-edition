"""Shared HTML report paths and standalone time-domain graphs."""

import argparse
import json
from pathlib import Path
import sys

from rent_shared.config import CONFIG_PATH, inside_input_files, numbered_path


REPORTS = CONFIG_PATH.parent / "Analysis Reports"


def graph_path(value):
    path = REPORTS / value
    if path.suffix.lower() != ".html" or inside_input_files(path):
        raise argparse.ArgumentTypeError("Choose an .html file outside Input Files/.")
    if path.exists() or path.is_symlink():
        raise argparse.ArgumentTypeError(f"Choose a new file. {path} already exists.")
    return path


def default_report(filename):
    """Find a free name without replacing earlier runs."""
    path = numbered_path(REPORTS / filename)
    try:
        return graph_path(path)
    except argparse.ArgumentTypeError as error:
        raise ValueError(str(error)) from error


def add_graph_option(parser, filename):
    parser.add_argument("--output", nargs="?", const=True, type=graph_path, metavar="FILE.html",
                        help=f"Save an HTML graph in Analysis Reports/ or at an absolute path. "
                             f"Omit the filename for {filename} (numbered if needed).")


def report_path(output, filename):
    return default_report(filename) if output is True else output


def write_graph(path, source, rows):
    # Rows contain source timestamp, frame/sample index, and one or two levels.
    write_report(path, "inspection_graph.html", dict(source=source, rows=rows))
    print(f"Graph saved to {path.absolute()}", file=sys.stderr)


def write_report(path, template_name, payload):
    """Embed data safely, creating a new report without replacing an existing file."""
    data = json.dumps(payload, allow_nan=False, separators=(",", ":"))
    template = Path(__file__).with_name(template_name).read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as report:
        report.write(template.replace("__DATA__", data.replace("<", r"\u003c")))
