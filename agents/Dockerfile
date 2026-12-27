# CarePath's own copy of MultiPaaS, the agent service: the shared image at a fixed version, with our agent added.
# The version is MultiPaaS commit e7d5151e67a7b4092d83bb1559632f69ce189841, kept in the registry under a name of its own. The registry deletes
# all but the newest 2 images of a name after a day, so the shared name "multipaas" can't be pinned for long.
# To take a newer version, see "Newer version of the service" in docs/deploy-cloudrun.md.
FROM us-central1-docker.pkg.dev/portfolio-demos-517703/cloud-run-source-deploy/carepath-agents-base:multipaas-e7d5151@sha256:4e93ea607f3db9c455856af8122636b6ca4d0be59988411789b8379b437d3bf4
COPY agents.json /app/agents.json
# The help assistant: what it's about. It's off without this setting, and where there is no database for it (docs/help-assistant.md).
# It needs a version of MultiPaaS that has the help part. An older one takes no notice
COPY help.json help-evaluation.json /app/
ENV AGENTS_HELP_FILE=/app/help.json
