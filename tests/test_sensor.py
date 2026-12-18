"""Energy availability through Home Assistant's sensor platform."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.solarbridge.const import CONF_POLL_INTERVAL, CONF_PROFILE, CONF_UNIT_ID, DOMAIN


@pytest.fixture
async def inverter(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="SolarBridge",
        data={
            CONF_HOST: "deye.home",
            CONF_PORT: 502,
            CONF_UNIT_ID: 1,
            CONF_PROFILE: "deye_sg05lp1_eu_sm2_p.yaml",
            CONF_POLL_INTERVAL: 10,
        },
    )
    entry.add_to_hass(hass)
    unit = SimpleNamespace(
        disconnect=AsyncMock(),
        read_holding_registers=AsyncMock(side_effect=lambda start, count: [0] * count),
    )
    registry = er.async_get(hass)

    def state(key):
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        return hass.states.get(entity_id).state

    with patch("homeassistant.components.modbus.async_get_unit", return_value=unit):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield hass.data[DOMAIN][entry.entry_id]["coordinator"], state
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("daily", "lifetime", "faulty_pv", "cycles"),
    [
        pytest.param(
            (3.5, 2.8, 14.1, 0, 16.9, 3.9), (501.8, 450.6, 841.1, 0.2, 1693.9, 1012), (3.9, 1012), 1, id="oct-24"
        ),
        pytest.param(
            (3.4, 3.2, 4.5, 0, 8.2, 4.5), (751, 673.9, 1376.9, 0.2, 2483.7, 1335.7), (3.7, 1335), 2, id="dec-03"
        ),
    ],
)
async def test_reconnect_hides_energy_until_recovery(inverter, daily, lifetime, faulty_pv, cycles):
    coordinator, state = inverter
    meters = ("battery_charge", "battery_discharge", "grid_bought", "grid_sold", "load_consumption", "production")
    good = {
        f"{period}_{meter}": value
        for period, values in (("daily", daily), ("total", lifetime))
        for meter, value in zip(meters, values, strict=True)
    }
    bad = dict.fromkeys(good, 0.0)
    bad["daily_production"], bad["total_production"] = faulty_pv

    coordinator.async_set_updated_data(good)
    assert {key: float(state(key)) for key in good} == good
    for _ in range(cycles):
        coordinator.async_set_updated_data({**bad, "grid_power": 123})
        assert {state(key) for key in good} == {"unavailable"}
        assert float(state("grid_power")) == 123
        coordinator.async_set_updated_data(good)
        assert {key: float(state(key)) for key in good} == good

    midnight = {key: 0 if key.startswith("daily_") else value for key, value in good.items()}
    coordinator.async_set_updated_data(midnight)
    assert {key: float(state(key)) for key in midnight} == midnight


async def test_only_four_explicit_lifetime_zeros_hide_energy(inverter):
    coordinator, state = inverter
    assert state("daily_production") == "unavailable"  # All registers zero at startup.
    counters = ("total_load_consumption", "total_grid_bought", "total_battery_charge", "total_battery_discharge")
    zeros = dict.fromkeys(counters, 0)
    idle = {"daily_production": 0, "pv1_power": 0, "battery_power": 0}
    for key in counters:
        sample = zeros.copy()
        del sample[key]
        for partial in (sample, {**zeros, key: 1}):
            coordinator.async_set_updated_data({**partial, **idle})
            for sensor in idle:
                assert float(state(sensor)) == 0
