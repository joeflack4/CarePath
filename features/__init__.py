"""Self-contained features, each in its own package here. See docs/adding-a-feature.md.

A feature listed in FEATURES is served in every deployment: by service_combined on Cloud Run,
and by service_db_api on AWS.
"""
from features.base import Feature
from features.growth_chart import feature as growth_chart
from features.lab_feed import feature as lab_feed

FEATURES: tuple[Feature, ...] = (growth_chart, lab_feed)
