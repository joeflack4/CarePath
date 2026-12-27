"""
What watches a topic for a DAG, in the triggerer: the Kafka provider's shared stream trigger, with one consumer that stays.
It commits an offset only after the event it made is in Airflow's database, so a restart loses nothing.

Not common.messaging's MessageQueueTrigger: that one ends after each message and is started again, about once in ten
seconds here, so a file of 200 records would have kept its DAG starting empty runs for half an hour.
"""
from airflow.providers.apache.kafka.triggers.shared_stream import KafkaSharedStreamTrigger
from airflow.triggers.base import TriggerEvent


class TopicTrigger(KafkaSharedStreamTrigger):
    def serialize(self):
        _, arguments = super().serialize()
        return f"{type(self).__module__}.{type(self).__qualname__}", arguments

    async def filter_shared_stream(self, shared_stream):
        """One event for each message. It says nothing of what the message holds: Airflow keeps its events."""
        async for _ in shared_stream:
            yield TriggerEvent("new")
