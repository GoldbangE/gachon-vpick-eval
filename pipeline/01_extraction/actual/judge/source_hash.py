"""File hash helper extracted from luna_forced_choice_repeats.py."""

import hashlib
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
