import os


def retry_limit():
    return int(os.environ.get("SYNC_RETRIES", "3"))


def timeout_seconds():
    return float(os.environ.get("SYNC_TIMEOUT", "30"))
