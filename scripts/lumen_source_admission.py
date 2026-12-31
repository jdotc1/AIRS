#!/usr/bin/env python3
"""Admit the vendored Lumen 1.3.0 sources by the digest of the whole directory."""
import hashlib
import pathlib
import sys

DIGEST = '5b0ab79c729e89a6f6fb400f10e6a72e975d1b9cbdd1abb99c815df1c3776e05'


def digest(root):
    """SHA-256 over every file's relative path, size and bytes, in the order of the paths."""
    root = pathlib.Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Lumen source directory is missing or a link')
    files = {}
    for item in root.rglob('*'):
        name = item.relative_to(root).as_posix()
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError(f'Lumen source is not an ordinary file: {name}')
        if item.is_file():
            files[name.encode()] = item
    result = hashlib.sha256()
    for name in sorted(files):
        data = files[name].read_bytes()
        result.update(b'%d %s %d\n' % (len(name), name, len(data)) + data)
    return result.hexdigest()


def main(root, expected=DIGEST):
    if digest(root) != expected:
        raise ValueError('Lumen sources differ from the admitted 1.3.0 copy')


if __name__ == '__main__':
    try:
        main(sys.argv[1])
    except (IndexError, OSError, ValueError) as error:
        raise SystemExit(str(error))
