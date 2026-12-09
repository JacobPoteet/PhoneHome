"""The behavior settings schema: what saves, what is refused, and that it matches the agent."""

from __future__ import annotations

import dataclasses

import pytest

from phonehome_server.behavior_schema import (
    BUILTIN_SOUNDS,
    RANDOM_RING,
    RECORDING,
    RINGER,
    SCHEDULED_RING_KEYS,
    SOUNDS,
    validate,
)


def refused(data: dict, sound_ids: set[str] | None = None) -> str:
    with pytest.raises(ValueError) as exc:
        validate(data, sound_ids or set())
    return str(exc.value)


def full_document() -> dict:
    """Every setting the agent reads, set to a valid value."""
    return {
        "recording": {"max_duration_s": 240, "warning_before_end_s": 30, "min_duration_s": 2,
                      "min_voiced_s": 0.5, "silence_threshold_dbfs": -50, "pickup_settle_ms": 300,
                      "hangup_tone_timeout_s": 60},
        "sounds": {"beep": "builtin:beep", "warning": "builtin:warning", "time_up": "builtin:time_up",
                   "hangup": "builtin:hangup", "memory_intro": "builtin:chime", "reply_intro": "bell"},
        "ringer": {
            "enabled": True, "sound": "builtin:ring_bell", "volume_db": -12, "low_switch_offset_db": -10,
            "ring_timeout_s": 30, "answer_modes": {"memory": 0.7, "prompt": 0.3}, "record_after_memory": False,
            "random": {"enabled": True, "per_week": 2, "window_start": "10:00", "window_end": "20:30",
                       "weekdays": [0, 2, 4], "min_gap_hours": 24},
            "scheduled": [{"id": "nye", "at": "2026-12-31T23:59", "mode": "memory"},
                          {"id": "bday", "yearly": "02-29 09:00"}],
        },
        "assets": {"bell": {"filename": "bell.flac"}},
    }


def test_a_full_valid_document_passes():
    validate(full_document(), {"bell"})


def test_an_empty_document_passes():
    validate({}, set())


def test_a_misspelled_section_is_named_with_a_suggestion():
    message = refused({"recordng": {"max_duration_s": 60}})
    assert '"recordng" isn\'t a setting' in message
    assert 'did you mean "recording"?' in message


def test_a_misspelled_key_is_named_with_a_suggestion():
    message = refused({"recording": {"max_duraton_s": 60}})
    assert '"recording.max_duraton_s" isn\'t a setting; did you mean "recording.max_duration_s"?' in message


def test_a_number_typed_as_a_string_is_refused():
    assert refused({"recording": {"max_duration_s": "60"}}) == '"recording.max_duration_s" must be a number, not "60"'


def test_true_is_not_a_number():
    assert "must be a number" in refused({"ringer": {"volume_db": True}})


@pytest.mark.parametrize("seconds", [0, 0.5, 1801, -5])
def test_a_recording_limit_out_of_range_is_refused(seconds):
    assert "between 1 and 1800" in refused({"recording": {"max_duration_s": seconds}})


def test_a_whole_number_setting_refuses_a_fraction():
    assert "whole number" in refused({"recording": {"pickup_settle_ms": 20.5}})


def test_every_problem_is_reported_at_once():
    message = refused({"recordng": {}, "ringer": {"enabled": "yes", "random": {"per_week": -1}}})
    assert "recordng" in message and "ringer.enabled" in message and "ringer.random.per_week" in message


@pytest.mark.parametrize("value", ["9:00", "24:00", "10:60", "noon", 1000])
def test_a_ring_window_must_be_hh_mm(value):
    assert "HH:MM" in refused({"ringer": {"random": {"window_start": value}}})


@pytest.mark.parametrize("value", [[7], [-1], "0,1", [1.0]])
def test_weekdays_are_whole_numbers_from_0_to_6(value):
    assert "weekdays" in refused({"ringer": {"random": {"weekdays": value}}})


def test_answer_mode_weights_are_known_and_not_negative():
    assert 'did you mean "ringer.answer_modes.memory"?' in refused({"ringer": {"answer_modes": {"memroy": 1}}})
    assert "0 or more" in refused({"ringer": {"answer_modes": {"prompt": -1}}})


@pytest.mark.parametrize("ring, problem", [
    ({"at": "2026-12-31T23:59"}, '.id" is required'),
    ({"id": "x"}, "exactly one of"),
    ({"id": "x", "at": "2026-12-31T23:59", "yearly": "12-31 23:59"}, "exactly one of"),
    ({"id": "x", "at": "2026-02-30T10:00"}, "YYYY-MM-DDTHH:MM"),
    ({"id": "x", "at": "2026-12-31 23:59"}, "YYYY-MM-DDTHH:MM"),
    ({"id": "x", "yearly": "13-01 10:00"}, "MM-DD HH:MM"),
    ({"id": "x", "yearly": "12-31"}, "MM-DD HH:MM"),
    ({"id": "x", "yearly": "12-31 10:00", "mode": "always"}, "one of auto, memory, prompt"),
    ({"id": "x", "yearly": "12-31 10:00", "when": "now"}, "isn't a setting"),
])
def test_scheduled_rings_are_checked(ring, problem):
    assert problem in refused({"ringer": {"scheduled": [ring]}})


def test_sounds_name_a_builtin_or_a_known_asset():
    assert "isn't a built-in sound" in refused({"sounds": {"beep": "builtin:boop"}})
    assert "neither a builtin" in refused({"ringer": {"sound": "bell"}})
    validate({"ringer": {"sound": "bell"}}, {"bell"})


def test_a_section_must_be_an_object():
    assert refused({"recording": 60}) == '"recording" must be an object'


# The server keeps its own copy of the agent's schema, since the Docker image
# does not install the agent. These fail when the two drift apart.
behavior = pytest.importorskip("phonehome_agent.behavior")


def names(cls) -> set[str]:
    return {f.name for f in dataclasses.fields(cls)}


@pytest.mark.parametrize("schema, cls", [
    (RECORDING, behavior.RecordingSettings),
    (SOUNDS, behavior.Sounds),
    (RINGER, behavior.RingerSettings),
    (RANDOM_RING, behavior.RandomRing),
    ({k: None for k in SCHEDULED_RING_KEYS}, behavior.ScheduledRing),
], ids=lambda x: getattr(x, "__name__", ""))
def test_the_schema_has_every_agent_setting(schema, cls):
    assert set(schema) == names(cls)


def test_the_builtin_sounds_match_the_agents():
    tones = pytest.importorskip("phonehome_agent.audio.tones")
    assert BUILTIN_SOUNDS == set(tones.BUILTIN)


def test_the_agents_defaults_pass():
    defaults = behavior.Behavior().to_dict()
    validate({k: defaults[k] for k in ("recording", "sounds", "ringer")}, set())


def test_a_valid_document_reads_back_in_the_agent():
    doc = full_document()
    read = behavior.Behavior.from_dict(doc)
    assert read.recording.max_duration_s == 240
    assert read.ringer.random.weekdays == [0, 2, 4]
    assert read.ringer.scheduled[1].yearly == "02-29 09:00"
    assert read.sounds.reply_intro == "bell"
