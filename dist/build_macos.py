"""Build and archive the macOS app bundle from the project checkout."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    if sys.platform != "darwin" or sys.version_info < (3, 11):
        print("Building Pypeople requires macOS and Python 3.11 or newer.")
        return 1

    dist = Path(__file__).resolve().parent
    root = dist.parent
    environment = root / ".venv" / "pypeople-build-macos"
    python = environment / "bin" / "python"
    archive = dist / "PyPeople_MACOS.zip"

    try:
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(environment)], cwd=root, check=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r",
             "requirements-build.txt"],
            cwd=root, check=True,
        )
        with TemporaryDirectory(prefix="pypeople-macos-", dir=dist) as build_path:
            build = Path(build_path)
            output = build / "output"
            subprocess.run(
                [str(python), "-m", "PyInstaller", "--noconfirm",
                 "--workpath", str(build / "work"), "--distpath", str(output), "pypeople.spec"],
                cwd=root, check=True,
            )
            staged_archive = build / archive.name
            subprocess.run(
                ["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                 str(output / "Pypeople.app"), str(staged_archive)],
                check=True,
            )
            staged_archive.replace(archive)
    except subprocess.CalledProcessError as error:
        return error.returncode

    print(f"Release built at {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
