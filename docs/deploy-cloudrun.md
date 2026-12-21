# Deploying to Cloud Run

CarePath runs on Google Cloud Run as one service. Merging to `main` deploys it; nothing is run by hand.

**Live:** https://jf4.dev/carepath (https://carepath-358109219573.us-central1.run.app)

Settings and the on/off switch are in [`deploy/targets.json`](../deploy/targets.json). The design is in
[design-dual-deploy.md](design-dual-deploy.md).

| To | Do this |
|---|---|
| Deploy a change | Merge it to `main` |
| Switch it off or on | `make target-off t=cloudrun` or `make target-on t=cloudrun`, then merge |
| Redeploy without a change | `gh workflow run deploy.yml` |
| Undo a bad deploy | Revert its pull request and merge |
| Watch a deploy | `gh run watch` |
| Try the same container locally | `make docker-run-combined`, then open http://localhost:8080 |
| Test the live API | `make test-triage` |

Switched off, the service still exists but answers nobody on the internet. To delete it, switch it off and merge, then
delete it in the [Cloud Run console](https://console.cloud.google.com/run?project=portfolio-demos-517703).

## Limits to know about

- Chat history is kept in memory. It's lost on every deploy and whenever the service has been quiet and shuts down.
- The first visit after a quiet spell is slower while it starts.
- One instance, 512 MiB. These settings keep the cost near zero.

## Switching on the live model

The service answers with a fixed mock reply until it has a Hugging Face token. The token's owner does step 1 once.

1. In [Cloud Shell](https://shell.cloud.google.com/?project=portfolio-demos-517703), store the token. It asks for the token and
   doesn't show it. Use a token that can only make calls to Inference Providers.

   ```bash
   gcloud config set project portfolio-demos-517703
   gcloud services enable secretmanager.googleapis.com
   read -rs -p "Hugging Face token: " T && printf %s "$T" | gcloud secrets create carepath-hf-api-token --data-file=- ; unset T
   gcloud secrets add-iam-policy-binding carepath-hf-api-token \
     --member serviceAccount:demo-runtime@portfolio-demos-517703.iam.gserviceaccount.com \
     --role roles/secretmanager.secretAccessor
   ```

2. In `deploy/targets.json`, set `"DEFAULT_LLM_MODE": "hf-qwen2.5"` and
   `"secrets": {"HF_API_TOKEN": "carepath-hf-api-token:latest"}`, then merge.

`TRIAGE_MAX_PER_DAY` caps how many questions a day can use the token's quota.

## Using MongoDB instead of memory

Store the connection string as a secret in the same way (`carepath-mongodb-uri`), then set `"DATA_STORE": "mongo"` and add
`"MONGODB_URI": "carepath-mongodb-uri:latest"` to `secrets`.
