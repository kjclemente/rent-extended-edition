"""Inspect media used by the Rent Extended Edition project."""

import argparse
import sys

from rent_tools.commands import register_commands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    register_commands(commands)
    args = parser.parse_args()

    try:
        return args.handler(args) or 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
