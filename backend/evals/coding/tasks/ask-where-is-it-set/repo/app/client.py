from app.settings import retry_limit, timeout_seconds


class SyncClient:
    def __init__(self, transport):
        self.transport = transport

    def send(self, payload):
        last = None
        for _ in range(retry_limit()):
            try:
                return self.transport(payload, timeout=timeout_seconds())
            except OSError as error:
                last = error
        raise last
