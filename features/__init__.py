"""Self-contained features, each in its own package here. See docs/adding-a-feature.md.

A feature listed in FEATURES is served in every deployment: by service_combined on Cloud Run,
and by service_db_api on AWS.
"""
from features.apps import feature as apps_feature
from features.base import Feature

FEATURES: tuple[Feature, ...] = (apps_feature,)
