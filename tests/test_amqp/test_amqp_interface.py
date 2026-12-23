import asyncio
from unittest.mock import AsyncMock, MagicMock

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


class _QueueIterator:
    """Stand-in for an aio_pika queue iterator delivering the given messages"""

    def __init__(self, messages):
        self._messages = list(messages)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)


async def _listen_with_inner_queue_at_threshold(amqp_interface: AMQPInterface, topic: str):
    """
    Stop the workers of every topic (keeping them registered), fill the inner queue
    of the topic up to the threshold at which listen adds a worker, then deliver
    one message to listen.
    """
    for topic_workers in amqp_interface.message_processing_workers.values():
        for worker in topic_workers:
            worker.cancel()
    await asyncio.sleep(0)
    inner_queue = amqp_interface.inner_tasks_queues[topic]
    for index in range(amqp_interface.settings.amqp_prefetch_count - 2):
        inner_queue.put_nowait(f"waiting message {index}")
    delivered = MagicMock(name="delivered message")
    amqp_interface.pika_queues[topic] = MagicMock()
    amqp_interface.pika_queues[topic].iterator.return_value = _QueueIterator([delivered])
    await amqp_interface.listen(topic)
    return delivered


def _cancel_workers(amqp_interface: AMQPInterface):
    for topic_workers in amqp_interface.message_processing_workers.values():
        for worker in topic_workers:
            worker.cancel()


async def _assert_sequential_topic_keeps_one_worker(topic: str):
    amqp_interface = AMQPInterface(get_app_settings())
    await amqp_interface.connect()
    try:
        delivered = await _listen_with_inner_queue_at_threshold(amqp_interface, topic)
        assert len(amqp_interface.message_processing_workers[topic]) == 1
        inner_queue = amqp_interface.inner_tasks_queues[topic]
        assert inner_queue.qsize() == amqp_interface.settings.amqp_prefetch_count - 1
        assert list(inner_queue._queue)[-1] is delivered  # pylint: disable=protected-access
    finally:
        _cancel_workers(amqp_interface)


async def test_projects_topic_gets_no_extra_worker_at_threshold(
        mock_connect):  # pylint: disable=unused-argument
    """
    Given the projects inner queue at the threshold at which parallel topics get an extra worker
    When listen receives a projects message
    Then the projects topic still has one worker and the message is queued after the others
    :param mock_connect:
    :return:
    """
    await _assert_sequential_topic_keeps_one_worker(get_app_settings().amqp_projects_topic)


async def test_structures_topic_gets_no_extra_worker_at_threshold(
        mock_connect):  # pylint: disable=unused-argument
    """
    Given the structures inner queue at the threshold at which parallel topics get an extra worker
    When listen receives a structures message
    Then the structures topic still has one worker and the message is queued after the others
    :param mock_connect:
    :return:
    """
    await _assert_sequential_topic_keeps_one_worker(get_app_settings().amqp_structures_topic)


async def test_parallel_topic_gets_extra_worker_at_threshold(
        mock_connect):  # pylint: disable=unused-argument
    """
    Given the people inner queue at the threshold
    When listen receives a people message
    Then a worker is added to the people topic
    :param mock_connect:
    :return:
    """
    settings = get_app_settings()
    amqp_interface = AMQPInterface(settings)
    await amqp_interface.connect()
    try:
        await _listen_with_inner_queue_at_threshold(amqp_interface, settings.amqp_people_topic)
        assert len(amqp_interface.message_processing_workers[settings.amqp_people_topic]) == \
               settings.amqp_task_parallelism_limit + 1
    finally:
        _cancel_workers(amqp_interface)
