# Run by each service's init container on EKS. Reads the service's own parameters from SSM Parameter Store with the
# pod's identity, and writes each one to a file named after its setting, in memory that only this pod has.
# SSM_PARAMETERS is "SETTING=/parameter/name" pairs with spaces between. No value is ever printed.
set -euf
umask 077
: "${SECRETS_DIR:?}" "${SSM_PARAMETERS:?}"

for pair in $SSM_PARAMETERS; do
  setting=${pair%%=*}
  parameter=${pair#*=}
  if ! aws ssm get-parameter --name "$parameter" --with-decryption --query Parameter.Value --output text > "$SECRETS_DIR/$setting"; then
    echo "Could not read $parameter for $setting. See 'Secrets' in docs/deploy.md" >&2
    exit 1
  fi
  echo "Read $setting"
done
