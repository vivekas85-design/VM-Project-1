#!/bin/sh
# Start VM Wholesale on Mac or Linux:  sh start-mac-linux.sh
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/ and run this again."
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "Setting up for the first time, please wait a minute..."
  python3 -m venv .venv && .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt || {
    echo "Setup failed. Check your internet connection and try again."; rm -rf .venv; exit 1; }
fi
exec .venv/bin/python app.py
