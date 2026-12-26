"""Errors raised when handling responsibilities and their positions"""


class ResponsibilityConfigurationError(ValueError):
    """
    Raised when a responsibility positions configuration file is missing or invalid
    """


class ResponsibilityRefusedError(ValueError):
    """
    Raised when an operation on a responsibility is refused; nothing has been written
    """


class ResponsibilityEventError(RuntimeError):
    """
    Raised when a responsibility has been written but its events could not be sent
    """
