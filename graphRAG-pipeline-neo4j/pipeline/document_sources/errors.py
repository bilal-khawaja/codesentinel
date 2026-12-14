class SourceError(Exception):
    """A repo/folder source could not be fetched or was refused. `code` is stable for API mapping:
    invalid_url, not_found, auth_failed, rate_limited, too_large, network, unsafe_archive,
    path_not_allowed, git_failed."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
