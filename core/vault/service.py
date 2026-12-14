#!/usr/bin/env python3
"""VaultService — import / reference / authorized retrieve & expose."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal

from core.runtime.audit import RuntimeAudit
from core.runtime.gateway import ActionGateway
from core.runtime.policy import ActionRequest, PolicyEngine

from .age_crypto import VaultCryptoError, decrypt_bytes, encrypt_bytes
from .delivery import DeliveryMode, SecretDelivery, deliver
from .identity import VaultPaths
from .model import (
    ConfigurationIdentity,
    SecretReference,
    context_matches,
    new_ids,
    parse_dotenv_keys,
    sha256_bytes,
)
from .store import VaultStore

RetrieveMode = Literal["consume", "expose"]


class VaultError(RuntimeError):
    pass


class VaultService:
    def __init__(
        self,
        paths: VaultPaths | None = None,
        *,
        policy: PolicyEngine | None = None,
        gateway: ActionGateway | None = None,
        audit: RuntimeAudit | None = None,
        create_identity: bool = True,
    ) -> None:
        self.paths = paths or VaultPaths()
        self.paths.ensure_layout()
        self.recipient = self.paths.ensure_identity(create=create_identity)
        self.store = VaultStore(self.paths.references_dir, self.paths.artifacts_dir)
        self.policy = policy or PolicyEngine()
        self.audit = audit or RuntimeAudit(self.paths.audit_path)
        self.gateway = gateway or ActionGateway(
            policy=self.policy, audit=self.audit, auto_create_approval=False
        )

    def _audit(self, event: str, **extra: Any) -> None:
        # Scrub any accidental value-like keys
        clean = {k: v for k, v in extra.items() if k not in ("value", "password", "token", "plaintext", "payload")}
        self.audit.record({"event": event, **clean})

    def import_configuration(
        self,
        plaintext: str,
        *,
        identity: ConfigurationIdentity,
        original_path: str | None = None,
        original_filename: str | None = None,
        purpose: str = "",
        source: str = "user_explicit",
        scope: str = "PROJECT",
        sensitivity: str = "high",
        verify_roundtrip: bool = True,
        authorization_id: str | None = None,
        session_id: str | None = None,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        if not plaintext or not str(plaintext).strip():
            raise VaultError("empty configuration payload")

        # Never persist plaintext: work only in memory until age encrypt.
        ref_id, artifact_id = new_ids()
        target = f"vault://{identity.key()}"
        req = ActionRequest(
            action_type="secret_vault_import",
            target=target,
            description=purpose or "import sensitive configuration",
            scope=scope,
            organization=identity.organization,
            client=identity.client,
            project=identity.project,
            session_id=session_id,
            correlation_id=correlation_id,
            meta={"configuration_identity": identity.key()},
        )
        pol = self.policy.evaluate(req)
        gw = self.gateway.check(
            req,
            create_approval=False,
            authorization_id=authorization_id,
            consume_authorization=bool(authorization_id),
        )
        if gw.decision != "ALLOW":
            self._audit(
                "secret.import.denied",
                action="secret_vault_import",
                decision=gw.decision,
                reason=gw.reason,
                configuration_identity=identity.key(),
            )
            raise VaultError(f"import not authorized: {gw.decision} — {gw.reason}")

        artifact = self.store.artifact_path(artifact_id)
        data = plaintext.encode("utf-8")
        encrypt_bytes(data, self.recipient, artifact)
        digest = sha256_bytes(artifact.read_bytes())

        if verify_roundtrip:
            recovered = decrypt_bytes(artifact, self.paths.identity_path)
            if recovered != data:
                artifact.unlink(missing_ok=True)
                raise VaultError("round-trip decrypt mismatch")
            self._audit(
                "secret.integrity.checked",
                artifact_id=artifact_id,
                artifact_hash=digest,
                ok=True,
            )

        variables = parse_dotenv_keys(plaintext)
        now = time.strftime("%Y-%m-%d")
        # Store portable relative path under the harness root
        rel_artifact = str(Path("vault") / "artifacts" / f"{artifact_id}.age")
        ref = SecretReference(
            id=ref_id,
            type="sensitive_configuration",
            scope=scope,
            organization=identity.organization,
            client=identity.client,
            project=identity.project,
            repository=identity.repository,
            worktree=identity.worktree,
            environment=identity.environment,
            configuration_identity=identity.key(),
            source=source,
            original_path=original_path,
            original_filename=original_filename or (Path(original_path).name if original_path else None),
            artifact_id=artifact_id,
            artifact_path=rel_artifact,
            artifact_hash=digest,
            sensitivity=sensitivity,
            variables=variables,
            purpose=purpose or identity.purpose,
            status="active",
            payload_format=self.paths.payload_format,
            created=now,
            updated=now,
            provenance={
                "source_binding": original_path,
                "logical_identity": identity.key(),
                "importer": "vault.v1",
            },
        )
        self.store.save_reference(ref)
        self._audit(
            "secret.artifact.created",
            secret_reference_id=ref_id,
            artifact_id=artifact_id,
            artifact_hash=digest,
            configuration_identity=identity.key(),
        )
        self._audit(
            "secret.reference.created",
            secret_reference_id=ref_id,
            artifact_id=artifact_id,
            configuration_identity=identity.key(),
            variables=variables,
        )
        # Ensure plaintext not written anywhere under vault except ciphertext
        self._assert_no_plaintext_on_disk(plaintext, exclude={artifact})
        return {
            "status": "ok",
            "reference": ref.public_dict(),
            "artifact_id": artifact_id,
            "secret_reference_id": ref_id,
        }

    def get_reference(self, ref_id: str) -> dict[str, Any]:
        ref = self.store.load_reference(ref_id)
        return {"status": "ok", "reference": ref.public_dict()}

    def search_references(
        self,
        *,
        query: str | None = None,
        filters: dict[str, Any] | None = None,
        configuration_identity: str | None = None,
    ) -> dict[str, Any]:
        refs = self.store.search(
            query=query, filters=filters, configuration_identity=configuration_identity
        )
        return {
            "status": "ok",
            "count": len(refs),
            "references": [r.public_dict() for r in refs],
        }

    def retrieve(
        self,
        *,
        ref_id: str | None = None,
        configuration_identity: str | None = None,
        variable: str | None = None,
        mode: RetrieveMode = "consume",
        filters: dict[str, Any] | None = None,
        authorization_id: str | None = None,
        delivery_mode: DeliveryMode = "return_value",
        session_id: str | None = None,
        correlation_id: str | None = None,
        user_explicit_exposure: bool = False,
    ) -> dict[str, Any]:
        """Authorized decrypt. mode=consume (use) or expose (user asked to see value)."""
        if mode == "expose" and not user_explicit_exposure:
            # Defensive: expose path requires explicit flag from caller/API
            raise VaultError("expose mode requires user_explicit_exposure=true")

        action_type = "secret_value_expose" if mode == "expose" else "secret_value_retrieve"
        ref = self._resolve_ref(ref_id=ref_id, configuration_identity=configuration_identity, filters=filters)

        if filters and not context_matches(ref, filters):
            self._audit(
                "secret.retrieve.denied",
                secret_reference_id=ref.id,
                reason="context_mismatch",
                action=action_type,
            )
            raise VaultError("context mismatch: refusing secret retrieval")

        target = f"vault://{ref.configuration_identity}"
        if variable:
            target = f"{target}#{variable}"

        self._audit(
            "secret.retrieve.requested",
            secret_reference_id=ref.id,
            artifact_id=ref.artifact_id,
            action=action_type,
            mode=mode,
            variable=variable,
            session_id=session_id,
            correlation_id=correlation_id,
        )

        req = ActionRequest(
            action_type=action_type,
            target=target,
            description=f"{mode} secret for {ref.configuration_identity}",
            scope=ref.scope,
            organization=ref.organization,
            client=ref.client,
            project=ref.project,
            session_id=session_id,
            correlation_id=correlation_id,
            meta={
                "secret_reference_id": ref.id,
                "artifact_id": ref.artifact_id,
                "mode": mode,
            },
        )
        gw = self.gateway.check(
            req,
            create_approval=False,
            authorization_id=authorization_id,
            consume_authorization=True if authorization_id else False,
        )
        if gw.decision != "ALLOW" or not gw.authorized:
            self._audit(
                "secret.retrieve.denied",
                secret_reference_id=ref.id,
                decision=gw.decision,
                reason=gw.reason,
                authorization_id=authorization_id,
            )
            raise VaultError(f"retrieval not authorized: {gw.decision}")

        self._audit(
            "secret.retrieve.authorized",
            secret_reference_id=ref.id,
            artifact_id=ref.artifact_id,
            authorization_id=authorization_id or gw.authorization_id,
            mode=mode,
        )

        artifact = self.paths.agent_root / ref.artifact_path
        if not artifact.is_file():
            # fallback absolute from store
            artifact = self.store.artifact_path(ref.artifact_id)
        cipher = artifact.read_bytes()
        if ref.artifact_hash and sha256_bytes(cipher) != ref.artifact_hash:
            self._audit(
                "secret.integrity.checked",
                artifact_id=ref.artifact_id,
                ok=False,
                reason="hash_mismatch",
            )
            raise VaultError("artifact integrity check failed")
        self._audit(
            "secret.integrity.checked",
            artifact_id=ref.artifact_id,
            artifact_hash=ref.artifact_hash,
            ok=True,
        )

        try:
            plaintext = decrypt_bytes(artifact, self.paths.identity_path).decode("utf-8")
        except VaultCryptoError as e:
            raise VaultError(str(e)) from e

        value: str | None = None
        if variable:
            value = self._dotenv_get(plaintext, variable)
            if value is None:
                raise VaultError(f"variable not found in configuration: {variable}")
            delivery_src = value
        else:
            delivery_src = plaintext
            value = plaintext

        delivery = deliver(delivery_src, mode=delivery_mode)
        if mode == "expose":
            self._audit(
                "secret.exposed",
                secret_reference_id=ref.id,
                artifact_id=ref.artifact_id,
                variable=variable,
                authorization_id=authorization_id or gw.authorization_id,
            )

        out: dict[str, Any] = {
            "status": "ok",
            "mode": mode,
            "secret_reference_id": ref.id,
            "configuration_identity": ref.configuration_identity,
            "variable": variable,
            "delivery": delivery.to_public_meta(),
            # Authorized consumer receives value here — never written to audit/logs by us.
            "value": delivery.payload if delivery.mode == "return_value" else None,
            "temp_path": delivery.temp_path,
            "variables": ref.variables,
            "authorization_id": authorization_id or gw.authorization_id,
        }
        return out

    def _resolve_ref(
        self,
        *,
        ref_id: str | None,
        configuration_identity: str | None,
        filters: dict[str, Any] | None,
    ) -> SecretReference:
        if ref_id:
            return self.store.load_reference(ref_id)
        if configuration_identity:
            hits = self.store.search(configuration_identity=configuration_identity, filters=filters)
            if not hits:
                raise VaultError("no reference for configuration_identity")
            if len(hits) > 1:
                raise VaultError("ambiguous configuration_identity; pass ref_id")
            return hits[0]
        raise VaultError("ref_id or configuration_identity required")

    @staticmethod
    def _dotenv_get(text: str, key: str) -> str | None:
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
        return None

    def _assert_no_plaintext_on_disk(self, plaintext: str, *, exclude: set[Path]) -> None:
        needle = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
        # Only scan vault dirs
        for base in (self.paths.artifacts_dir, self.paths.references_dir):
            for path in base.rglob("*"):
                if not path.is_file() or path in exclude:
                    continue
                try:
                    data = path.read_bytes()
                except OSError:
                    continue
                if needle and needle in data:
                    raise VaultError(f"plaintext leaked into {path}")


# typing aid for callers
SecretDelivery = SecretDelivery  # re-export
