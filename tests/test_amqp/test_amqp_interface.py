import asyncio
from unittest.mock import AsyncMock

from app.amqp.amqp_interface import AMQPInterface
from app.config import get_app_settings


async def test_amqp_connect(mock_connect):
    """
    Test AMQP interface initialization.
    :param mock_connect:
    :return:
    """
    settings = get_app_settings()
    amqp_interface = AMQPInterface(settings)
    await amqp_interface.connect()
    assert isinstance(amqp_interface.pika_channel.set_qos, AsyncMock)
    assert isinstance(amqp_interface.pika_channel.declare_exchange, AsyncMock)
    assert mock_connect.call_count == 1
    assert mock_connect.call_args[0][
               0] == "amqp://rabbitmq_test_user:rabbitmq_test_password@rabbitmq_test_host/"
    assert amqp_interface.pika_channel.set_qos.called
    # 3 exchanges (graph, publications, directory), each declared with its dead-letter exchange
    assert amqp_interface.pika_channel.declare_exchange.call_count == 6
    assert [key in amqp_interface.pika_exchanges for key in
            ["people", "structures", "publications"]]


async def test_structures_topic_has_single_worker(mock_connect):  # pylint: disable=unused-argument
    """
    Structures messages must be processed sequentially (one worker) so that a child
    structure is never handled before its parents; other topics keep parallel workers.
    :param mock_connect:
    :return:
    """
    settings = get_app_settings()
    amqp_interface = AMQPInterface(settings)
    await amqp_interface.connect()
    workers = amqp_interface.message_processing_workers
    try:
        assert len(workers[settings.amqp_structures_topic]) == 1
        assert len(workers[settings.amqp_people_topic]) == settings.amqp_task_parallelism_limit
        assert len(workers[settings.amqp_publications_batch_topic]) == \
               settings.amqp_task_parallelism_limit
    finally:
        for topic_workers in workers.values():
            for worker in topic_workers:
                worker.cancel()


async def test_projects_queue_is_bound_with_single_worker(
        mock_connect):  # pylint: disable=unused-argument
    """
    The projects queue is declared with a dead-letter queue, bound to the directory exchange
    with the projects routing key, and consumed by a single worker.
    :param mock_connect:
    :return:
    """
    settings = get_app_settings()
    amqp_interface = AMQPInterface(settings)
    await amqp_interface.connect()
    workers = amqp_interface.message_processing_workers
    try:
        declare_calls = [c for c in amqp_interface.pika_channel.declare_queue.call_args_list
                         if c.args and c.args[0] == settings.amqp_projects_queue_name]
        assert len(declare_calls) == 1
        arguments = declare_calls[0].kwargs["arguments"]
        assert arguments["x-dead-letter-exchange"] == \
               f"dlx.{settings.amqp_directory_exchange_name}"
        assert arguments["x-dead-letter-routing-key"] == settings.amqp_projects_queue_name
        projects_queue = amqp_interface.pika_queues[settings.amqp_projects_topic]
        routing_keys = [c.kwargs.get("routing_key") for c in projects_queue.bind.call_args_list]
        assert settings.amqp_directory_project_event_routing_key in routing_keys
        assert len(workers[settings.amqp_projects_topic]) == 1
    finally:
        for topic_workers in workers.values():
            for worker in topic_workers:
                worker.cancel()


async def test_app_listens_to_every_bound_topic(test_app, monkeypatch):
    """
    When the app opens its RabbitMQ connexion
    Then a listener is started for every topic whose queue the interface binds,
    projects included
    :param test_app:
    :param monkeypatch:
    :return:
    """
    settings = get_app_settings()
    listen = AsyncMock()
    monkeypatch.setattr(test_app.amqp_interface, "connect", AsyncMock())
    monkeypatch.setattr(test_app.amqp_interface, "listen", listen)
    await test_app.open_rabbitmq_connexion()
    await asyncio.sleep(0)
    listened_topics = {call.args[0] for call in listen.call_args_list}
    assert settings.amqp_projects_topic in listened_topics
    assert listened_topics == set(test_app.amqp_interface.keys)
