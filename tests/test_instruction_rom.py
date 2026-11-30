"""InstructionROM (chipsROM) reports each change of the fetched (address, sel) as one
'read' event, so the front end can highlight the instruction being fetched."""

import json

import pytest

from ggl import callbacks, circuit, io, memory, view


@pytest.fixture(autouse=True)
def clear_callback():
    callbacks.set_callback(None)
    callbacks.set_read_enabled(True)
    yield
    callbacks.set_callback(None)
    callbacks.set_read_enabled(True)


def _build(rom_cls=memory.InstructionROM, sel=1):
    calls = []
    callbacks.set_callback(lambda event, cid, payload: calls.append((event, cid, payload)))
    c = circuit.Circuit()
    a = io.Input(bits=2, label="A")
    a.value = 0
    s = io.Input(bits=1, label="sel")
    s.value = sel
    rom = rom_cls(js_id="irom_1", address_bits=2, data_bits=32, data=[0x13, 0x93, 0x113, 0x193])
    out = io.Output(bits=32, js_id="out_1")
    c.connect(a, rom.input("A"))
    c.connect(s, rom.input("sel"))
    c.connect(rom, out)
    c.run()
    return c, a, s, out, calls


def _reads(calls):
    # Changing an Input re-settles the circuit on its own; collect read events from every call.
    found = []
    for event, cid, payload in calls:
        updates = json.loads(payload) if event == "batch" else [[event, cid, payload]]
        found += [p for (ev, jid, p) in updates if ev == "read" and jid == "irom_1"]
    return found


def test_first_settle_emits_read_even_at_address_zero_sel_zero():
    _c, _a, _s, _o, calls = _build(sel=0)
    assert _reads(calls) == [{"address": 0, "sel": 0}]


def test_settle_without_change_emits_nothing():
    c, _a, _s, _o, calls = _build()
    calls.clear()
    c.settle()
    assert _reads(calls) == []


def test_address_change_emits_exactly_one_read():
    _c, a, _s, _o, calls = _build()
    calls.clear()
    a.value = 2
    assert _reads(calls) == [{"address": 2, "sel": 1}]


def test_sel_only_change_emits_read():
    _c, _a, s, _o, calls = _build()
    calls.clear()
    s.value = 0
    assert _reads(calls) == [{"address": 0, "sel": 0}]


def test_output_unchanged_from_rom():
    _c, a, s, out, _calls = _build()
    a.value = 1
    assert out.value == 0x93
    s.value = 0
    assert out.value == 0


def test_plain_rom_emits_no_read():
    _c, _a, _s, _o, calls = _build(rom_cls=memory.ROM)
    assert _reads(calls) == []


def test_read_disabled_emits_nothing():
    callbacks.set_read_enabled(False)
    _c, _a, _s, _o, calls = _build()
    assert _reads(calls) == []


def test_view_builds_instruction_rom_for_chips_rom_only():
    chips = {"id": "c1", "type": "chipsROM",
             "props": {"label": "IMEM", "addressBits": 2, "words": [0x13]}}
    rom = {"id": "r1", "type": "rom",
           "props": {"label": "ROM", "addressBits": 2, "dataBits": 8, "data": [1]}}
    assert view.parse_component(chips).expression().startswith("memory.InstructionROM(")
    assert view.parse_component(rom).expression().startswith("memory.ROM(")
