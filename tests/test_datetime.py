import time
import unittest
from datetime import UTC, date, datetime

import pytest

from docuware import utils


class DateTimeTests(unittest.TestCase):
    DATETIME_1 = datetime(2022, 3, 5, 13, 37, 24)
    DATETIME_1_STR = f"/Date({int(DATETIME_1.timestamp() * 1000)})/"
    DATE_1 = date(2022, 3, 5)
    DATE_1_STR = f"/Date({int(datetime(2022, 3, 5, tzinfo=UTC).timestamp() * 1000)})/"

    def test_datetime2str(self):
        self.assertEqual(utils.datetime_to_string(self.DATETIME_1), self.DATETIME_1_STR)
        self.assertEqual(utils.datetime_from_string(self.DATETIME_1_STR), self.DATETIME_1)

    def test_date2str(self):
        self.assertEqual(utils.date_to_string(self.DATE_1), self.DATE_1_STR)
        self.assertEqual(utils.date_from_string(self.DATE_1_STR), self.DATE_1)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs time.tzset()")
@pytest.mark.parametrize("tz", ["America/New_York", "UTC", "Asia/Tokyo"])
def test_date_does_not_depend_on_the_time_zone(monkeypatch, tz):
    monkeypatch.setenv("TZ", tz)
    time.tzset()
    try:
        # As sent by a server in Germany for the date 2026-07-01
        assert utils.date_from_string("/Date(1782864000000)/") == date(2026, 7, 1)
        assert utils.date_to_string(date(2026, 7, 1)) == "/Date(1782864000000)/"
        assert utils.datetime_from_string("/Date(1782864000000)/") == (
            datetime.fromtimestamp(1782864000)
        )
    finally:
        monkeypatch.undo()
        time.tzset()
