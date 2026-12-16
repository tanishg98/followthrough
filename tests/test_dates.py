import datetime as dt

from followthrough import dates

TUE = dt.date(2026, 12, 15)


def test_ranges_take_the_upper_end():
    assert dates.guess("will come back in 2-3 days", TUE) == dt.date(2026, 12, 18)
    assert dates.guess("1 to 2 weeks", TUE) == dt.date(2026, 12, 29)


def test_words_and_weekdays():
    assert dates.guess("by tomorrow", TUE) == dt.date(2026, 12, 16)
    assert dates.guess("by Friday", TUE) == dt.date(2026, 12, 18)
    assert dates.guess("end of week", TUE) == dt.date(2026, 12, 18)
    assert dates.guess("no idea", TUE) is None


def test_workdays_skip_the_weekend():
    assert dates.add_workdays(dt.date(2026, 12, 17), 2) == dt.date(2026, 12, 21)  # Thu + 2 = Mon
    assert dates.add_workdays(dt.date(2026, 12, 21), -1) == dt.date(2026, 12, 18)  # Mon - 1 = Fri
