"""Build and archive the standalone Windows executable."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def main():
    if sys.platform != "win32" or sys.version_info < (3, 11):
        print("Building Pypeople requires Windows and Python 3.11 or newer.")
        return 1

    dist = Path(__file__).resolve().parent
    root = dist.parent
    environment = root / ".venv" / "pypeople-build"
    python = environment / "Scripts" / "python.exe"
    archive = dist / "PyPeople_WINDOWS.zip"

    try:
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(environment)], cwd=root, check=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r",
             "requirements-build.txt"],
            cwd=root, check=True,
        )
        with TemporaryDirectory(prefix="pypeople-windows-", dir=dist) as build_path:
            build = Path(build_path)
            output = build / "output"
            subprocess.run(
                [str(python), "-m", "PyInstaller", "--noconfirm",
                 "--workpath", str(build / "work"), "--distpath", str(output), "pypeople.spec"],
                cwd=root, check=True,
            )
            executable = output / "Pypeople.exe"
            staged_archive = build / archive.name
            with ZipFile(staged_archive, "w") as release_zip:
                release_zip.write(executable, executable.name)
            staged_archive.replace(archive)
    except subprocess.CalledProcessError as error:
        return error.returncode

    print(f"Release built at {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
