"""Deterministic smoke tests for the exposure CLI fuzz harness."""

from __future__ import annotations

import importlib.util
import pathlib
import random

FUZZ_PATH = pathlib.Path(__file__).resolve().parent.parent / "fuzz" / "fuzz_wp_exposure.py"
SPEC = importlib.util.spec_from_file_location("fuzz_wp_exposure", FUZZ_PATH)
assert SPEC is not None and SPEC.loader is not None
fuzz_mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fuzz_mod)


def test_fuzz_wp_exposure_corner_cases():
    corpus = [
        b"",
        b"\x00\xff",
        b"127.0.0.1",
        b"169.254.169.254",
        b"::ffff:127.0.0.1",
        b"file:///etc/passwd",
        b"https://user:pass@127.0.0.1/",
        b"User-agent: GPTBot\nDisallow: /\nUser-agent: *\nDisallow:\n",
    ]
    for sample in corpus:
        fuzz_mod.fuzz_one_input(sample)


def test_fuzz_wp_exposure_seeded_corpus():
    rng = random.Random(20261222)
    for _ in range(200):
        size = rng.randint(0, 256)
        payload = bytes(rng.randrange(256) for _ in range(size))
        fuzz_mod.fuzz_one_input(payload)
