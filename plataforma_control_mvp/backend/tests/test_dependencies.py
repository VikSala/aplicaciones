"""Contract check for the dependency conflict discovered in v1.0.0."""
import re
from pathlib import Path


def test_webpush_crypto_constraints_are_compatible():
    requirements = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text()
    assert re.search(r"(?m)^pywebpush==2\.5\.0$", requirements)
    match = re.search(r"(?m)^cryptography==([0-9]+\.[0-9]+\.[0-9]+)$", requirements)
    assert match, "Pin cryptography to a tested version"
    version = tuple(map(int, match.group(1).split(".")))
    assert version >= (47, 0, 0), "pywebpush 2.5.0 requires cryptography>=47.0.0"
