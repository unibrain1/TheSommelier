#!/usr/bin/env python3
"""Print the public copy of a JSON file.

The site has no login, so the copy holds no `location` key at any depth.

Exit codes:
  0 — the copy is on stdout
  2 — wrong usage
  other — there is no complete copy. A file that cannot be read or parsed
          gives 1.

Usage: public_json.py <file>
"""

import json
import sys
from pathlib import Path

PRIVATE_KEYS = frozenset({"location"})


def strip_private(value: object) -> object:
    """Return a copy of a JSON value without the private keys, at any depth."""
    if isinstance(value, dict):
        return {k: strip_private(v) for k, v in value.items() if k not in PRIVATE_KEYS}
    if isinstance(value, list):
        return [strip_private(v) for v in value]
    return value


def main() -> None:
    """Print the public copy of the file that the first argument names."""
    if len(sys.argv) != 2:
        print("Usage: public_json.py <file>", file=sys.stderr)
        sys.exit(2)
    path = Path(sys.argv[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        # Build the whole copy before the write, so a bad file gives no output.
        public = json.dumps(strip_private(data), indent=2, ensure_ascii=False)
        # Bytes, so the locale of the container does not change the encoding.
        # PYTHONUNBUFFERED makes sys.stdout.buffer raw, and a raw write can stop
        # part way with no error. A buffered writer writes all bytes or raises.
        with open(sys.stdout.fileno(), "wb", closefd=False) as out:
            out.write((public + "\n").encode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        # Only the type: the text of an error can quote a value from the file.
        print(
            f"ERROR: Cannot make a public copy of {path.name}: {type(e).__name__}",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
