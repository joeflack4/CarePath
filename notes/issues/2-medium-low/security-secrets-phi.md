# Security, Secrets & PHI

- [x] Replace plaintext env vars for secrets with:
  - [x] AWS Secrets Manager or SSM Parameter Store (Parameter Store: docs/deploy.md, "Secrets". Not yet run on a real account)
  - [x] ~~Terraform-managed K8s Secrets sourced from those stores~~ Not done on purpose: Terraform would keep the values in
    its state. The pods read the parameters themselves

- [ ] Implement real `scrub()` in `scrub_phi.py`:
  - [ ] Strip or mask:
    - [ ] Names
    - [ ] MRNs
    - [ ] DOBs
    - [ ] Other PHI fields in logs
  - [ ] Avoid logging full free-text queries if they may contain PHI
