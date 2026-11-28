"""Build the folder-based Windows release from the project checkout."""

import subprocess
import sys
from pathlib import Path


def main():
    if sys.platform != "win32" or sys.version_info < (3, 11):
        print("Building Pypeople requires Windows and Python 3.11 or newer.")
        return 1

    dist = Path(__file__).resolve().parent
    root = dist.parent
    environment = root / ".venv" / "pypeople-build"
    python = environment / "Scripts" / "python.exe"

    try:
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(environment)], cwd=root, check=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r",
             "requirements-build.txt"],
            cwd=root, check=True,
        )
        subprocess.run(
            [str(python), "-m", "PyInstaller", "--noconfirm",
             "--workpath", "logs/pyinstaller/release", "--distpath", str(dist), "pypeople.spec"],
            cwd=root, check=True,
        )
    except subprocess.CalledProcessError as error:
        return error.returncode

    print(f"Release built at {dist / 'Pypeople' / 'Pypeople.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
