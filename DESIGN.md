# Meridian Analytics — Lakehouse table provisioning

## Decision and scope
Build a shared, declarative provisioning library for AWS Databricks and Delta Lake. Engineers use YAML and CI; analysts use a guided request and authorized SQL exploration. Both use identical policy logic. Start with Git and protected CI rather than a new distributed service. Terraform establishes infrastructure; Databricks Asset Bundles deploy workloads; Unity Catalog (UC) and IAM enforce access. A local SQLite prototype demonstrates behavior, not cloud security. The production capabilities below are proposed, not deployed.

```mermaid
flowchart TD
 E[Engineer: YAML / CLI] --> G[Protected Git contracts]
 A[Analyst: guided request] --> G
 G --> P[Authorize / validate / plan]
 R[Trusted policy and identity registry] --> P
 P -->|Standard| X[Protected apply / verify]
 P -->|High risk| H[Independent review] --> X
 X --> L[Legacy provisioner]
 X --> S[Regulated provisioner]
 L --> LC[Legacy UC / S3 boundary]
 S --> SC[Regulated UC / S3 boundary]
 J[Scoped pipeline identities / DABs] --> LC
 J --> SC
 LC --> O[Boundary-local audit / reconciliation / cost]
 SC --> O
```

## Policy and user experience
Compose organization baseline, product, classification, environment/change risk and lifecycle policies. Mandatory controls cannot be overridden by lifecycle or warnings. Validate requester/team membership, target, owner/cost center, schema, source sensitivity and approved groups against trusted registries. Unknown classification fails closed pending review. Standard requests pass automatically; optional quality issues warn; sensitive access expansion or destructive changes require independent review; prohibited access or boundary crossing is denied. Analysts explore approved data in controlled SQL environments; permanent reporting requests generate the same contract and capture reproducible transformation SQL. Execute transformations with scoped runtime identities, never the privileged provisioner.

## Lifecycle and sensitive staging
Security follows data, not persistence. Session objects need no individual contract but remain subject to source, compute and export controls. Stable CDC staging tables are provisioned once, with explicit schema, classification and restricted access; subsequent INSERT OVERWRITE or MERGE is DML. Dynamic work tables inherit an approved pipeline processing contract (owner, cost center, maximum sensitivity, sources, destination, identity, expiry). For restricted data or regulated workloads, a controlled creator validates each generated object automatically, retains ownership and grants only required runtime access; no human ticket per run. Direct CREATE TABLE in dedicated work schemas is an optional lower-risk delegation only after accepting creator ownership/grant risks. No consumer access by default; source sensitivity propagates unless approved declassification. Cleanup respects active runs, replay, legal holds and physical retention. Persistent shared stages use run/client IDs or serialized execution; watermark advances only after successful merge. Overwrite is not physical deletion.

## Production enforcement and reliability
Use separate scoped provisioning, deployment and runtime identities per product/environment/domain. Protect credentials and workflow code; prohibit runtime CREATE TABLE in governed schemas and direct S3 access. Check inherited privileges, ownership, workspace bindings, storage credentials and schema evolution paths. Separate regulated workspace, storage, IAM/KMS and network boundaries; separate AWS accounts/metastore if threat model requires. Share software, not unrestricted access. Plan against actual state, serialize conflicting operations, revalidate approved revision, apply idempotently, verify effective grants and persist outcomes. DDL and grants are not atomic: reconcile partial failures, restrict access until verified, retry missing steps, never blindly drop a populated table. Audit authenticated requester, approvals, policy version, before/after state and actual platform events in protected retained storage. Scan for drift and unmanaged objects.

## Trade-offs, adoption and exceptions
Manual SQL is fast but bypasses governance; ticketing creates bottlenecks; Terraform/DABs alone do not supply the complete business-facing policy workflow. Reuse native capabilities and keep the custom library small. Inventory existing assets and effective grants, prioritize serious violations, adopt contracts without recreation, pilot new creation, migrate notebook/dbt DDL and then remove bypass privileges. Support compatible additive changes; review destructive changes and access expansion. Unsupported requests get scoped, expiring, audited exceptions only for waivable controls; recurring needs become supported capabilities. Measure adoption, latency, support burden, drift age and attributed spend. Defer live cloud execution, full identity integration, migration automation, dynamic creator, cleanup and measured cost reporting from the local prototype.

## Pushback question
Does leadership require exact per-table billing or defensible allocation to accountable teams? Storage can be measured, but shared compute serves multiple tables and teams. Use historical ownership, measured storage/direct compute, documented allocation drivers and an explicit unattributed bucket. Exact attribution may require dedicated compute, increasing cost and reducing utilization. Also clarify required regulatory isolation and evidence retention before production rollout.
