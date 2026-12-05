"""Explicit preferences for the labelled eligibility benchmark."""
from app.facts import next_summer

BENCHMARK_FILTERS = {
    "paid_only": True, "off_campus": True, "min_stipend_engineering": 40_000,
    "min_stipend_research": 20_000, "remote_india": True, "summer_year": next_summer(),
    "visa_if_overseas": True, "open_only": True, "my_batch": True,
}
