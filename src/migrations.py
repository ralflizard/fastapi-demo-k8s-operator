"""Run an ordered list of oci-image resources as Kubernetes Jobs, one after another.

Progress is kept in the peer relation application databag so it survives leader changes
and a failed run resumes at the first step that has not succeeded. Every migration image
must be idempotent.
"""

import json
import logging
from typing import Callable

import ops
import yaml
from lightkube import Client
from lightkube.core.exceptions import ApiError
from lightkube.models.batch_v1 import JobSpec
from lightkube.models.core_v1 import Container, EnvVar, PodSpec, PodTemplateSpec
from lightkube.models.meta_v1 import ObjectMeta
from lightkube.resources.batch_v1 import Job
from lightkube.types import CascadeType

logger = logging.getLogger(__name__)


class Migrator:
    """Sequentially run the migration images registered as `steps` (resource names)."""

    def __init__(
        self,
        charm: ops.CharmBase,
        steps: list[str],
        env_factory: Callable[[], dict[str, str] | None],
        peer_relation: str = "migrations",
        command: list[str] | None = None,
    ) -> None:
        self.charm = charm
        self.steps = steps
        self.env_factory = env_factory
        self.peer_relation = peer_relation
        self.command = command or ["/usr/bin/migrate"]
        self.missing_rbac = False

    @property
    def _data(self) -> ops.RelationDataContent | None:
        relation = self.charm.model.get_relation(self.peer_relation)
        return relation.data[self.charm.app] if relation else None

    @property
    def done(self) -> list[str]:
        data = self._data
        return json.loads(data.get("migrations-done", "[]")) if data else []

    @property
    def error(self) -> str:
        data = self._data
        return data.get("migrations-error", "") if data else ""

    @property
    def pending(self) -> bool:
        data = self._data
        return bool(data) and data.get("migrations-pending") == "true"

    def _set(self, **values: str) -> None:
        data = self._data
        if data is not None and self.charm.unit.is_leader():
            data.update({f"migrations-{k}": v for k, v in values.items()})

    def mark_needed(self) -> None:
        """Flag that the registered steps must be (re)checked, e.g. on upgrade-charm."""
        self._set(pending="true", error="")

    def status(self) -> ops.StatusBase | None:
        """Status to report, or None when nothing is pending."""
        if self.missing_rbac:
            return ops.BlockedStatus(
                f"""Missing RBAC for migration jobs.
                Run: juju trust {self.charm.app.name} --scope=cluster"""
            )
        if self.error:
            return ops.BlockedStatus(f"Migration failed: {self.error}")
        if self.pending:
            return ops.MaintenanceStatus(
                f"Running migrations ({len(self.done)}/{len(self.steps)} done)"
            )
        return None

    def reconcile(self) -> bool:
        """Advance migrations as far as possible. Return True when nothing is pending."""
        if not self.pending:
            return True
        if not self.charm.unit.is_leader() or self.error:
            return False
        env = self.env_factory()
        if env is None:
            logger.info("Migration pending but its environment is not available yet")
            return False
        try:
            return self._advance(env)
        except ApiError as e:
            if e.status.code == 403:
                # Not sticky: retried on the next hook (update-status) once trusted.
                logger.warning("Missing RBAC to manage migration Jobs")
                self.missing_rbac = True
                return False
            msg = f"Kubernetes API error: {e.status.message}"
        except Exception as e:  # noqa: BLE001
            msg = str(e)
        logger.error("Migration failed: %s", msg)
        self._set(error=msg)
        return False

    def _advance(self, env: dict[str, str]) -> bool:
        client = Client(namespace=self.charm.model.name)
        done = self.done
        for step in self.steps:
            if step in done:
                continue
            job_name = f"{self.charm.app.name}-migration-{step}"
            try:
                job = client.get(Job, name=job_name)
            except ApiError as e:
                if e.status.code != 404:
                    raise
                image = self._image(step)
                logger.info("Creating migration Job %s using %s", job_name, image)
                client.create(self._build_job(job_name, image, env))
                return False
            logger.info("Migration Job %s status: %s", job_name, job.status)
            if job.status and job.status.succeeded:
                client.delete(Job, name=job_name, cascade=CascadeType.BACKGROUND)
                done.append(step)
                self._set(done=json.dumps(done))
                logger.info("Migration step %s succeeded", step)
                continue
            if job.status and job.status.failed:
                client.delete(Job, name=job_name, cascade=CascadeType.BACKGROUND)
                raise RuntimeError(f"step {step} failed")
            return False
        self._set(pending="false")
        return True

    def _image(self, resource: str) -> str:
        path = self.charm.model.resources.fetch(resource)
        return yaml.safe_load(path.read_text())["registrypath"]

    def _build_job(self, name: str, image: str, env: dict[str, str]) -> Job:
        return Job(
            metadata=ObjectMeta(name=name, namespace=self.charm.model.name),
            spec=JobSpec(
                backoffLimit=1,
                template=PodTemplateSpec(
                    spec=PodSpec(
                        restartPolicy="Never",
                        containers=[
                            Container(
                                name="migrate",
                                image=image,
                                command=self.command,
                                env=[EnvVar(name=k, value=v) for k, v in env.items()],
                            )
                        ],
                    )
                ),
            ),
        )
