"""Which files of a model folder make a version, and how much of it a drive has."""
import fnmatch
import os
import re

from .base import joined

HIDDEN_FILE = re.compile(r"(^\.|\.part$|\.incomplete$|\.joining$)")    # unfinished, or not a model's


def files_matching(base, repo, pattern):
    root = base / repo
    if not root.is_dir():
        return []
    out = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), root)
            if fnmatch.fnmatch(rel, pattern):
                out.append(rel)
    return out


def have_bytes(base, repo, pattern):
    total = 0
    for rel in files_matching(base, repo, pattern):
        try:
            total += (base / repo / rel).stat().st_size
        except OSError:
            pass
    if ".part*" in pattern and (base / repo / joined(pattern)).exists():
        total = max(total, (base / repo / joined(pattern)).stat().st_size)
    return total


def model_folders(base):
    """org/repo for every model folder under base: two levels, like models/nas.sh."""
    out = []
    try:
        for org in sorted(base.iterdir()):
            if org.is_dir() and not org.name.startswith("."):
                out += [f"{org.name}/{d.name}" for d in sorted(org.iterdir())
                        if d.is_dir() and not d.name.startswith(".")]
    except OSError:
        pass
    return out


def folder_files(base, repo):
    """[{path, size}] for a model folder's finished files (hidden and partial files left out)."""
    root, out = base / repo, []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if HIDDEN_FILE.search(f):
                continue
            full = os.path.join(dirpath, f)
            try:
                out.append({"path": os.path.relpath(full, root), "size": os.stat(full).st_size})
            except OSError:
                pass
    return out
