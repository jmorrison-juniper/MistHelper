"""Check that a value exactly at a threshold counts as at or above it, matching the source comparison."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.interfaces.wan_performance.collection.snapshot_client import GatewayInsights
from src.interfaces.wan_performance.domain.summary import ThresholdObservations
from src.interfaces.wan_performance.presentation.inspection.windows import ObservationStatistics


@pytest.mark.parametrize(("threshold", "expected_minutes"), [(70, 40), (80, 20), (90, 10)])
def test_congestion_minutes_count_a_sample_exactly_at_the_threshold(threshold, expected_minutes):
    """Count six-sample congestion minutes at the threshold, as the source comparison does."""
    values = (70.0, 80.0, 90.0, 70.0, 0.0, 0.0)  # Two values equal 70, and one each equals 80 and 90.
    metric = GatewayInsights._congestion_metric(values, threshold, 6)  # Compute minutes from six aligned samples.
    assert metric["value"] == expected_minutes  # Each sample at or above the threshold adds ten minutes.


def test_threshold_observations_count_an_hour_exactly_at_the_threshold():
    """Count an observed hour that equals the threshold as at or above it."""
    hours = {  # Three observed hours, two of them exactly at 70.
        datetime(2024, 1, 1, 12, tzinfo=UTC): 70,
        datetime(2024, 1, 1, 13, tzinfo=UTC): 69,
        datetime(2024, 1, 1, 14, tzinfo=UTC): 70,
    }
    observation = ThresholdObservations._count("utilization_pct", 70, hours)  # Count hours at or above the threshold.
    assert (observation.above_hours, observation.longest_run) == (2, 1)  # The lower hour breaks the run.


def test_threshold_runs_count_a_point_exactly_at_the_threshold():
    """Count observed hours that equal the threshold without extending a run through a lower hour."""
    plot = SimpleNamespace(  # Minimal plot with the two fields that the run counter reads.
        points=[
            (0, 0, "2024-01-01T12:00:00+00:00", 70.0),
            (0, 0, "2024-01-01T13:00:00+00:00", 69.0),
            (0, 0, "2024-01-01T14:00:00+00:00", 70.0),
        ]
    )
    assert ObservationStatistics._runs(plot, 70) == (2, 1)  # Two hours count, and the longest run is one hour.
