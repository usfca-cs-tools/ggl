"""The host registers an update callback with callbacks.set_callback(); a
settle then delivers one coalesced 'batch' call to it. Guards the register ->
emit contract so it can't silently break (as it did when the callback was
routed through a module-cached builtins reference)."""

import json

import pytest

from ggl import callbacks, circuit, io, logic


@pytest.fixture(autouse=True)
def clear_callback():
    callbacks.set_callback(None)
    callbacks.set_step_enabled(True)
    callbacks.set_read_enabled(True)
    yield
    callbacks.set_callback(None)
    callbacks.set_step_enabled(True)
    callbacks.set_read_enabled(True)


def test_set_step_enabled_false_suppresses_step_events_only():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))
    callbacks.set_step_enabled(False)

    callbacks.start_batch()
    callbacks.emit("step", "wire_1", {"value": "1"})   # suppressed
    callbacks.emit("value", "out_1", "1")              # kept
    callbacks.emit("memory", "ram_1", {"address": 0, "value": "1"})  # kept
    callbacks.flush_batch()

    events = [e for (e, _c, _p) in json.loads(calls[0][2])]
    assert "step" not in events
    assert set(events) == {"value", "memory"}


def test_settle_delivers_one_batch_to_registered_callback():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))

    c = circuit.Circuit()
    a = io.Input(bits=1, label="a")
    a.value = 1
    g = logic.Not(bits=1)
    out = io.Output(bits=1, js_id="out_1")
    c.connect(a, g.input("0"))
    c.connect(g, out)
    c.run()

    assert len(calls) == 1
    event, cid, payload = calls[0]
    assert event == "batch"
    # Value is emitted as a string so >2**53 values survive the JS JSON round-trip exactly.
    assert ["value", "out_1", "0"] in json.loads(payload)


def test_probe_emits_value_like_output_but_is_not_a_circuit_output():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))

    c = circuit.Circuit()
    a = io.Input(bits=1, label="a")
    a.value = 1
    p = io.Probe(bits=1, js_id="probe_1")
    c.connect(a, p)
    c.run()

    assert len(calls) == 1
    event, cid, payload = calls[0]
    assert event == "batch"
    assert ["value", "probe_1", "1"] in json.loads(payload)
    # Unlike Output, a Probe is never registered as one of the circuit's outputs.
    assert p not in c.outputs
    assert c.outputs == []


def test_edge_step_carries_bus_value_and_bits():
    # A wire's 'step' event (keyed by the wire js_id) carries the numeric value and bit
    # width, so the UI can show what a multi-bit bus is propagating on hover (issue #133).
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))

    c = circuit.Circuit()
    a = io.Input(bits=4, label="a")
    a.value = 10  # 0b1010 -> exercises a multi-bit value, not just 0/1
    out = io.Output(bits=4, js_id="out_1")
    c.connect(a, out, js_id="wire_1")
    c.run()

    updates = json.loads(calls[0][2])
    step = next(u for u in updates if u[0] == "step" and u[1] == "wire_1")
    assert step[2]["value"] == "10"  # string-encoded for exact 64-bit round-trip
    assert step[2]["bits"] == 4


def test_no_callback_is_a_noop():
    # With nothing registered, running must not raise.
    c = circuit.Circuit()
    a = io.Input(bits=1)
    a.value = 1
    out = io.Output(bits=1, js_id="out_1")
    c.connect(a, out)
    c.run()


def test_callback_registered_after_import_is_still_seen():
    # Registration happens well after this module (and callbacks) import, which
    # is exactly the ordering that broke when a stale reference was cached.
    seen = []
    callbacks.set_callback(lambda *a: seen.append(a))
    callbacks.start_batch()
    callbacks.emit("value", "x", 1)
    callbacks.flush_batch()
    assert seen and seen[0][0] == "batch"


def test_addressable_construction_emits_no_memory_events():
    # Zero-initializing memory must not emit a 'memory' event per cell. A ROM is read-only
    # and never writes at run time, so those construction emits were pure noise the frontend
    # rejected as "memory update for non-RAM component". Only genuine runtime writes emit.
    from ggl import memory

    events = []
    callbacks.set_callback(lambda event, cid, payload: events.append((event, cid)))
    rom = memory.ROM(js_id="rom_1", address_bits=4, data_bits=19, data=[3, 5, 7])
    ram = memory.RAM(js_id="ram_1", address_bits=4, data_bits=8)

    assert [e for e in events if e[0] == "memory"] == []
    assert rom.memory[:3] == [3, 5, 7]  # ROM data still loaded

    ram.write_address(2, 42)  # a runtime store still emits
    assert ("memory", "ram_1") in events


def test_two_scalar_events_for_one_js_id_both_reach_callback():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))

    callbacks.start_batch()
    callbacks.emit("value", "rom_1", "7")
    callbacks.emit("read", "rom_1", {"address": 3, "sel": 1})
    callbacks.flush_batch()

    updates = json.loads(calls[0][2])
    assert ["value", "rom_1", "7"] in updates
    assert ["read", "rom_1", {"address": 3, "sel": 1}] in updates


def test_scalar_last_write_wins_per_event():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))

    callbacks.start_batch()
    callbacks.emit("read", "rom_1", {"address": 1, "sel": 1})
    callbacks.emit("read", "rom_1", {"address": 2, "sel": 1})
    callbacks.flush_batch()

    reads = [u for u in json.loads(calls[0][2]) if u[0] == "read"]
    assert reads == [["read", "rom_1", {"address": 2, "sel": 1}]]


def test_set_read_enabled_false_suppresses_read_events_only():
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))
    callbacks.set_read_enabled(False)

    callbacks.start_batch()
    callbacks.emit("read", "rom_1", {"address": 0, "sel": 1})  # suppressed
    callbacks.emit("value", "out_1", "1")                      # kept
    callbacks.flush_batch()

    events = [e for (e, _c, _p) in json.loads(calls[0][2])]
    assert events == ["value"]
