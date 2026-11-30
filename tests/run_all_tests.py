"""Run all offline conversation reviews and collect their observations."""

import os
from pathlib import Path
import subprocess
import sys

from review_paths import ROOT


def main():
    directory = Path(__file__).resolve().parent
    output = directory / "artifacts"
    env = os.environ.copy()
    env.update(SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy", PYGAME_HIDE_SUPPORT_PROMPT="1")
    commands = []
    for script in sorted(directory.glob("review_*.py")):
        if script.name == "review_paths.py":
            continue
        if script.name == "review_structured_maintenance.py":
            commands.extend([
                (script, "--output", output / "structured_maintenance.json"),
                (script, "--effects", "--output", output / "structured_effects.json"),
            ])
        else:
            commands.append((script,))

    errors = []
    for script, *args in commands:
        print(f"\n{script.name}{' --effects' if '--effects' in args else ''}", flush=True)
        result = subprocess.run([sys.executable, "-B", script, *args], cwd=ROOT, env=env, check=False)
        if result.returncode:
            errors.append((script.name, result.returncode))

    print(f"\nReview outputs are in {output}")
    for name, code in errors:
        print(f"{name} exited with code {code}.", file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
