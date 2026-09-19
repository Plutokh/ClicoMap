"""Small, hashable cache keys for local files, including absent inputs."""
from pathlib import Path


def file_revision(path):
    path = Path(path)
    try:
        stat = path.stat()
    except FileNotFoundError:
        return (str(path), None)
    return (str(path), stat.st_size, stat.st_mtime_ns)
