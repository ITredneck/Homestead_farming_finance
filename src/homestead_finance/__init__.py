"""Farm and homestead books, kept in one SQLite file."""

__version__ = "0.2.0"


class FarmError(Exception):
    """A problem the person can fix. The message is shown as is."""
