from pathlib import Path
import sys


is_macos = sys.platform == "darwin"
if not is_macos:
    from tkinter import Tcl, TclError

    try:
        Tcl()
    except TclError as error:
        raise SystemExit(f"A working Tcl/Tk installation is required for character file dialogs. {error}") from error


root = Path(SPECPATH)
stock_characters = (
    "apple_apple.json",
    "ashley_argon.json",
    "brad_brick.json",
    "charlie_cheese.json",
    "emma_jean.json",
    "fredrick_fontaine.json",
    "jasmine_jazz.json",
    "judy.json",
)
data_files = [(str(root / "assets"), "assets"), (str(root / "LICENSE"), ".")]
data_files.extend((str(root / "characters" / name), "characters") for name in stock_characters)

analysis = Analysis(
    [str(root / "main.py")],
    pathex=[str(root), str(root / "src")],
    datas=data_files,
    # On macOS the character file picker uses osascript.
    excludes=["tkinter"] if is_macos else [],
)
archive = PYZ(analysis.pure)
if sys.platform == "win32":
    executable = EXE(
        archive,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        name="Pypeople",
        console=False,
        upx=False,
    )
else:
    executable = EXE(
        archive,
        analysis.scripts,
        [],
        exclude_binaries=True,
        name="Pypeople",
        console=False,
        upx=False,
    )
    distribution = COLLECT(
        executable,
        analysis.binaries,
        analysis.datas,
        name="Pypeople-macos" if is_macos else "Pypeople",
        upx=False,
    )
    if is_macos:
        app = BUNDLE(
            distribution,
            name="Pypeople.app",
            bundle_identifier="io.github.gitgetgot415.pypeople",
        )
