"""Phase 10.3 — edge perception buffering."""
import time

from src.perception.emitters.buffered import BufferedEmitter
from src.perception.emitters.callable_emitter import CallableEmitter


def test_forwards_when_link_up():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, link_up=True)
    assert buf.emit({"a": 1}) is True
    assert buf.emit({"a": 2}) is True
    assert len(collected) == 2
    assert buf.pending == 0
    assert buf.stats["forwarded"] == 2


def test_buffers_when_link_down():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, link_up=True)
    buf.set_link(False)
    for i in range(5):
        buf.emit({"a": i})
    assert len(collected) == 0
    assert buf.pending == 5
    assert buf.stats["buffered_total"] == 5


def test_flush_on_link_restore():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, link_up=True)

    buf.set_link(False)
    for i in range(7):
        buf.emit({"a": i})

    buf.set_link(True)   # triggers flush

    assert len(collected) == 7
    assert buf.pending == 0
    # Order preserved
    assert [e["a"] for e in collected] == list(range(7))


def test_observed_at_stamped():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, link_up=True)
    before = time.time()
    buf.emit({"id": "x"})
    after = time.time()
    assert "observed_at" in collected[0]
    assert before <= collected[0]["observed_at"] <= after


def test_capacity_drops_oldest():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, capacity=3, link_up=True)
    buf.set_link(False)
    for i in range(5):
        buf.emit({"a": i})
    assert buf.pending == 3
    assert buf.stats["dropped"] == 2
    buf.set_link(True)
    # The last three should have survived
    assert [e["a"] for e in collected] == [2, 3, 4]


def test_manual_flush():
    collected = []
    inner = CallableEmitter(collected.append)
    buf = BufferedEmitter(inner=inner, link_up=False)
    for i in range(4):
        buf.emit({"a": i})
    delivered = buf.flush()
    assert delivered == 4
    assert len(collected) == 4
    assert buf.pending == 0


def test_flush_with_empty_buffer():
    inner = CallableEmitter(lambda e: None)
    buf = BufferedEmitter(inner=inner, link_up=True)
    assert buf.flush() == 0


def test_stats_shape():
    inner = CallableEmitter(lambda e: None)
    buf = BufferedEmitter(inner=inner, link_up=True)
    s = buf.stats
    for k in ("forwarded", "buffered_total", "dropped", "pending"):
        assert k in s
