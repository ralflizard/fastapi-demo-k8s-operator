<!--
Avoid using this README file for information that is maintained or published elsewhere, e.g.:

* charmcraft.yaml > published on Charmhub
* documentation > published on (or linked to from) Charmhub
* detailed contribution guide > documentation or CONTRIBUTING.md

Use links instead.
-->

# fastapi-demo

Charmhub package name: fastapi-demo
More information: https://charmhub.io/fastapi-demo

Describe your charm in one or two sentences.

## Database migrations

On `upgrade-charm`, the leader runs the oci-image resources listed in `MIGRATION_STEPS` (`src/charm.py`) as Kubernetes Jobs, in order. Each step starts only after the previous one succeeds. Progress is stored in the `migrations` peer relation, so a failed upgrade resumes at the failed step on the next `juju refresh`. Every migration image must be idempotent. To add a step, declare a new `oci-image` resource and append its name to `MIGRATION_STEPS`.

The charm needs trust to create Jobs. Without it the unit goes Blocked and retries on every hook, so you can grant trust only for the upgrade and revoke it afterwards:

```
juju trust fastapi-demo --scope=cluster
juju trust fastapi-demo --remove --scope=cluster
```

Or deploy with it:

```
juju deploy ./fastapi-demo_amd64.charm --trust \
  --resource demo-server-image=<image> \
  --resource migration-1=<registry>/fastapi-migrator:0.1 \
  --resource migration-2=<registry>/fastapi-migrator-2:0.1
```

Build the rocks with `rockcraft pack` in `rocks/migrator-rock` and `rocks/migrator-rock-2`.

## Other resources

<!-- If your charm is documented somewhere else other than Charmhub, provide a link separately. -->

- [Read more](https://example.com)

- [Contributing](CONTRIBUTING.md) <!-- or link to other contribution documentation -->

- See the [Juju documentation](https://documentation.ubuntu.com/juju/3.6/howto/manage-charms/) for more information about developing and improving charms.
