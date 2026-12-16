# Presentation and technical defense

## 15-minute walkthrough
0–2: Meridian has many creation paths but no consistent accountability. Make the compliant path easiest; distinguish product, sensitivity and lifecycle.
2–5: Walk through DESIGN.md diagram. Engineers use Git; analysts use guided requests and SQL exploration. Shared policy library, protected CI, separate execution identities and boundaries.
5–10: Run your existing prototype using its README. Show valid legacy and regulated requests, unauthorized group rejection, idempotency and audit. Show analyst form if working. Do not claim the proposed processing creator is implemented. Verify commands before interview.
10–13: Explain CDC stage example: one-time contract, runtime overwrite, failed batch recovery; dynamic sensitive stage uses automatic controlled creator. Explain partial failure, migration and actual UC enforcement.
13–15: Explain trade-offs and cost pushback. Distinguish local simulation from production.

## Ready-to-speak answers
**Why lighter governance for stages?** I would not weaken security. I reduce request granularity: stable stages are provisioned once, dynamic stages inherit an approved processing envelope. Sensitive data retains the same protections, often with fewer readers than business tables.

**Why not give runtime CREATE TABLE?** The creator generally becomes owner and can manage grants. For sensitive or regulated work I use a controlled creator, retain ownership and grant only required runtime access. Lower-risk delegation is an explicit risk decision.

**How can a pipeline create a table at runtime without Git?** The pipeline is registered through Git once. A boundary-local controlled creator validates each structured runtime request against that approved contract. Each creation is automatic and audited; no new human approval unless it exceeds the envelope. I would implement this only when dynamic demand warrants it; fixed stages cover many CDC patterns.

**What if classification is wrong?** User declaration is not proof. Restrict actual source permissions, inherit the highest applicable source classification, use lineage/discovery as signals and hold unknown cases for review. No downgrade without approved evidence.

**What if a stage is overwritten after a failure?** Serialize fixed-stage runs or use run-specific staging. Keep the failed batch until replay is safe and advance watermark only after successful merge. Use idempotent writes and merge semantics.

**Why not DABs or Terraform alone?** Reuse native resources where supported. Terraform handles infrastructure, DABs workload deployment, UC enforcement. The small shared library handles business intent, risk decisions and multiple interfaces.

**What if dbt needs DDL?** Use compatible preprovisioned targets, controlled materializations or scoped approved deployment identities. Do not assume every dbt full refresh works with DML-only permissions.

**What if grants fail after CREATE?** Keep access restricted, persist partial failure, reconcile actual state and retry missing steps. Verify before releasing the target. No blind rollback/drop.

**What if analysts need freedom?** Permit session exploration and approved sandbox workflows. Permanent assets use guided contracts; sensitive sandbox creation uses the same controlled path. Execute SQL with scoped runtime identity, not provisioner.

**How do you onboard legacy?** Inventory and assess, immediately address serious violations, adopt contracts without recreating data, enforce new assets, migrate existing workloads and revoke bypass permissions after testing.

**What is the pushback?** Exact per-table compute cost is not always observable. Would leadership accept measured direct costs plus documented shared allocations and unattributed spend? Dedicated compute could improve attribution at the expense of utilization and cost.

**How do you measure success?** Provisioning latency, first-attempt success, adoption, support burden, approval delay, compliance drift age, unauthorized access incidents and spend attribution. Segment by product and lifecycle.

**What is out of scope?** Real cloud security, live execution, controlled dynamic creator, automated cleanup, complex migrations and measured billing are proposed extensions unless actually implemented and verified. SQLite only demonstrates application logic.

**AI disclosure:** Explain accurately which architecture review, documentation and implementation assistance you used, and what you personally reviewed and tested.
