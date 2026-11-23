"""Times of day as BrewScribe shows them to people, following CraftBeerPi's clock setting, CLOCK_FORMAT.

Only the times people read follow it: saved data, the API's stamps, the download's data files and durations never do.
The page has the same two rules, readClockFormat and clockText in web/math.js, and a test runs both on the same moments.
The setting is read as CraftBeerPi reads it. The 24-hour form and the AM and PM words whatever the host's language are
BrewScribe's own choices, kept here and in web/math.js so they're easy to change.
"""

TWELVE_HOUR = "12-hour"
TWENTY_FOUR_HOUR = "24-hour"
# With no clock setting, as on a CraftBeerPi that doesn't have one, or with any other value.
DEFAULT_CLOCK_FORMAT = TWENTY_FOUR_HOUR


def read_clock_format(setting) -> str:
    """CraftBeerPi's CLOCK_FORMAT value as "12-hour" or "24-hour", as CraftBeerPi reads it: 12-hour only for exactly
    "12-hour", and 24-hour for anything else, "12-HOUR" or " 12-hour" too."""
    return TWELVE_HOUR if setting == TWELVE_HOUR else DEFAULT_CLOCK_FORMAT


def clock_text(moment, clock_format, seconds=False) -> str:
    """A time of day: "11:15 PM" and "7:00 AM" in 12-hour form, "23:15" and "07:00" in 24-hour form, and with seconds
    "11:15:40 PM" and "23:15:40". moment is a datetime or time already in the time zone wanted; None gives ""."""
    if moment is None:
        return ""
    hour = moment.hour
    rest = f"{moment.minute:02d}:{moment.second:02d}" if seconds else f"{moment.minute:02d}"
    if read_clock_format(clock_format) == TWELVE_HOUR:
        return f"{hour % 12 or 12}:{rest} {'AM' if hour < 12 else 'PM'}"
    return f"{hour:02d}:{rest}"
