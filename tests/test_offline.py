"""Offline tests of the schedule codec and the XML parsing (no Home Assistant needed)."""

from datetime import UTC, datetime
import importlib.util
from pathlib import Path
import sys
import types

import pytest

PACKAGE_DIR = Path(__file__).parent.parent / "custom_components" / "salus_rt310i"


def _load(name: str):
    package = sys.modules.setdefault("salus_rt310i", types.ModuleType("salus_rt310i"))
    package.__path__ = [str(PACKAGE_DIR)]
    spec = importlib.util.spec_from_file_location(f"salus_rt310i.{name}", PACKAGE_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


schedule = _load("schedule")
const = _load("const")
api = _load("api")

WEEKDAY = "4NA05bE07NB0@:E5CNF0E0@0"
WEEKEND = "6NE58ND0<0D0@ND0CNF0E0@0"


def test_decode_weekday():
    periods = schedule.decode_day(WEEKDAY)
    assert [p.as_dict() for p in periods] == [
        {"time": "04:30", "temperature": 17.0},
        {"time": "05:50", "temperature": 21.0},
        {"time": "07:30", "temperature": 18.0},
        {"time": "16:10", "temperature": 21.5},
        {"time": "19:30", "temperature": 22.0},
        {"time": "21:00", "temperature": 16.0},
    ]


@pytest.mark.parametrize("raw", [WEEKDAY, WEEKEND, "00000000000060E08N>0E0>0"])
def test_round_trip(raw):
    assert schedule.encode_day(schedule.decode_day(raw)) == raw


def test_escaped_xml_is_decoded():
    assert schedule.decode_day(WEEKEND.replace("<", "&lt;")) == schedule.decode_day(WEEKEND)


def test_short_day_is_padded_at_front():
    encoded = schedule.encode_day([schedule.Period(22, 0, 17.0), schedule.Period(6, 30, 21.0)])
    assert len(encoded) == 24
    assert encoded.startswith("0000" * 4)


@pytest.mark.parametrize(
    "periods",
    [
        [],
        [schedule.Period(6, 15, 21.0)],
        [schedule.Period(6, 0, 21.2)],
        [schedule.Period(6, 0, 40.0)],
        [schedule.Period(6, 0, 20.0), schedule.Period(6, 0, 21.0)],
        [schedule.Period(h, 0, 20.0) for h in range(7)],
    ],
)
def test_invalid_days(periods):
    with pytest.raises(schedule.ScheduleError):
        schedule.encode_day(periods)


def test_thermostat_time_kyiv_winter_and_summer():
    winter = schedule.thermostat_now("2", "0", datetime(2026, 12, 7, 10, 0, tzinfo=UTC))
    summer = schedule.thermostat_now("2", "0", datetime(2026, 7, 1, 10, 0, tzinfo=UTC))
    assert (winter.hour, summer.hour) == (12, 13)
    negative = schedule.thermostat_now("255", "1", datetime(2026, 7, 1, 10, 0, tzinfo=UTC))
    assert negative.hour == 9


def test_period_at_and_next_change():
    week = [schedule.decode_day(WEEKDAY)] * 5 + [schedule.decode_day(WEEKEND)] * 2
    monday_early = datetime(2026, 12, 7, 3, 0)  # before the first Monday period
    assert schedule.period_at(week, monday_early).temperature == 16.0  # Sunday 21:00
    assert schedule.period_at(week, datetime(2026, 12, 7, 10, 0)).temperature == 18.0
    start, period = schedule.next_change(week, datetime(2026, 12, 7, 21, 30))
    assert start == datetime(2026, 12, 8, 4, 30) and period.temperature == 17.0


def test_parse_attributes():
    xml = (
        '<ns1:getDeviceAttributesWithValuesResponse xmlns:ns1="http://arrayent.com/zamapi/">'
        "<typeId>386</typeId><presenceInfo>1</presenceInfo>"
        "<attrList><id>1</id><name>A84</name><value>1936</value><updTime>1796633821035</updTime></attrList>"
        "<attrList><name>A05</name><value>6NE58ND0&lt;0D0@ND0CNF0E0@0</value><updTime>5</updTime></attrList>"
        "<attrList><name>A94</name><value></value><updTime>0</updTime></attrList>"
        "</ns1:getDeviceAttributesWithValuesResponse>"
    )
    attrs = api.parse_attributes(api.parse_v1(xml))
    assert attrs["A84"] == api.Attribute("1936", 1796633821035)
    assert attrs["A05"].value == WEEKEND
    assert attrs["A94"] == api.Attribute("", 0)


def test_fault_is_raised_with_code():
    xml = (
        '<ns1:requestFault xmlns:ns1="http://arrayent.com/zamapi/">'
        "<errorCode>106</errorCode><errorMessage>Invalid security token</errorMessage></ns1:requestFault>"
    )
    with pytest.raises(api.SalusError) as err:
        api.parse_v1(xml)
    assert err.value.code == 106


def test_password_hashes():
    assert api.hash_password("password") == "5f4dcc3b5aa765d61d8327deb882cf99"
    assert api.legacy_password_hash("abc123") is None
    assert api.legacy_password_hash("pass!word") == api.hash_password("password")
