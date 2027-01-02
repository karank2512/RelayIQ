"""The Celery broker transport must accept the installed redis client.

Opening a broker channel is the first thing the worker does on startup and the first thing
`task.delay()` does in the API. kombu checks the redis-py version at that point, so a
dependency range that lets the two drift apart only fails at runtime.
"""

import redis

from relayiq.workers.celery_app import celery_app

# RFC 2606 reserved name: nothing can be listening, so any real network I/O fails the test.
UNREACHABLE_BROKER = "redis://broker.invalid:6379/0"


def test_the_broker_is_redis():
    assert celery_app.connection_for_write().transport.driver_type == "redis"


def test_broker_channel_opens_with_the_installed_redis_client(monkeypatch):
    pings = []
    # A new channel sends one PING to prove the server is there. Everything before it
    # (transport import, redis-py version check, client and pool construction) is local.
    monkeypatch.setattr(redis.Redis, "ping", lambda self, **kwargs: pings.append(1) or True)

    with celery_app.connection_for_write(UNREACHABLE_BROKER) as conn:
        channel = conn.channel()
        assert isinstance(channel.client, redis.Redis)

    assert pings == [1]
