import datetime as dt


def today() -> dt.date:
    return dt.date.today()


def now() -> dt.datetime:
    """Naive local timestamp – business days are measured in server-local time."""
    return dt.datetime.now().replace(microsecond=0)


def r2(x) -> float:
    try:
        return round(float(x or 0) + 0.0, 2)
    except (TypeError, ValueError):
        return 0.0


def day_range(start: dt.date, end: dt.date):
    """datetime bounds [start, end+1day) for inclusive date filters."""
    return dt.datetime.combine(start, dt.time.min), dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min)
