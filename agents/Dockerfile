# CarePath's own copy of MultiPaaS, the agent service: the shared image at a fixed version, with our agent added.
# To take a newer version, change the commit and digest here, run evals/agent_runs.py through it, and merge.
FROM us-central1-docker.pkg.dev/portfolio-demos-517703/cloud-run-source-deploy/multipaas:COMMIT@sha256:DIGEST
COPY agents.json /app/agents.json
