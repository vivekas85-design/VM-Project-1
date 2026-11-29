#!/bin/sh
# Run this file to start VM Wholesale on Mac or Linux:  sh start-mac-linux.sh
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt --quiet
python3 app.py
