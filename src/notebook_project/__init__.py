"""Small, installed helpers for reproducible notebook reports."""
# Every command and notebook imports this package first, so Google Drive locations work in all of them.
from . import storage  # noqa: F401  (registers Google Drive with the library's storage module)
