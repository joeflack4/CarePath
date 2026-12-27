# CarePath's own copy of MultiPaaS, the agent service: the shared image at a fixed version, with our agent added.
# The version is MultiPaaS commit 3635cbb3fbd104ef7347b03322901678495062f2, kept in the registry under a name of its own. The registry deletes
# all but the newest 2 images of a name after a day, so the shared name "multipaas" can't be pinned for long.
# To take a newer version, see "Newer version of the service" in docs/deploy-cloudrun.md.
FROM us-central1-docker.pkg.dev/portfolio-demos-517703/cloud-run-source-deploy/carepath-agents-base:multipaas-3635cbb@sha256:96c71b46604d7afde3ae3b32c4f892156fcff766d53b47a0c71a9324d3a79ed3
COPY agents.json /app/agents.json
# The help assistant: what it's about. It's off without this setting, and where there is no database for it (docs/help-assistant.md).
# It needs a version of MultiPaaS that has the help part. An older one takes no notice
COPY help.json help-evaluation.json /app/
ENV AGENTS_HELP_FILE=/app/help.json
