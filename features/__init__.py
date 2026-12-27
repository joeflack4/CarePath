"""Self-contained features, each in its own package here. See docs/adding-a-feature.md.

A feature listed in FEATURES is served in every deployment: by service_combined on Cloud Run,
and by service_db_api on AWS.
"""
from features import auth, fhir_server, growth_chart, lab_feed, patient_record  # auth goes first: the others need it
from features import agents, data_hub, experiments, guidelines, inbox, limits  # Last: they use the others
from features import help as help_assistant
from features.base import Feature

# In startup order: the lab feed adds results to the patients that patient_record loads
FEATURES: tuple[Feature, ...] = (
    auth.feature, patient_record.feature, lab_feed.feature, fhir_server.feature, growth_chart.feature,
    agents.feature, inbox.feature, experiments.feature, limits.feature,
    help_assistant.feature, data_hub.feature, guidelines.feature,
)
