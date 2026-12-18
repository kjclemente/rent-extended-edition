"""Small independent project for CLI tests, without the user's media or config."""

from pathlib import Path
import shutil


def install_scripts(root):
    source = Path(__file__).resolve().parents[1]
    for script in ("create_rent_extended.py", "rent_tools.py"):
        shutil.copyfile(source / script, root / script)
    for package in ("rent_shared", "rent_render", "rent_tools"):
        target = root / package
        target.mkdir()
        for path in (source / package).iterdir():
            if path.suffix in {".py", ".html"}:
                shutil.copyfile(path, target / path.name)
    inputs = root / "Input Files"
    inputs.mkdir()
    return inputs
