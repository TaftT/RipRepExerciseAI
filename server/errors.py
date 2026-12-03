class ProfileProblem(Exception):
    """The user cannot be served yet; `message` says what to do and is shown to them as is."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message
