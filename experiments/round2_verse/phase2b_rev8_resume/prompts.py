"""Actual prompt assembly for all three arms. No native self-edit section."""
from pathlib import Path
import hashlib
import re

COMMON_SHA = '1dc5b030ea651218f0cec2362ede040fdc827999392cd9802405301c8fc3e3cc'
SEED_SHAS = {'prompt.md': 'd7a69cca821b5734dd4b4cb0a599cfe12f8cc6fcaf81107e655c7b554f19d08e',
             'search.md': '66e07d2dfc8390f2d27b0af6591541efee1dfb0a4cc459d83a98156e0ed3cdb0'}
FORBIDDEN_GENERIC = re.compile(r'(?i)\bswe\b|terminal[ -]?bench|\bgit\b|python|pytest|\bimo\b|mathemat|proof|review|grading|rubric|审稿|数学|证明|量表|评分')
ARMS = ('I0_aware_verse', 'I_textbook_verse_seed', 'I_textbook_generic')


def read_exact(path, expected):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Frozen prompt bytes changed')
    return data.decode('utf-8')


def assemble(arm, common_path, seed_root, generic_path, generic_sha256):
    if arm not in ARMS:
        raise ValueError('Unknown arm')
    common = read_exact(common_path, COMMON_SHA)
    if arm == ARMS[0]:
        return common
    prefix = '\n\nThe following existing guides are read-only. Submit changes only to the executor proposal target.\n'
    if arm == ARMS[1]:
        return common + prefix + '\n\n'.join(read_exact(Path(seed_root) / name, sha) for name, sha in SEED_SHAS.items())
    generic = read_exact(generic_path, generic_sha256)
    if FORBIDDEN_GENERIC.search(generic):
        raise ValueError('Generic guide contains prohibited domain vocabulary')
    return common + prefix + generic
