"""
The battery's own charging curve, as points the user enters.

A battery does not take its full charge power all the way to 100 %: its management
system tapers it as the cells fill. EOS Connect needs that in two places which have to
agree - the live limit of the slot that is running, and the plan of the slots ahead -
and both read it through ``BatteryInterface.charge_power_limit_w``.

Without points that is a built-in formula. Points describe what no single formula can:
a pack that holds full power to 90 % and then drops hard, or one that is also limited
near empty. They are state of charge against power, interpolated linearly in between.
"""

import re

# Shown in every parse error, so the format is never a guess.
CURVE_FORMAT_HELP = (
    "comma-separated 'SOC:power' points, SOC in %, power in W, kW or % of the maximum "
    "charge power - e.g. '0:6000, 90:6000, 95:3000, 100:800' or "
    "'0:100%, 90:100%, 95:50%, 100:10%'"
)

# No battery charges with less than this at its best, and no point is worth entering below
# the lower one: such figures are percent or kilowatts whose unit was left out.
MIN_PEAK_W = 100.0
MIN_POINT_W = 50.0

# The maximum that percentages are read against where the real one does not matter.
_NOMINAL_MAX_W = 100000.0

_POINT_RE = re.compile(
    r"^(?P<soc>[+-]?\d+(?:[.,]\d+)?)\s*%?\s*:\s*"
    r"(?P<power>[+-]?\d+(?:[.,]\d+)?)\s*(?P<unit>%|w|kw)?$",
    re.IGNORECASE,
)
# '6.000' or '6,000': six thousand to some, six to others.
_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}[.,]\d{3}$")


class ChargingCurveError(ValueError):
    """The text does not describe a usable charging curve."""


def _number(text):
    return float(text.replace(",", "."))


def _split_points(text):
    """
    The points of *text*, without empty ones (a trailing separator).

    Commas separate them - unless a semicolon or a line break appears, which then
    separates instead, so that '92,5:3000; 100:500' can be written with decimal commas.
    """
    separator = r"[;\n]" if re.search(r"[;\n]", text) else ","
    return [part.strip() for part in re.split(separator, text) if part.strip()]


def _parse_point(item, max_charge_power_w):
    """One 'SOC:power' as ``(soc_percent, power_w, unit)``, the unit '' if there is none."""
    match = _POINT_RE.match(item)
    if not match:
        raise ChargingCurveError(
            f"'{item}' is not a point - expected {CURVE_FORMAT_HELP}"
        )
    soc, power = _number(match.group("soc")), _number(match.group("power"))
    unit = (match.group("unit") or "").lower()
    if not 0.0 <= soc <= 100.0:
        raise ChargingCurveError(f"'{item}': SOC must be between 0 and 100 %")
    if power < 0:
        raise ChargingCurveError(f"'{item}': power must not be negative")
    if unit in ("", "w") and _THOUSANDS_RE.match(match.group("power")):
        raise ChargingCurveError(
            f"'{item}': write the power without a thousands separator, e.g. 6000"
        )
    if unit == "" and 0 < power < MIN_POINT_W:
        raise ChargingCurveError(
            f"'{item}': {power:g} W is too little to mean W - give the unit, kW or %"
        )
    if unit == "%":
        if power > 100.0:
            raise ChargingCurveError(f"'{item}': more than 100 % of the maximum")
        power *= max_charge_power_w / 100.0
    elif unit == "kw":
        power *= 1000.0
    return soc, power, unit


def _clip(points, max_w):
    """
    *points* held at *max_w*, with a point added wherever the curve crosses it.

    Capping only the points themselves would bend the line between them: a curve from
    9 kW at 0 % to 3 kW at 100 % on a 6 kW system gives 6 kW up to 50 %, not 4.5 kW.
    """
    clipped = []
    for (s0, p0), (s1, p1) in zip(points, points[1:] + points[-1:]):
        clipped.append((s0, min(p0, max_w)))
        if (p0 - max_w) * (p1 - max_w) < 0:
            clipped.append((s0 + (s1 - s0) * (max_w - p0) / (p1 - p0), max_w))
    return clipped


def parse_curve_points(text, max_charge_power_w):
    """
    Parse the user's points into ``[(soc_percent, power_w), ...]``, sorted by SOC.

    Power is in W (the default), kW, or % of *max_charge_power_w*, and never more than
    that maximum: a curve can only take power away. An empty text is no points, []. Each
    SOC may be given once - a vertical step has no slope a plan could work with, and two
    points half a percent apart describe it as well.

    Raises:
        ChargingCurveError: with a message that names the offending point.
    """
    max_w = float(max_charge_power_w or 0) or _NOMINAL_MAX_W
    points, units = {}, set()
    for item in _split_points(str(text or "")):
        soc, power, unit = _parse_point(item, max_w)
        if soc in points:
            low, high = (soc, soc + 0.5) if soc <= 99.5 else (soc - 0.5, soc)
            raise ChargingCurveError(
                f"SOC {soc:g} % is given twice - for a step, give the two powers half a "
                f"percent apart, e.g. '{low:g}:{points[soc]:.0f}, {high:g}:{power:.0f}'"
            )
        points[soc] = power
        if power > 0:
            units.add(unit)
    if {"", "%"} <= units:
        raise ChargingCurveError(
            "some points are in % and some have no unit - give each its unit"
        )
    if points and max(points.values()) <= MIN_PEAK_W:
        raise ChargingCurveError(
            f"no point allows more than {max(points.values()):g} W - a power without a "
            f"unit is in W, write 6000, 6kW or 100%"
        )
    return _clip(sorted(points.items()), max_w)


def validate_curve_text(text, max_charge_power_w=None):
    """Return '' when *text* parses, otherwise the error message (for the config API)."""
    try:
        parse_curve_points(text, max_charge_power_w)
    except ChargingCurveError as exc:
        return str(exc)
    return ""


def curve_power_at(points, soc_percent):
    """
    Charge power at *soc_percent*, interpolated linearly between the points.

    Before the first point and after the last the curve is held flat, so a single point
    is a constant limit.
    """
    if soc_percent <= points[0][0]:
        return float(points[0][1])
    for (s0, p0), (s1, p1) in zip(points, points[1:]):
        if soc_percent <= s1:
            return float(p0 + (p1 - p0) * (soc_percent - s0) / (s1 - s0))
    return float(points[-1][1])
