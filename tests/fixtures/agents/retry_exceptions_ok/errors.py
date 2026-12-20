def retryable_errors() -> list:
    """Exception names this deployment retries."""
    return ["TimeoutError"]
