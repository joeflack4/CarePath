"""
Kafka, as the hub uses it. The calls block, so async code runs them in a thread.

MemoryKafka has the same calls and keeps everything in this process, for tests without a broker.
"""
import heapq
import threading
import time
from datetime import datetime, timezone
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

TOPICS = {"hl7": "intake.hl7", "eligibility": "intake.eligibility", "claim": "intake.claims"}
PARTITIONS = 3
SCAN = 200  # How far back in each partition the page's look at a topic goes
HELD_BYTES = 5_000_000  # The most of a topic that one look keeps in memory


class Message(NamedTuple):
    partition: int
    offset: int
    at: datetime
    key: str
    value: bytes


class Batch:
    """Messages taken from a topic. `commit` says they're dealt with."""

    def __init__(self, messages: List[Message], commit, close=lambda: None):
        self.messages, self.commit, self.close = messages, commit, close


def _message(found) -> Message:
    _, stamp = found.timestamp()
    at = datetime.fromtimestamp(max(stamp, 0) / 1000, timezone.utc)
    return Message(found.partition(), found.offset(), at, (found.key() or b"").decode("utf-8", "replace"), found.value() or b"")


class Newest:
    """Of the messages shown to it, those whose key starts with `prefix`: the newest, within HELD_BYTES."""

    def __init__(self, prefix: str):
        self.prefix, self.held, self._heap = prefix, 0, []

    def add(self, message: Message) -> None:
        if not message.key.startswith(self.prefix):
            return
        heapq.heappush(self._heap, (message.at, message.offset, message.partition, message))
        self.held += len(message.value)
        while self.held > HELD_BYTES:
            self.held -= len(heapq.heappop(self._heap)[3].value)  # The oldest goes

    def newest(self, limit: int) -> List[Message]:
        return [entry[3] for entry in sorted(self._heap, key=lambda entry: entry[:3], reverse=True)[:limit]]


class Kafka:
    def __init__(self, servers: str):
        self.servers = servers
        self._producer = None
        self._making = threading.Lock()

    def _admin(self):
        from confluent_kafka.admin import AdminClient

        return AdminClient({"bootstrap.servers": self.servers})

    def _consumer(self, group: str, **more):
        from confluent_kafka import Consumer

        return Consumer({"bootstrap.servers": self.servers, "group.id": group, "enable.auto.commit": False, "auto.offset.reset": "earliest", **more})

    def ready(self) -> bool:
        try:
            self._admin().list_topics(timeout=2)
            return True
        except Exception:
            return False

    def ensure_topics(self) -> None:
        from confluent_kafka import KafkaError, KafkaException
        from confluent_kafka.admin import NewTopic

        admin = self._admin()
        there = admin.list_topics(timeout=5).topics
        missing = [NewTopic(name, PARTITIONS, 1) for name in TOPICS.values() if name not in there]
        for future in (admin.create_topics(missing) if missing else {}).values():
            try:
                future.result(10)
            except KafkaException as error:
                if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                    raise

    def publish(self, topic: str, messages: Sequence[Tuple[str, bytes]]) -> List[Optional[Tuple[int, int]]]:
        """Where each message went, or None for one that Kafka didn't confirm."""
        from confluent_kafka import Producer

        with self._making:
            if not self._producer:
                self._producer = Producer({"bootstrap.servers": self.servers, "acks": "all", "enable.idempotence": True,
                                           "message.timeout.ms": 5000})
        places: List[Optional[Tuple[int, int]]] = [None] * len(messages)

        def delivered(place: int):
            def report(error, message):
                if not error:
                    places[place] = (message.partition(), message.offset())
            return report

        for place, (key, value) in enumerate(messages):
            try:
                self._producer.produce(topic, value=value, key=key.encode(), on_delivery=delivered(place))
            except BufferError:
                break  # The rest is published later
        self._producer.flush(7)
        return places

    def _partitions(self, consumer, topic: str) -> List[int]:
        return sorted(consumer.list_topics(topic, timeout=10).topics[topic].partitions)

    def _committed(self, consumer, topic: str, patience: float):
        """Where the group is in each partition. A broker that has just started needs a moment before it can say."""
        from confluent_kafka import KafkaError, KafkaException, TopicPartition

        wanted = [TopicPartition(topic, p) for p in self._partitions(consumer, topic)]
        until = time.monotonic() + patience
        while True:
            try:
                return consumer.committed(wanted, timeout=patience)
            except KafkaException as error:
                passing = (KafkaError.NOT_COORDINATOR, KafkaError.COORDINATOR_LOAD_IN_PROGRESS, KafkaError.COORDINATOR_NOT_AVAILABLE)
                if error.args[0].code() not in passing or time.monotonic() > until:
                    raise
                time.sleep(0.5)

    def _read(self, consumer, limit: int, idle: float, ends: Optional[Dict[int, int]] = None, keep=None) -> None:
        """Poll, giving each message to `keep`, until there are `limit`, the ends are reached, or nothing comes for `idle` seconds."""
        from confluent_kafka import KafkaError, KafkaException

        seen, last = 0, time.monotonic()
        while seen < limit and time.monotonic() - last < idle and (ends is None or ends):
            message = consumer.poll(0.2)
            if message is None:
                continue
            if message.error():
                if message.error().code() == KafkaError._PARTITION_EOF:
                    continue
                raise KafkaException(message.error())
            last, seen = time.monotonic(), seen + 1
            keep(_message(message))
            if ends and message.offset() + 1 >= ends.get(message.partition(), 0):
                ends.pop(message.partition(), None)

    def take(self, topic: str, group: str, limit: int = 500, idle: float = 3.0) -> Batch:
        """
        What's waiting in a topic for this group. The partitions are assigned here rather than by the group,
        so there's no wait for the group to form. Two readers at once would read the same, which the steps allow.
        """
        from confluent_kafka import OFFSET_BEGINNING, TopicPartition

        consumer = self._consumer(group)
        try:
            kept = self._committed(consumer, topic, 30)
            consumer.assign([TopicPartition(topic, t.partition, t.offset if t.offset >= 0 else OFFSET_BEGINNING) for t in kept])
            messages: List[Message] = []
            self._read(consumer, limit, idle, keep=messages.append)
        except Exception:
            consumer.close()
            raise

        def commit() -> None:
            ends = {m.partition: m.offset + 1 for m in messages}  # In order within a partition
            if ends:
                consumer.commit(offsets=[TopicPartition(topic, p, o) for p, o in ends.items()], asynchronous=False)

        return Batch(messages, commit, consumer.close)

    def newest(self, topic: str, limit: int, prefix: str) -> List[Message]:
        """The newest messages whose key starts with `prefix`."""
        from confluent_kafka import TopicPartition

        consumer = self._consumer("hub-look", **{"queued.max.messages.kbytes": HELD_BYTES // 1000})
        try:
            starts, ends = [], {}
            for p in self._partitions(consumer, topic):
                low, high = consumer.get_watermark_offsets(TopicPartition(topic, p), timeout=5)
                if high > low:
                    starts.append(TopicPartition(topic, p, max(low, high - SCAN)))
                    ends[p] = high
            if not starts:
                return []
            consumer.assign(starts)
            mine = Newest(prefix)
            self._read(consumer, SCAN * PARTITIONS, 2.0, ends, keep=mine.add)
        finally:
            consumer.close()
        return mine.newest(limit)

    def size(self, topic: str, group: str) -> Tuple[int, int]:
        """How many messages the topic holds, and how many the group hasn't dealt with."""
        from confluent_kafka import TopicPartition

        consumer = self._consumer(group)
        try:
            messages = waiting = 0
            for kept in self._committed(consumer, topic, 5):
                low, high = consumer.get_watermark_offsets(TopicPartition(topic, kept.partition), timeout=5)
                messages += high - low
                waiting += high - max(kept.offset, low)
            return messages, waiting
        finally:
            consumer.close()


class MemoryKafka:
    """Everything in this process. Set `up` to False to play a broker that can't be reached."""

    def __init__(self):
        self.topics: Dict[str, List[List[Message]]] = {}
        self.committed: Dict[Tuple[str, str, int], int] = {}
        self.up = True

    def _topic(self, name: str) -> List[List[Message]]:
        if not self.up:
            raise ConnectionError("Kafka can't be reached")
        return self.topics.setdefault(name, [[] for _ in range(PARTITIONS)])

    def ready(self) -> bool:
        return self.up

    def ensure_topics(self) -> None:
        for name in TOPICS.values():
            self._topic(name)

    def publish(self, topic: str, messages: Sequence[Tuple[str, bytes]]) -> List[Optional[Tuple[int, int]]]:
        if not self.up:
            return [None] * len(messages)
        places = []
        for key, value in messages:
            partition = sum(key.encode()) % PARTITIONS
            log = self._topic(topic)[partition]
            log.append(Message(partition, len(log), datetime.now(timezone.utc), key, value))
            places.append((partition, len(log) - 1))
        return places

    def take(self, topic: str, group: str, limit: int = 500, idle: float = 3.0) -> Batch:
        found = [m for p, log in enumerate(self._topic(topic)) for m in log[self.committed.get((topic, group, p), 0):]][:limit]

        def commit() -> None:
            for message in found:
                self.committed[(topic, group, message.partition)] = message.offset + 1

        return Batch(found, commit)

    def newest(self, topic: str, limit: int, prefix: str) -> List[Message]:
        found = [m for log in self._topic(topic) for m in log if m.key.startswith(prefix)]
        return sorted(found, key=lambda m: (m.at, m.offset), reverse=True)[:limit]

    def size(self, topic: str, group: str) -> Tuple[int, int]:
        logs = self._topic(topic)
        total = sum(len(log) for log in logs)
        return total, total - sum(self.committed.get((topic, group, p), 0) for p in range(PARTITIONS))
