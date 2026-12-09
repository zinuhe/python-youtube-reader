class YoutubeReaderError(Exception):
    """Base class for every error raised by the reader."""


class SourceError(YoutubeReaderError):
    """A provider failed; carries the provider name and a human-readable message."""

    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


class ModelUnavailable(YoutubeReaderError):
    """The local model cannot be reached or is not installed under the configured name."""
