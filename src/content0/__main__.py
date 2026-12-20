"""`python -m content0` is `content0 serve`."""

from __future__ import annotations

import sys

from content0.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["serve"]))
