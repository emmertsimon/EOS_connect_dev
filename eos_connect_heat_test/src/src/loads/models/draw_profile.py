"""
What a hot water tank loses besides its standing loss: the water people draw.

A tank cools for two reasons that the calibrator's single loss coefficient cannot tell
apart. Heat leaks through the insulation all day, in proportion to how much warmer the
tank is than its room. And hot water is drawn at the tap - a shower in the morning, the
washing-up in the evening - which cools the tank in steps, at much the same hours most
days. Folded into one coefficient, the draws read as a tank losing several times what
its insulation lets through, around the clock: on the heat-test site 5.6 W/(m2 K)
fitted against 0.7 configured. The plan then expected the tank at 41 C by 02:00 when it
would read 49, and planned charges the heat pump's controller never started - and with
the tank and the house sharing one compressor, a planned charge that never comes still
takes the slot from the heating.

So the two are learned apart, in the tank sensor's own kelvin - the scale the heat
pump's controller and the limits are read on:

- the standing loss as a cooling constant (per hour): kelvin lost per hour for every
  kelvin the tank is above its room, from the quiet hours - those cooling no faster
  than one and a half times the typical hour, which leaves the draws out;
- the draws as kelvin per hour of the clock: what each hour loses beyond the standing
  loss on a typical day - the median over the days seen at that hour, recent days
  counting more. Not the mean: a bath on one evening in ten would make every evening
  one, and a plan expecting the tank under its start threshold hours before it is
  holds the compressor for a charge that cannot start yet. Replayed on ten days of the
  heat-test site, the mean put the crossing of 43 C 4-9 h early when it was 12-48 h
  ahead; the median within an hour or two, and late rather than early - a tank that
  cools faster than expected simply starts its charge sooner;
- the heat a kelvin takes, from the charges a heat meter counted - what it really
  takes to lift the sensor by a kelvin, stratification and all.

Hours with the appliance running, and the half hour after a charge while the tank's
layers settle, say nothing about either and are left out. Everything is rebuilt from
the recorded samples on a restart, so nothing here is persisted.
"""

from collections import deque
from datetime import timedelta
import math

# Readings further apart than this leave a gap nothing is known about.
MAX_GAP_MINUTES = 20.0
# After a charge the layers of the tank mix and the sensor falls for a while without any
# water drawn. Measured on the heat-test site, the first half hour runs ahead of the
# standing loss; after that the tank cools at its usual rate.
SETTLE_MINUTES = 30.0
# A reading this far from the last one is the sensor, not the tank.
MAX_STEP_K = 20.0
# How much of an hour has to be observed for the hour to count.
MIN_HOUR_COVERAGE_H = 0.75
# Hours observed before anything is used: two days.
MIN_HOURS = 48
# Quiet hours the standing loss needs.
MIN_QUIET_HOURS = 24
# An hour cooling up to this multiple of the typical hour counts as quiet.
QUIET_MULTIPLE = 1.5
# An hour of the clock needs this many days behind it; until then the average hour
# stands in for it.
MIN_DAYS_PER_HOUR = 3
# What a day ago counts against today, in days of half-life.
HALF_LIFE_DAYS = 7.0
# History kept, in days.
HISTORY_DAYS = 14
# Plausibility of the cooling constant (per hour): a tank of the usual size and
# insulation cools by 0.005-0.01 of its excess over the room each hour.
COOLING_MIN = 0.0
COOLING_MAX = 0.05
# A charge counts for the capacity when it lifted the sensor at least this far.
MIN_CHARGE_RISE_K = 5.0
# Charges whose capacity is used, the most recent ones.
CAPACITY_CHARGES = 10
# And at least this many of them.
MIN_CAPACITY_CHARGES = 2


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _weighted_median(entries):
    """The value with half the weight on either side, of ``(value, weight)`` pairs."""
    ordered = sorted(entry for entry in entries if entry[1] > 0)
    total = sum(weight for _, weight in ordered)
    if total <= 0:
        return 0.0
    running = 0.0
    for value, weight in ordered:
        running += weight
        if running >= total / 2.0:
            return value
    return ordered[-1][0]


class DrawProfile:
    """
    Standing loss and tap draws of one hot water tank, learned from its samples.

    `observe` takes the samples the calibrator gets, in order. `fit` turns them into
    the cooling constant, the draws per hour of the clock and the heat per kelvin, or
    None while too little is known.
    """

    def __init__(self, idle_power_w=50.0):
        self.idle_power_w = float(idle_power_w or 50.0)
        # (middle of the pair, kelvin lost, hours, mean kelvin above the room)
        self._pairs = deque()
        # (end of the charge, heat per kelvin in Wh/K)
        self._charges = deque(maxlen=CAPACITY_CHARGES * 3)
        self._previous = None
        self._last_running = None
        self._charge = None
        self._cache_key = None
        self._cache = None
        self.last_fit = None

    def set_idle_threshold(self, idle_power_w):
        """Re-threshold what counts as running; the pairs already taken stand."""
        value = _number(idle_power_w) or 0.0
        self.idle_power_w = value if value > 0 else 50.0

    # -- ingest ------------------------------------------------------------------

    def observe(self, sample):
        """Take one recorded sample. Returns True when it added to what is known."""
        if not isinstance(sample, dict):
            return False
        moment = sample.get("timestamp")
        medium = _number(sample.get("medium_c"))
        ambient = _number(sample.get("ambient_c"))
        if moment is None or medium is None or ambient is None:
            return False
        power = _number(sample.get("power_w")) or 0.0
        counter = _number(sample.get("heat_counter_kwh"))
        running = power >= self.idle_power_w
        current = (moment, medium, ambient, running, counter)
        previous, self._previous = self._previous, current
        if previous is None:
            if running:
                self._last_running = moment
            return False
        gap_h = (moment - previous[0]).total_seconds() / 3600.0
        if gap_h <= 0:
            self._previous = previous
            return False
        if gap_h * 60.0 > MAX_GAP_MINUTES:
            # Nothing is known about the gap - not even whether a charge ran in it.
            self._last_running = moment if running else None
            self._charge = None
            return False

        self._follow_charge(previous, current)
        if running or previous[3]:
            self._last_running = moment
            return False
        if self._last_running is not None and (
            previous[0] - self._last_running
        ).total_seconds() < SETTLE_MINUTES * 60.0:
            return False
        drop = previous[1] - medium
        if abs(drop) > MAX_STEP_K:
            return False
        above_room = 0.5 * (previous[1] + medium) - 0.5 * (previous[2] + ambient)
        middle = previous[0] + (moment - previous[0]) / 2
        self._pairs.append((middle, drop, gap_h, above_room))
        cutoff = moment - timedelta(days=HISTORY_DAYS)
        while self._pairs and self._pairs[0][0] < cutoff:
            self._pairs.popleft()
        return True

    def _follow_charge(self, previous, current):
        """Track a charge from its last cold reading to its peak, for the capacity."""
        moment, medium, _, running, counter = current
        if running and not previous[3]:
            pending = self._charge
            if pending is not None and pending["ended"] is not None and (
                moment - pending["ended"]
            ).total_seconds() < 15 * 60.0:
                # A pause of a few minutes inside one charge, not a second charge.
                pending["ended"] = None
                pending["peak_c"] = max(pending["peak_c"], medium)
                return
            self._charge = {
                "start_c": previous[1], "start_kwh": previous[4],
                "peak_c": medium, "end_kwh": counter, "ended": None,
            }
            return
        charge = self._charge
        if charge is None:
            return
        if running:
            charge["peak_c"] = max(charge["peak_c"], medium)
            charge["end_kwh"] = counter if counter is not None else charge["end_kwh"]
            return
        if charge["ended"] is None:
            charge["ended"] = moment
            charge["end_kwh"] = counter if counter is not None else charge["end_kwh"]
        # The sensor goes on rising for a few minutes after the compressor stops.
        charge["peak_c"] = max(charge["peak_c"], medium)
        if (moment - charge["ended"]).total_seconds() < 15 * 60.0:
            return
        self._charge = None
        rise = charge["peak_c"] - charge["start_c"]
        start, end = charge["start_kwh"], charge["end_kwh"]
        if rise < MIN_CHARGE_RISE_K or start is None or end is None:
            return
        heat_wh = (end - start) * 1000.0
        if heat_wh <= 0:
            return
        self._charges.append((moment, heat_wh / rise))

    # -- fit ---------------------------------------------------------------------

    def fit(self, tz=None):
        """
        The cooling constant, the draws per hour and the heat per kelvin, or None.

        *tz* is the zone the hours of the clock are counted in; the samples may carry
        any offset. The answer is cached until a new sample arrives.
        """
        newest = self._pairs[-1][0] if self._pairs else None
        key = (newest, len(self._pairs), len(self._charges), str(tz))
        if key == self._cache_key:
            return self._cache
        self._cache_key = key
        self._cache = self._fit(tz)
        if self._cache is not None:
            self.last_fit = self._cache
        return self._cache

    def _fit(self, tz):
        if not self._pairs:
            return None
        newest = self._pairs[-1][0]
        hours = {}
        for middle, drop, gap_h, above in self._pairs:
            local = middle.astimezone(tz) if tz is not None else middle
            key = (local.year, local.month, local.day, local.hour)
            bucket = hours.setdefault(key, [0.0, 0.0, 0.0, middle])
            bucket[0] += drop
            bucket[1] += gap_h
            bucket[2] += above * gap_h
        rows = []
        for key, (drop, covered, above_h, middle) in hours.items():
            if covered < MIN_HOUR_COVERAGE_H:
                continue
            above = above_h / covered
            if above <= 5.0:
                continue
            age_days = max(0.0, (newest - middle).total_seconds() / 86400.0)
            rows.append((key[3], drop / covered, above, age_days))
        if len(rows) < MIN_HOURS:
            return None

        constants = sorted(rate / above for _, rate, above, _ in rows)
        typical = constants[len(constants) // 2]
        quiet = [
            rate / above for _, rate, above, _ in rows
            if 0.0 <= rate / above <= QUIET_MULTIPLE * max(typical, 1e-6)
        ]
        if len(quiet) < MIN_QUIET_HOURS:
            return None
        cooling = min(COOLING_MAX, max(COOLING_MIN, sum(quiet) / len(quiet)))

        by_hour = [[] for _ in range(24)]
        everything = []
        for hour, rate, above, age in rows:
            entry = (max(0.0, rate - cooling * above), 0.5 ** (age / HALF_LIFE_DAYS))
            by_hour[hour].append(entry)
            everything.append(entry)
        typical_excess = _weighted_median(everything)
        draws = [
            _weighted_median(values) if len(values) >= MIN_DAYS_PER_HOUR
            else typical_excess
            for values in by_hour
        ]

        capacities = sorted(value for _, value in list(self._charges)[-CAPACITY_CHARGES:])
        capacity = (
            capacities[len(capacities) // 2]
            if len(capacities) >= MIN_CAPACITY_CHARGES else None
        )
        return {
            "cooling_per_h": cooling,
            "draw_k_per_h": draws,
            "draw_k_per_day": sum(draws),
            "capacity_wh_per_k": capacity,
            "hours": len(rows),
            "quiet_hours": len(quiet),
            "charges": len(capacities),
        }

    def state(self):
        """What the last fit found, for the API and the card."""
        fit = self.last_fit
        if fit is None:
            return {
                "ready": False,
                "hours": len({
                    (m.year, m.month, m.day, m.hour) for m, _, _, _ in self._pairs
                }),
                "needed_hours": MIN_HOURS,
            }
        return {
            "ready": True,
            "cooling_per_h": round(fit["cooling_per_h"], 5),
            "draw_k_per_h": [round(value, 2) for value in fit["draw_k_per_h"]],
            "draw_k_per_day": round(fit["draw_k_per_day"], 1),
            "capacity_wh_per_k": (
                round(fit["capacity_wh_per_k"]) if fit["capacity_wh_per_k"] else None
            ),
            "hours": fit["hours"],
            "quiet_hours": fit["quiet_hours"],
            "charges": fit["charges"],
        }
