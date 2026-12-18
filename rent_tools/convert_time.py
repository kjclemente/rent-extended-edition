"""Convert between zero-based frames and elapsed timestamps."""

from rent_shared.frame_timing import VIDEO_FRAME_RATE, frame_to_timestamp, parse_frame_reference


def register_command(commands):
    parser = commands.add_parser("convert-time", help="Convert between frames and timestamps.")
    parser.add_argument(
        "reference", nargs="?", metavar="FRAME_OR_TIMESTAMP",
        help="Zero-based frame or HH:MM:SS[.sss] timestamp. Omit to open the prompt.",
    )
    parser.set_defaults(handler=run_convert_time)


def print_conversion(value):
    frame = parse_frame_reference(value.strip())
    print(f"Frame {frame} = {frame_to_timestamp(frame)}")


def run_convert_time(args):
    if args.reference is not None:
        print_conversion(args.reference)
        return

    print(f"Enter a zero-based frame or HH:MM:SS[.sss] timestamp at {VIDEO_FRAME_RATE} fps. Enter q to quit.")
    while True:
        try:
            value = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if value.lower() == "q":
            return
        try:
            print_conversion(value)
        except ValueError as error:
            print(f"Error: {error}")
