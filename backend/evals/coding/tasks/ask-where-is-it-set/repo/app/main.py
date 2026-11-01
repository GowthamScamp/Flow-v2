from app.client import SyncClient


def run(transport, payloads):
    client = SyncClient(transport)
    return [client.send(payload) for payload in payloads]
