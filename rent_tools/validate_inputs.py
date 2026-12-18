"""Command-line entry point for input validation."""

from rent_shared.config import CONFIG_PATH
from rent_shared.input_validation import validate_inputs


def register_command(commands):
    parser = commands.add_parser("validate-inputs", help="Validate all configured media inputs.")
    parser.set_defaults(handler=run_validate_inputs)


def run_validate_inputs(args):
    inputs = validate_inputs(CONFIG_PATH)
    print(f"Theatrical movie: {inputs.theatrical_movie} (audio track {inputs.theatrical_audio_track})")
    print(f"Deleted scenes: {inputs.deleted_scenes}")
    print("All media inputs passed validation.")
