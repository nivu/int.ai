"""The worker must not hang forever on a Redis connection the proxy dropped."""


def test_broker_transport_has_socket_timeout_keepalive_and_health_check():
    from app.worker import celery_app

    opts = celery_app.conf.broker_transport_options
    assert opts["socket_timeout"] > 0
    assert opts["socket_connect_timeout"] > 0
    assert opts["socket_keepalive"] is True
    assert opts["retry_on_timeout"] is True
    assert opts["health_check_interval"] > 0
    assert celery_app.conf.broker_connection_retry_on_startup is True


def test_result_backend_gets_the_same_protection():
    from app.worker import celery_app

    conf = celery_app.conf
    assert conf.redis_socket_timeout > 0
    assert conf.redis_socket_connect_timeout > 0
    assert conf.redis_socket_keepalive is True
    assert conf.redis_retry_on_timeout is True
    assert conf.redis_backend_health_check_interval > 0
