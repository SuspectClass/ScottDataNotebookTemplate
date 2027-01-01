"""Small, installed helpers for reproducible notebook reports."""
# Every command and notebook imports this package first, so Google Drive locations work in all of them.
from . import publishing  # noqa: F401  (enables Google Drive)
