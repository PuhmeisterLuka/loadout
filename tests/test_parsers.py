import pytest

from app.parsers.gpx_parser import parse_gpx, GpxParseError
from app.parsers.fit_parser import parse_fit, FitParseError, FitRejectedError


MINIMAL_GPX = b"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test"
  xmlns="http://www.topografix.com/GPX/1/1"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <trk>
    <name>Test Run</name>
    <trkseg>
      <trkpt lat="46.0" lon="14.5">
        <ele>300</ele>
        <time>2024-03-01T08:00:00Z</time>
      </trkpt>
      <trkpt lat="46.001" lon="14.501">
        <ele>302</ele>
        <time>2024-03-01T08:05:00Z</time>
      </trkpt>
      <trkpt lat="46.002" lon="14.502">
        <ele>305</ele>
        <time>2024-03-01T08:10:00Z</time>
      </trkpt>
    </trkseg>
  </trk>
</gpx>"""

EMPTY_GPX = b"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test"
  xmlns="http://www.topografix.com/GPX/1/1">
</gpx>"""

INVALID_GPX = b"this is not xml at all @@##"


class TestGpxParser:
    def test_parses_minimal_gpx(self):
        result = parse_gpx(MINIMAL_GPX)
        assert result.start_time is not None
        assert result.duration_s > 0
        assert result.distance_m > 0

    def test_start_time_is_naive(self):
        result = parse_gpx(MINIMAL_GPX)
        assert result.start_time.tzinfo is None

    def test_elevation_gain_extracted(self):
        result = parse_gpx(MINIMAL_GPX)
        assert result.elevation_gain_m is not None
        assert result.elevation_gain_m >= 0

    def test_no_hr_data_returns_none(self):
        result = parse_gpx(MINIMAL_GPX)
        assert result.avg_hr is None
        assert result.max_hr is None

    def test_empty_gpx_raises(self):
        with pytest.raises(GpxParseError):
            parse_gpx(EMPTY_GPX)

    def test_invalid_gpx_raises(self):
        with pytest.raises(GpxParseError):
            parse_gpx(INVALID_GPX)


class TestFitParser:
    def test_invalid_fit_raises(self):
        with pytest.raises(FitParseError):
            parse_fit(b"not a fit file")

    def test_empty_bytes_raises(self):
        with pytest.raises(FitParseError):
            parse_fit(b"")
