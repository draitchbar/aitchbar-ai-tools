"""Prints its arguments as one JSON list (ASCII), for the quoting matrix in
tests/test_onenote_header.py (plan 3.6): the test copies it into a plugin
folder as scripts/onenote.py and calls it through the header's lines."""

import json
import sys

sys.stdout.write(json.dumps(sys.argv[1:]) + "\n")
