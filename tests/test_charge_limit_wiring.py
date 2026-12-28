"""
The control loop hands the charge limit to the inverter on every cycle.

eos_connect.py cannot be imported (it starts the application), so change_control_state is
taken out of its source and run against stand-ins.
"""

import ast
import logging
import pathlib
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.interfaces.base_control import (
    calculate_tgt_dc_charge_power,
    charge_limit_for_mode,
    mode_uses_dc_charge_limit,
)

SOURCE = ast.parse(pathlib.Path("src/eos_connect.py").read_text(encoding="utf-8"))
FUNCTION = next(
    node
    for node in SOURCE.body
    if isinstance(node, ast.FunctionDef) and node.name == "change_control_state"
)


class _Evcc:  # pylint: disable=too-few-public-methods
    """Stands in for the inverter types without a charge limit."""


class _Null:  # pylint: disable=too-few-public-methods
    """Stands in for display-only mode."""


def _cycle(state, *, battery_max=5700, inverter=None, pv_control=False, changed=False):
    """Run one control cycle in *state* and return the inverter it acted on."""
    inverter = MagicMock() if inverter is None else inverter
    base_control = MagicMock()
    base_control.get_current_overall_state_number.return_value = state
    base_control.was_overall_state_changed_recently.return_value = changed
    base_control.get_override_active_and_endtime.return_value = (False, 0)
    base_control.get_needed_ac_charge_power.return_value = 3000
    base_control.get_current_dc_charge_demand.return_value = 1200
    battery = MagicMock()
    battery.get_max_charge_power.return_value = battery_max
    scope = {
        "inverter_interface": inverter,
        "EvccInverter": _Evcc,
        "NullInverter": _Null,
        "base_control": base_control,
        "battery_interface": battery,
        "mqtt_interface": MagicMock(),
        "evcc_interface": MagicMock(),
        "optimization_scheduler": MagicMock(),
        "eos_interface": SimpleNamespace(
            pv_battery_charge_control_enabled=pv_control,
            get_home_appliance_released=lambda: False,
        ),
        "config_manager": SimpleNamespace(
            config={
                "inverter": {"max_grid_charge_rate": 10000, "max_pv_charge_rate": 4000},
                "battery": {"max_charge_power_w": 10000},
            }
        ),
        "appliance_start_clock_hour": lambda: 0,
        "appliance_start_timestamp": lambda: None,
        "load_profile_topics": lambda: {},
        "calculate_tgt_dc_charge_power": calculate_tgt_dc_charge_power,
        "charge_limit_for_mode": charge_limit_for_mode,
        "mode_uses_dc_charge_limit": mode_uses_dc_charge_limit,
        "datetime": datetime,
        "time_zone": None,
        "logger": logging.getLogger("test"),
    }
    module = ast.Module(body=[FUNCTION], type_ignores=[])
    exec(compile(module, "eos_connect.py", "exec"), scope)  # pylint: disable=exec-used
    scope["change_control_state"]()
    return inverter


@pytest.mark.parametrize("changed", [False, True])
def test_the_limit_is_handed_over_whether_or_not_the_mode_changed(changed):
    _cycle(2, changed=changed).set_charge_limit.assert_called_once_with(4000, 10000)


def test_a_battery_that_takes_less_than_the_pv_rate_sets_the_limit():
    _cycle(1, battery_max=500).set_charge_limit.assert_called_once_with(500, 10000)


def test_grid_charging_is_not_cut_by_the_pv_rate():
    _cycle(0).set_charge_limit.assert_called_once_with(5700, 10000)


def test_pv_charge_control_reaches_the_limit():
    _cycle(2, pv_control=True).set_charge_limit.assert_called_once_with(1200, 10000)


def test_there_is_no_limit_before_the_first_plan():
    _cycle(-1).set_charge_limit.assert_not_called()


@pytest.mark.parametrize("inverter", [_Evcc(), _Null()])
def test_evcc_and_display_only_are_left_alone(inverter):
    _cycle(2, inverter=inverter)  # has no set_charge_limit: would raise


def test_the_limit_is_handed_back_before_anything_that_takes_its_time():
    """The scheduler may be in a solve longer than a container is given to stop."""
    shutdown = next(
        node
        for node in SOURCE.body
        if isinstance(node, ast.FunctionDef) and node.name == "_shutdown_all"
    )
    calls = [
        ast.unparse(node.func)
        for node in ast.walk(shutdown)
        if isinstance(node, ast.Call)
    ]
    source = ast.unparse(shutdown)
    assert "inverter_interface.release_charge_limit" in calls
    assert source.index("release_charge_limit()") < source.index(
        "optimization_scheduler.shutdown()"
    )
