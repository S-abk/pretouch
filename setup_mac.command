#!/bin/sh
# Run once. Installs what Pretouch needs inside this folder.
cd "$(dirname "$0")" || exit 1
if ! python3 -c "import sys; sys.exit(sys.version_info < (3, 12))" 2>/dev/null; then
  echo "Pretouch needs Python 3.12 or newer. Install Python 3.13 from https://www.python.org/downloads/ and run this again."
  exit 1
fi
python3 -m venv venv && venv/bin/python -m pip install -r requirements.txt && echo "Done. See README.md for how to run it."
