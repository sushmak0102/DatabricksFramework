# Sensitive staging — implementation design

## Default paths
| Object | Creation | Runtime | Security |
|---|---|---|---|
| Session view/DataFrame | Native session | Authorized compute | Source access, export controls |
| Stable CDC stage | One-time approved table contract | INSERT OVERWRITE / MERGE | No broad readers; provisioner owns |
| Dynamic restricted or regulated stage | Automated controlled creator | Scoped SELECT/MODIFY | Creator retains ownership; verify grants before use |
| Lower-risk dynamic work table | Optional delegated schema | Scoped CREATE TABLE | Ownership risk explicitly accepted; audit and cleanup |
| Business table | Full contract | Scoped DML | Approved consumers |

## Example processing contract (proposed, not current CLI syntax)
```yaml
pipeline: payments_cdc
product: regulated
environment: prod
owner: payments_team
cost_center: CC100
allowed_sources: [regulated_prod.payments.raw_changes]
work_schema: regulated_prod.payments_work
maximum_classification: restricted
creation_mode: controlled
runtime_identity: payments_cdc_runtime
consumer_access: false
expiry_hours: 48
```
Values are illustrative; trusted registry derives identity, schema and cost center. Expiry must be approved for replay and regulatory requirements. The creator accepts structured schema and run ID, not arbitrary SQL. Validate authenticated job identity, registered pipeline, allowed sources and destination, classification and schema; reject unknown or above-envelope sensitivity. Generate safe identifiers and managed Delta DDL; verify ownership, effective grants and isolation; register expiry and operation ID; return target. Runtime cannot choose privileged identity or grant readers. A processing contract is not proof that arbitrary code only reads declared sources: restrict actual source grants and egress; use lineage and monitoring as additional signals. A shared runtime identity is not client-level isolation; use separate identities/boundaries if clients require isolation.

## CDC execution
1. Register run and watermark range. Create or reuse approved stage. For fixed sequential stages use INSERT OVERWRITE against the existing table, not DROP/CREATE or overwriteSchema. For concurrent runs use run-specific objects or a shared stage with run_id/client_id and idempotent writes.
2. Read authorized source, stage changes, deduplicate by key and source sequence, validate batch, merge into target using business-approved delete semantics.
3. Advance watermark only after successful target commit; recover ambiguous outcomes using run ledger and idempotent merge. Retain failed batch until replay is safe. Prevent overlapping fixed-stage runs.
4. Cleanup worker checks expiry, active lease, retry requirements and legal holds; records deletion outcome. Coordinate with Delta history, VACUUM, backups and storage lifecycle; logical deletion does not guarantee immediate erasure.

## Security boundary
UC privileges and IAM enforce actual access. YAML is intent, not enforcement. A UC table creator generally owns the object and can manage grants; a schema policy or TTL tag does not prevent that. For sensitive stages do not delegate direct creation to arbitrary pipeline code. Keep privileged creator isolated from transformation execution. Restrict source access, compute, exports and direct object storage; inspect inherited grants and runtime schema evolution capabilities. No automatic declassification merely because data is temporary or aggregated. If strict isolation cannot be verified, deny creation. Both products use these rules; regulated additionally requires approved evidence, retention and isolation.
