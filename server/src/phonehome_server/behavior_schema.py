"""The behavior settings document's schema, checked before the server saves it.

The agent ignores keys it does not know, so an older phone keeps working with
a newer server. That also means a typo such as "recordng", or a number typed
as a string, used to save without complaint while the phone kept its
defaults. ``validate`` refuses both, and names the key.

The sections and keys mirror the agent's dataclasses in
``phonehome_agent/behavior.py``, and the built-in sounds mirror
``phonehome_agent/audio/tones.py``. The server cannot import the agent (the
Docker image installs only the server), so ``tests/test_behavior_schema.py``
compares the two whenever the agent is installed, as it is in CI. A setting
added to the agent without one here fails that test.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

BUILTIN_SOUNDS = frozenset({
    "chime", "beep", "warning", "time_up", "hangup",
    "ring_electronic", "ring_bell", "dial_tone", "test_tone",
})

ANSWER_MODES = ("memory", "prompt")
RING_MODES = ("auto", "memory", "prompt")

_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_YEARLY = re.compile(r"^(\d\d)-(\d\d) (([01]\d|2[0-3]):[0-5]\d)$")
_AT = re.compile(r"^\d{4}-\d\d-\d\dT([01]\d|2[0-3]):[0-5]\d$")


@dataclass(frozen=True)
class Number:
    low: float
    high: float
    integer: bool = False


@dataclass(frozen=True)
class Flag:
    pass


@dataclass(frozen=True)
class Sound:
    pass


@dataclass(frozen=True)
class Clock:
    """A local time of day, "HH:MM"."""


@dataclass(frozen=True)
class Weekdays:
    """A list of weekday numbers, 0 = Monday."""


@dataclass(frozen=True)
class Weights:
    keys: tuple[str, ...]


@dataclass(frozen=True)
class Scheduled:
    """The list of one-shot and yearly rings."""


Field = Any  # one of the classes above, or a dict for a nested section

RECORDING: dict[str, Field] = {
    "max_duration_s": Number(1, 1800),
    "warning_before_end_s": Number(0, 600),
    "min_duration_s": Number(0, 60),
    "min_voiced_s": Number(0, 60),
    "silence_threshold_dbfs": Number(-120, 0),
    "pickup_settle_ms": Number(0, 5000, integer=True),
    "hangup_tone_timeout_s": Number(0, 600),
}

SOUNDS: dict[str, Field] = {
    name: Sound() for name in ("beep", "warning", "time_up", "hangup", "memory_intro", "reply_intro")
}

RANDOM_RING: dict[str, Field] = {
    "enabled": Flag(),
    "per_week": Number(0, 100),
    "window_start": Clock(),
    "window_end": Clock(),
    "weekdays": Weekdays(),
    "min_gap_hours": Number(0, 24 * 365),
}

SCHEDULED_RING_KEYS = ("id", "at", "yearly", "mode")

RINGER: dict[str, Field] = {
    "enabled": Flag(),
    "sound": Sound(),
    "volume_db": Number(-60, 12),
    "low_switch_offset_db": Number(-60, 0),
    "ring_timeout_s": Number(0, 600),
    "answer_modes": Weights(ANSWER_MODES),
    "record_after_memory": Flag(),
    "random": RANDOM_RING,
    "scheduled": Scheduled(),
}

# "assets" is checked by BehaviorConfig.save, which also finds the files.
# "greetings" and "prompts" are managed on the Greetings page and refused there.
SECTIONS: dict[str, dict[str, Field]] = {
    "recording": RECORDING,
    "sounds": SOUNDS,
    "ringer": RINGER,
}
TOP_LEVEL = (*SECTIONS, "assets")


def validate(data: dict, sound_ids: set[str]) -> None:
    """Raise ValueError naming every bad key in a behavior settings document.

    ``sound_ids`` holds the asset and clip ids a sound setting may name,
    besides the built-in ``builtin:*`` sounds.
    """
    errors: list[str] = []
    for key, value in data.items():
        if key == "assets":
            continue
        if key not in SECTIONS:
            errors.append(_unknown(key, TOP_LEVEL))
            continue
        _section(key, value, SECTIONS[key], sound_ids, errors)
    if errors:
        raise ValueError("; ".join(errors))


def _unknown(key: str, known: tuple[str, ...] | list[str]) -> str:
    message = f'"{key}" isn\'t a setting'
    close = difflib.get_close_matches(key, list(known), n=1, cutoff=0.6)
    return message + (f'; did you mean "{close[0]}"?' if close else "")


def _section(path: str, value: Any, schema: dict[str, Field], sound_ids: set[str], errors: list[str]) -> None:
    if not isinstance(value, dict):
        errors.append(f'"{path}" must be an object')
        return
    for key, item in value.items():
        where = f"{path}.{key}"
        if key not in schema:
            errors.append(_unknown(where, [f"{path}.{k}" for k in schema]))
            continue
        _field(where, item, schema[key], sound_ids, errors)


def _field(where: str, value: Any, kind: Field, sound_ids: set[str], errors: list[str]) -> None:
    if isinstance(kind, dict):
        _section(where, value, kind, sound_ids, errors)
        return
    check: Callable[[str, Any, Any, set[str]], str | None] = _CHECKS[type(kind)]
    problem = check(where, value, kind, sound_ids)
    if problem:
        errors.append(problem)


def _number(where: str, value: Any, kind: Number, _: set[str]) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f'"{where}" must be a number, not {_shown(value)}'
    if kind.integer and not float(value).is_integer():
        return f'"{where}" must be a whole number'
    if not kind.low <= value <= kind.high:
        return f'"{where}" must be between {_num(kind.low)} and {_num(kind.high)}, not {_num(value)}'
    return None


def _flag(where: str, value: Any, _kind: Flag, _ids: set[str]) -> str | None:
    return None if isinstance(value, bool) else f'"{where}" must be true or false, not {_shown(value)}'


def _sound(where: str, value: Any, _kind: Sound, sound_ids: set[str]) -> str | None:
    if not isinstance(value, str):
        return f'"{where}" must name a sound, not {_shown(value)}'
    if value.startswith("builtin:"):
        if value.removeprefix("builtin:") in BUILTIN_SOUNDS:
            return None
        names = ", ".join(sorted(BUILTIN_SOUNDS))
        return f'"{where}": "{value}" isn\'t a built-in sound ({names})'
    if value in sound_ids:
        return None
    return f'"{where}": "{value}" is neither a builtin:* sound nor an asset or clip id'


def _clock(where: str, value: Any, _kind: Clock, _ids: set[str]) -> str | None:
    if isinstance(value, str) and _HM.match(value):
        return None
    return f'"{where}" must be a time as HH:MM, not {_shown(value)}'


def _weekdays(where: str, value: Any, _kind: Weekdays, _ids: set[str]) -> str | None:
    if isinstance(value, list) and all(type(d) is int and 0 <= d <= 6 for d in value):
        return None
    return f'"{where}" must be a list of weekdays from 0 (Monday) to 6 (Sunday)'


def _weights(where: str, value: Any, kind: Weights, _ids: set[str]) -> str | None:
    if not isinstance(value, dict):
        return f'"{where}" must be an object of weights'
    for key, weight in value.items():
        if key not in kind.keys:
            return _unknown(f"{where}.{key}", [f"{where}.{k}" for k in kind.keys])
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight < 0:
            return f'"{where}.{key}" must be a number of 0 or more, not {_shown(weight)}'
    return None


def _scheduled(where: str, value: Any, _kind: Scheduled, _ids: set[str]) -> str | None:
    if not isinstance(value, list):
        return f'"{where}" must be a list'
    for i, ring in enumerate(value):
        at = f"{where}[{i}]"
        if not isinstance(ring, dict):
            return f'"{at}" must be an object'
        for key in ring:
            if key not in SCHEDULED_RING_KEYS:
                return _unknown(f"{at}.{key}", [f"{at}.{k}" for k in SCHEDULED_RING_KEYS])
        if not isinstance(ring.get("id"), str) or not ring["id"]:
            return f'"{at}.id" is required'
        when = [k for k in ("at", "yearly") if ring.get(k) is not None]
        if len(when) != 1:
            return f'"{at}" needs exactly one of "at" (YYYY-MM-DDTHH:MM) or "yearly" (MM-DD HH:MM)'
        if when == ["at"] and not _valid_at(ring["at"]):
            return f'"{at}.at" must be a local time as YYYY-MM-DDTHH:MM, not {_shown(ring["at"])}'
        if when == ["yearly"] and not _valid_yearly(ring["yearly"]):
            return f'"{at}.yearly" must be MM-DD HH:MM, not {_shown(ring["yearly"])}'
        if ring.get("mode", "auto") not in RING_MODES:
            return f'"{at}.mode" must be one of {", ".join(RING_MODES)}, not {_shown(ring["mode"])}'
    return None


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not _AT.match(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid_yearly(value: Any) -> bool:
    match = _YEARLY.match(value) if isinstance(value, str) else None
    if not match:
        return False
    try:
        datetime(2024, int(match[1]), int(match[2]))  # a leap year, so 02-29 is allowed
    except ValueError:
        return False
    return True


def _shown(value: Any) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return type(value).__name__ if isinstance(value, (dict, list)) else str(value)


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


_CHECKS: dict[type, Callable[[str, Any, Any, set[str]], str | None]] = {
    Number: _number,
    Flag: _flag,
    Sound: _sound,
    Clock: _clock,
    Weekdays: _weekdays,
    Weights: _weights,
    Scheduled: _scheduled,
}
