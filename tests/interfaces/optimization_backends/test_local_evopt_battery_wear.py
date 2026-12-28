"""
A price on battery wear in the built-in optimizer.

The round trip alone lets the model cycle the battery for a few cents. A cost per kWh
charged has to stop that, and leave alone what is worth the wear: PV stored for a dear
evening, or a wide spread.
"""

import pulp
import pytz
import pytest

from src.config_web.hot_reload import _LOCAL_EVOPT_FIELD_MAP
from src.interfaces.optimization_backends.local_evopt.optimizer import (
    BatteryConfig,
    GridConfig,
    ManagedLoadConfig,
    OptimizationStrategy,
    Optimizer,
    TimeSeriesData,
)
from src.interfaces.optimization_backends.optimization_backend_local_evopt import (
    LocalEVOptBackend,
)

CT = 1e-5  # EUR per Wh in one ct/kWh


def _optimizer(prices_ct, pv_wh=None, wear_ct=0.0, feed_in_ct=None):
    """A 15 kWh battery and a 500 W house over hourly slots."""
    slots = len(prices_ct)
    return Optimizer(
        strategy=OptimizationStrategy(
            charging_strategy="none", discharging_strategy="none"
        ),
        grid=GridConfig(),
        batteries=[
            BatteryConfig(
                s_min=500.0,
                s_max=15000.0,
                s_initial=1000.0,
                c_min=0.0,
                c_max=5000.0,
                d_max=5000.0,
                # Leftover charge valued at the cheapest price ahead, as cheapest_ahead does.
                p_a=min(prices_ct) * CT,
                charge_from_grid=True,
                discharge_to_grid=feed_in_ct is not None,
                p_wear=wear_ct * CT,
            )
        ],
        time_series=TimeSeriesData(
            dt=[3600] * slots,
            gt=[500.0] * slots,
            ft=list(pv_wh or [0.0] * slots),
            p_N=[p * CT for p in prices_ct],
            p_E=[p * CT for p in feed_in_ct or [8.0] * slots],
        ),
        eta_c=0.96,
        eta_d=0.96,
    )


def _charged(*args, **kwargs):
    """Energy the plan charges, in Wh."""
    optimizer = _optimizer(*args, **kwargs)
    assert optimizer.solve()["status"] == "Optimal"
    return sum(pulp.value(var) or 0.0 for var in optimizer.variables["c"][0])


# Beats the round trip (35 / 0.92 = 38.0 ct), but not 4 ct of wear on top.
NARROW = [35.0, 35.0] + [40.0] * 10


def test_without_wear_the_narrow_spread_is_traded():
    assert _charged(NARROW) > 1000.0


def test_wear_stops_trading_a_narrow_spread():
    assert _charged(NARROW, wear_ct=4.0) == pytest.approx(0.0, abs=1.0)


def test_a_wide_spread_still_pays_for_the_wear():
    assert _charged([20.0, 20.0] + [45.0] * 10, wear_ct=4.0) > 1000.0


def test_pv_for_a_dear_evening_is_still_stored():
    """Exporting earns 8 ct; keeping it for 40 ct is worth far more than 4 ct wear."""
    assert _charged([40.0] * 12, pv_wh=[3000.0] * 4 + [0.0] * 8, wear_ct=4.0) > 5000.0


@pytest.mark.parametrize("wear_ct, sells", [(0.0, True), (4.0, False)])
def test_selling_from_the_battery_has_to_pay_for_the_wear_too(wear_ct, sells):
    """Bought at 20 ct, sold at 24: 2 ct after the round trip."""
    prices, feed_in = [20.0] * 2 + [24.5] * 4, [5.0] * 2 + [24.0] * 4
    optimizer = _optimizer(prices, wear_ct=wear_ct, feed_in_ct=feed_in)
    optimizer.solve()
    exported = sum(pulp.value(var) or 0.0 for var in optimizer.variables["e"])
    assert (exported > 1000.0) is sells


def test_surplus_still_goes_to_the_battery_before_the_tank():
    """A PV boost is worth less than the battery - less than what the wear leaves of it."""
    optimizer = _optimizer([30.0] * 4, pv_wh=[2500.0] * 2 + [0.0] * 2, wear_ct=12.0)
    optimizer.batteries[0].charge_from_grid = False
    optimizer.managed_loads = [
        ManagedLoadConfig(
            id="tank",
            demand_wh=0.0,
            value_eur_per_wh=40.0 * CT,
            feasible=None,
            max_power_w=3000.0,
            boost_wh=4000.0,
        )
    ]
    optimizer.solve()
    charged = sum(pulp.value(var) or 0.0 for var in optimizer.variables["c"][0])
    assert charged == pytest.approx(4000.0, abs=10.0), "the whole surplus of 2 x 2 kWh"


def test_the_wear_is_part_of_the_reported_cost():
    """What a managed load costs is the difference of two such figures."""
    optimizer = _optimizer([40.0] * 6, pv_wh=[3000.0] * 2 + [0.0] * 4, wear_ct=4.0)
    optimizer.solve()
    charged = sum(pulp.value(var) or 0.0 for var in optimizer.variables["c"][0])
    with_wear = optimizer.get_clean_objective_value()
    optimizer.batteries[0].p_wear = 0.0
    assert charged > 1000.0
    assert optimizer.get_clean_objective_value() - with_wear == pytest.approx(
        charged * 4.0 * CT
    )


def test_the_backend_passes_it_into_the_battery():
    backend = LocalEVOptBackend(
        time_frame_base=3600,
        time_zone=pytz.timezone("Europe/Berlin"),
        battery_wear_ct_kwh=5.0,
    )
    request = {
        "batteries": [
            {
                "s_max": 15000,
                "s_min": 750,
                "s_initial": 5000,
                "c_max": 6000,
                "d_max": 6000,
                "p_a": 0.0003,
            }
        ],
        "time_series": {
            "dt": [3600] * 4,
            "gt": [500.0] * 4,
            "ft": [0.0] * 4,
            "p_N": [0.0003] * 4,
            "p_E": [0.00008] * 4,
        },
    }
    optimizer = backend._build_optimizer(request, time_limit_s=10)
    assert optimizer.batteries[0].p_wear == pytest.approx(5.0 * CT)
    # Hot reload changes the attribute the next build reads.
    for off in (0.0, None, -3.0):
        backend.battery_wear_ct_kwh = off
        assert (
            backend._build_optimizer(request, time_limit_s=10).batteries[0].p_wear
            == 0.0
        )


def test_the_setting_is_hot_reloadable():
    assert _LOCAL_EVOPT_FIELD_MAP["eos.local_evopt_battery_wear_ct_kwh"] == (
        "battery_wear_ct_kwh",
        float,
    )
