# Vault — Synthetic examples

## Import (WSL)

```bash
source $HOME/harness-devops/core/harness_env.sh
bash $HOME/harness-devops/core/vault/run.sh init-identity --json
# write a synthetic .env then:
bash $HOME/harness-devops/core/vault/run.sh import /tmp/synth.env \
  --organization ACME --client VIRTUCON --project demo \
  --environment staging --purpose database --json
```

## Search metadata

```bash
bash $HOME/harness-devops/core/vault/run.sh search --client VIRTUCON --query database
```

## Authorize + retrieve

Use runtime `authorization_grant` for `secret_value_retrieve` or `secret_value_expose`
with target `vault://<configuration_identity>#DB_PASSWORD`, then:

```bash
bash $HOME/harness-devops/core/vault/run.sh retrieve \
  --ref-id secref_... --variable DB_PASSWORD \
  --mode expose --authorization-id appr_... \
  --client VIRTUCON --environment staging --json
```

Never commit synthetic or real secret values to git.
