# CarePath's own copy of MultiPaaS, the agent service: the shared image at a fixed version, with our agent added.
# To take a newer version, change the commit and digest here, run evals/agent_runs.py through it, and merge.
FROM us-central1-docker.pkg.dev/portfolio-demos-517703/cloud-run-source-deploy/multipaas:e7d5151e67a7b4092d83bb1559632f69ce189841@sha256:5d2fb19676a1499a79dee6265bc68531d37ddf79d6e04fb7577b39c2cda64858
COPY agents.json /app/agents.json
