"""Started by Pretouch.jsx: retouches one photo without a command window, then
writes done.txt so Photoshop knows it can carry on."""
import subprocess
import sys
from pathlib import Path


def main():
    work, strength, dodge_burn = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    # On Windows this runs under pythonw.exe, which has no window. The console
    # version beside it is used for the work so that its messages reach the log.
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    command = [python, "-X", "utf8", Path(__file__).with_name("pretouch.py"), work / "photo.tif",
               "-o", work, "--layers", work, "--strength", strength, "--dodge-burn", dodge_burn]
    try:
        with open(work / "log.txt", "w", encoding="utf-8") as log:
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        (work / "done.txt").write_text("done")


if __name__ == "__main__":
    main()
