from datetime import date, timedelta

from towerwatch.dates import plan_dates, plan_stays


def test_next_nights_always_checked_and_window_rotates():
    today = date(2026, 12, 20)
    covered = set()
    cursor = 0
    for _ in range(10):
        dates, cursor = plan_dates(today, 60, 4, 6, cursor)
        assert dates[:4] == [today + timedelta(days=i) for i in range(4)]
        assert len(dates) == 10
        covered.update(dates)
    # 4 fixed + 56 rotating dates; 10 runs x 6 = 60 >= 56, so the whole window is covered
    assert covered == {today + timedelta(days=i) for i in range(60)}


def test_small_window():
    dates, _ = plan_dates(date(2026, 12, 20), 3, 4, 6, 0)
    assert len(dates) == 3


def test_plan_stays_covers_each_length_with_own_cursor():
    cfg = {"lookahead_days": 60, "stays": [
        {"nights": 1, "always_check_next_days": 4, "rotating_dates_per_run": 5},
        {"nights": 3, "always_check_next_days": 1, "rotating_dates_per_run": 2}]}
    stays, cur = plan_stays(date(2026, 12, 20), cfg, {})
    assert sum(1 for _, n in stays if n == 1) == 9 and sum(1 for _, n in stays if n == 3) == 3
    assert (date(2026, 12, 20), 3) in stays and set(cur) == {"1", "3"}
    stays2, _ = plan_stays(date(2026, 12, 20), cfg, cur)
    assert {d for d, n in stays2 if n == 3} != {d for d, n in stays if n == 3}   # rotates


def test_legacy_single_length_config():
    stays, _ = plan_stays(date(2026, 12, 20), {"lookahead_days": 10, "nights": 2, "always_check_next_days": 2,
                                               "rotating_dates_per_run": 1}, {})
    assert all(n == 2 for _, n in stays) and len(stays) == 3
