# Infrastructure Operations Guide (AWS)

> AWS is switched off ([deploy/targets.json](../deploy/targets.json)). For the live service, see
> [deploy-cloudrun.md](deploy-cloudrun.md). Deploying and removing AWS: [deploy.md](deploy.md).

Everything runs in the namespace `carepath-demo`. Run `make k8s-config` once to point kubectl at the cluster. Only the address
in `DEPLOY_ADMIN_CIDR` may reach it; if yours changed, apply again with the new one.

| Task | Command |
|---|---|
| Deployments, pods, services, jobs, autoscalers | `make k8s-status` |
| Logs | `make k8s-logs s=db-api` (also `chat-api`, `agents-api`, `agents-worker`, `temporal`) |
| Restart, such as after a new secret | `make k8s-restart-db-api`, `make k8s-restart-chat`, `make k8s-restart-agents` |
| Go back one version | `make k8s-rollback-db-api`, `make k8s-rollback-chat` (the next apply puts Terraform's version back) |
| Roll out a change | `make aws-up` |
| Temporal's page | `kubectl port-forward -n carepath-demo svc/temporal-ui 8080` |
| Why a pod doesn't start | `kubectl describe pod POD -n carepath-demo`, `kubectl logs POD --previous -n carepath-demo` |

**Nothing has a Kubernetes `LoadBalancer`.** The services use fixed ports of the nodes, behind one internal load balancer
that Terraform owns. Don't add one by hand: Terraform wouldn't remove it.

**Scaling:** every workload has one pod. The daily limits that protect money are counted in a pod's memory, so a second pod
of an API would double them.

**MongoDB connection problems:** check `make aws-secrets-check`, and that the password parameter hasn't changed since the
database was first made ([Secrets](deploy.md#secrets)).
