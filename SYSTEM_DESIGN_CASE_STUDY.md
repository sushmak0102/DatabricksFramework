# Meridian: Self-Service Lakehouse Table Provisioning

**Case-study README for interview discussion and technical review**

## Executive summary

Meridian is a platform-design case study and runnable Python prototype for
governed lakehouse table provisioning on AWS and Databricks.

The system provides two request paths:

- **Engineers** submit versioned YAML through protected Git and CI.
- **Analysts** submit a guided request through a local browser form.

Both paths use the same validation and policy engine. The engine derives a
safe target from a trusted policy, validates ownership and sensitivity,
evaluates reader and writer access, generates a Databricks plan and reports
policy findings.

The prototype demonstrates policy enforcement and state behavior using Python
and SQLite. It does not execute Databricks SQL or implement production cloud
security.

## Problem statement

A lakehouse commonly supports multiple product boundaries and many ways to create
and access data:

- notebooks and ad hoc SQL;
- dbt and pipeline deployments;
- legacy reporting tables;
- temporary and staging objects;
- regulated and non-regulated workloads.

Without a common provisioning contract, teams can create inconsistent targets,
unapproved access, unknown ownership and limited audit evidence.

The required outcome is not to remove analyst or engineer flexibility. It is to
make the governed path:

1. simple enough to use;
2. policy consistent across interfaces;
3. traceable to an owner and cost center;
4. separated for regulated and legacy workloads;
5. verifiable after creation.

## Requirements

### Functional requirements

- accept a versioned table request;
- identify product, domain, environment, owner and cost center;
- classify the table and its columns;
- validate reader and writer requests;
- derive the catalog, schema, workspace and technical configuration;
- produce an idempotent Databricks SQL plan;
- assess legacy catalog inventory against policy;
- preserve a clear creation, grant and monitoring record;
- reject incompatible or drifted state;
- provide an analyst-friendly request experience.

### Non-functional requirements

| Area | Expected behavior |
|---|---|
| Security | least-privilege access, separate identities and regulated isolation |
| Reliability | retry, reconciliation, idempotency and partial-failure handling |
| Auditability | authenticated requester, policy revision, approval and before/after state |
| Governance | mandatory controls cannot be bypassed by lifecycle or warning |
| Operability | drift detection, ownership, lifecycle and cleanup |
| Cost | direct storage and compute attribution plus documented shared allocations |
| Usability | first-attempt success, actionable errors and low provisioning latency |

## Scope

### Included in the prototype

- YAML contract and duplicate-key detection;
- policy validation;
- derived target planning;
- managed Delta SQL generation;
- local SQLite table creation;
- simulated reader and writer grants;
- monitoring metadata and audit events;
- identical-request idempotency;
- drift rejection;
- legacy inventory assessment;
- loopback-only analyst form;
- unit and CLI tests.

### Not included in the prototype

The prototype does not implement:

- live Databricks or AWS execution;
- Unity Catalog authentication or grants;
- IAM/KMS/network isolation;
- actual catalog or workspace provisioning;
- protected policy repositories;
- human approval workflows;
- a dynamic controlled table creator;
- automated cleanup;
- migration automation;
- live lineage or cost metering;
- compliance evidence storage.

## System context

```mermaid
flowchart LR
    E[Engineer] -->|YAML request| G[Protected Git]
    A[Analyst] -->|Guided request| F[Local Analyst Form]
    F --> P[Provisioning API]
    G --> P
    P --> V[Validate request]
    V --> Q[Trusted policy and identity registry]
    P --> PLAN[Generate plan or reject]
    PLAN --> CI[Protected CI / approval]
    CI --> AP[Provisioning executor]
    AP --> UC[Databricks Unity Catalog]
    AP --> S3[AWS managed storage]
    AP --> AUDIT[Audit and monitoring]
    UC --> DATA[Lakehouse tables]
```

The current runnable implementation replaces the protected policy registry,
CI, Databricks executor and cloud boundaries with local policy YAML and SQLite.
This design gives the project a production target while keeping the prototype
safe and repeatable.

## Logical components

### 1. Request contract

The API uses `api_version: v1` to make request behavior explicit and allow
future compatibility policies.

A request contains:

- table name;
- product and domain;
- environment;
- business owner;
- cost center;
- classification;
- description;
- column definitions;
- reader and writer principals;
- optional descriptive metric labels.

The request does not accept arbitrary storage locations or execution identities.
Those values must be derived from trusted policy.

Example:

```yaml
api_version: v1
table:
  name: loan_applications
  product: regulated
  domain: lending
  environment: prod
  owner: lending_engineering
  cost_center: CC1001
  classification: restricted
  description: Customer loan applications
  columns:
    - name: application_id
      type: STRING
      nullable: false
  access:
    readers: [lending_analysts]
    writers: [lending_pipeline_sp]
```

### 2. Policy engine

The policy engine validates the complete request before planning.

It checks:

- allowed product, environment and domain;
- owner and cost-center authorization;
- classification policy;
- requested principals;
- identifier and SQL-type safety;
- duplicate or unsupported fields;
- column sensitivity;
- catalog reuse.

For the starter policy, `regulated/prod/lending` maps to the regulated
production catalog and workspace. `consumer/prod/analytics` maps to the legacy
consumer catalog and workspace.

Product and domain policies must explicitly permit:

- owner and cost-center combinations;
- the requested classification;
- reader principals;
- writer principals.

Unknown values fail closed rather than receiving a best-effort default.

### 3. Planner

The planner combines the validated request with product/environment settings
and produces:

- target catalog;
- target schema;
- table name;
- workspace;
- table format and type;
- storage designation;
- business and technical ownership;
- audit profile;
- execution identity;
- generated catalog, schema and table statements;
- warnings describing what was not verified.

The generated table is a managed Delta table. The SQL is proposed because the
prototype has no live Databricks connection.

### 4. Provisioning executor

In production, a protected executor should:

1. revalidate the approved request;
2. inspect actual state;
3. serialize operations that can conflict;
4. apply catalog, schema, table and grant operations;
5. verify effective grants and table properties;
6. reconcile partial failures;
7. persist the actual result.

The executor must not assume that DDL success means that all access changes
completed successfully.

### 5. Legacy assessment

A legacy product request requires a supplied catalog inventory snapshot.

The assessment reports:

- `no_issues_in_checked_fields`;
- `non_compliant`;
- `unknown`;
- explicit findings and remediation suggestions.

It checks owner, cost center, classification and supplied access. It does not
prove effective or inherited grants, storage isolation, lineage, costs or total
catalog completeness.

An existing finding does not block a policy-compliant new request. The legacy
asset should be addressed, migrated or explicitly governed through an approved
exception process.

### 6. Analyst interface

The analyst form is a thin UI over the same policy and planner functions.
Its purpose is to prevent:

- arbitrary target names;
- unapproved owners or principals;
- malformed SQL types;
- invalid classification combinations;
- accidental bypass of policy.

The form is loopback-only and is not a production identity or security service.

## Policy decision flow

```mermaid
flowchart TD
    R[Receive request] --> S[Validate schema and syntax]
    S --> O[Resolve product, domain and environment]
    O --> P[Compare with trusted policy]
    P --> C{Mandatory controls pass?}
    C -->|No| D[Deny request with reason]
    C -->|Yes| Q{High risk or destructive?}
    Q -->|Yes| I[Independent review]
    I -->|Approved| A[Plan and apply]
    I -->|Rejected| D
    Q -->|No| A
    A --> V[Verify state and grants]
    V -->|Mismatch| RER[Reconcile or restrict access]
    V -->|Verified| OK[Record success and audit]
```

Standard requests should follow the shortest safe path. Sensitive access
expansion and destructive changes require independent review. Missing
classification or policy evidence fails closed until authorized evidence exists.

## Isolation model

Separate identities and boundaries are preferred for different products and
risk levels.

| Concern | Standard/legacy | Regulated |
|---|---|---|
| Workspace | product-specific workspace | regulated workspace |
| Catalog | policy-derived legacy catalog | separate regulated catalog |
| Storage | governed legacy boundary | regulated storage boundary |
| Provisioning identity | scoped provisioner | separate regulated provisioner |
| Runtime identity | pipeline-specific identity | separate regulated pipeline identity |
| Audit profile | standard | regulated |

Catalog separation is only a policy naming rule until AWS accounts, metastore,
IAM, KMS, network, storage credentials and workspace bindings are verified.

## Lifecycle model

### Stable CDC staging

Provision a stable stage once with an explicit contract. Runtime jobs should
use DML such as `MERGE` or `INSERT OVERWRITE`; they should not repeatedly issue
table DDL.

Use:

- run or client identifiers for shared persistent stages;
- serialization for fixed stages;
- replay-safe storage for failed batches;
- watermark advancement only after successful merge;
- lifecycle and legal-hold-aware cleanup.

### Dynamic staging

Dynamic objects should inherit an approved processing envelope:

- owner;
- cost center;
- maximum sensitivity;
- approved sources;
- destination;
- runtime identity;
- expiry.

For restricted or regulated data, a controlled creator can validate each
runtime request and retain ownership. The creator grants only the runtime
permissions required for that run.

Runtime code should not receive broad CREATE TABLE and GRANT privileges.

### Analyst exploration

Analysts may explore session or sandbox objects under source, compute and export
controls. Permanent reporting assets use the same contract and policy as
engineered tables.

## Failure and recovery design

### Partial creation

Catalog, schema, table and grant operations are not inherently atomic across
Unity Catalog and the provisioning application.

On partial failure:

1. keep access restricted;
2. persist the partial operation;
3. inspect actual state;
4. retry missing operations;
5. verify effective privileges;
6. reconcile or retain the record for review.

Do not blindly drop a populated table or release access before verification.

### Retry and idempotency

The local prototype:

- creates tables and grant records atomically in SQLite;
- makes an identical request a no-op;
- rejects changed definitions or monitoring state;
- does not silently migrate existing state.

Production systems require a revalidation of the approved request immediately
before apply so that policy and actual state cannot change unnoticed.

### Drift

Drift sources include:

- direct DDL;
- changed ownership or grants;
- schema evolution;
- workspace rebinding;
- storage-credential changes;
- unmanaged objects;
- changed inventory or policy.

Drift should be scanned, reported, prioritized and reconciled through an
approved process.

## Security model

The prototype is not a security boundary.

Production controls should include:

- protected policy and identity repositories;
- authenticated requester identity;
- separate provisioning and runtime identities;
- restricted direct DDL privileges;
- Unity Catalog access controls;
- storage and network boundaries;
- IAM and KMS separation;
- durable audit logs;
- drift and unmanaged-object detection.

Access inheritance must be considered. Granting table access is not enough if
storage credentials or inherited privileges permit broader access.

## Cost model

Exact table-level compute attribution is often not observable if shared
compute serves multiple teams and tables.

The defensible cost model is:

- directly measure storage;
- attribute direct compute where observable;
- allocate shared compute using documented, stable drivers;
- display unattributed cost separately;
- publish the allocation assumptions;
- let leadership decide whether dedicated compute is worth the cost.

Table ownership metadata does not by itself measure cost.

## Key trade-offs

| Option | Benefit | Trade-off |
|---|---|---|
| Manual SQL | fastest initial execution | bypasses governance and creates drift |
| Ticket workflow | human control | slow and difficult to scale |
| Terraform/DABs alone | infrastructure and deployment standardization | may not implement business-facing policy |
| Shared policy library | consistent validation across users and jobs | requires protected ownership and versioning |
| Standard auto-approve | low latency | must be backed by strong mandatory controls |
| Independent review | stronger control | increases approval delay |
| Dedicated isolation | clear data boundaries | higher cost and lower utilization |

Native Databricks and AWS capabilities should be reused. The custom library
should remain small and focus on business intent, risk and reconciliation.

## Metrics

Success should be measured across product and lifecycle segments:

- provisioning lead time;
- first-attempt success;
- adoption;
- support burden;
- approval delay;
- compliance-drift age;
- unauthorized-access incidents;
- migration progress;
- spend-attribution coverage;
- reconciliation failures.

## Implementation phases

### Phase 1: contract and policy

- inventory supported products and domains;
- validate policy ownership;
- version request and policy contracts;
- protect policy changes through review.

### Phase 2: pilot

- onboard one standard product;
- onboard one regulated product;
- integrate CI validation;
- implement plan review and approval.

### Phase 3: execution

- provision infrastructure;
- execute scoped DDL;
- apply and verify grants;
- retain protected audit evidence;
- reconcile partial failures.

### Phase 4: migration

- inventory legacy assets;
- address serious violations;
- adopt contracts without unnecessary recreation;
- migrate notebook and dbt DDL;
- revoke bypass privileges.

### Phase 5: optimization

- dynamic controlled staging;
- automated cleanup;
- lineage integration;
- measured cost allocation;
- drift and compliance automation.

## Prototype walkthrough

### Start

```powershell
python -m pip install -e .
python -m unittest discover -s tests -v
```

### Generate a plan

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml
```

### Apply locally

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --apply-local --actor alice
python -m lakehouse_planner examples\financial_transactions.yaml --show-monitoring
```

### Check local access

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --check-access lending_analysts --action read
python -m lakehouse_planner examples\financial_transactions.yaml --read-local lending_analysts
```

### Assess legacy inventory

```powershell
python -m lakehouse_planner examples\consumer_table.yaml --legacy-inventory examples\legacy_inventory.yaml
```

### Start the analyst form

```powershell
python -m lakehouse_planner.web_server --legacy-inventory examples\legacy_inventory.yaml
```

Open `http://127.0.0.1:8765`. Stop with `Ctrl+C`.

## Interview defense

### Why not allow runtime `CREATE TABLE` everywhere?

The runtime identity would become the object creator and potentially inherit
owner-style grant capabilities. For sensitive or regulated data, a controlled
creator should validate and create only within an approved processing envelope.

### What if classification is incorrect?

Classification declarations are not proof. Source permissions, lineage,
discovery and maximum applicable source sensitivity should inform the effective
classification. Unknown or conflicting evidence should block declassification.

### What if CREATE succeeds and GRANT fails?

Keep access restricted, persist the partial failure and reconcile actual state.
Retry missing grants and verify them before the asset is released.

### What if a stage is overwritten after a failed run?

Use run-specific or serialized staging. Advance watermarks only after successful
merge and preserve failed data until replay or retention policy permits cleanup.

### What if dbt or analysts need additional flexibility?

Reuse compatible preprovisioned targets or approved materializations. Session
and sandbox objects should have separate, enforced controls. Permanent assets
should follow the provisioning contract.

### What is the main limitation of this prototype?

It validates application behavior and demonstrates state handling. It does not
demonstrate cloud security, Databricks authorization or regulatory compliance.
Every local result must be presented with that boundary.

## Conclusion

Meridian is a proposal for a shared, declarative provisioning layer:

- one request contract;
- one policy engine;
- separate interfaces;
- separate risk boundaries;
- protected execution;
- verified state;
- durable ownership and audit evidence.

The prototype proves that this model can be implemented as a safe, testable
foundation. Production implementation requires trusted policy, Databricks and
AWS integration, identity separation, reconciliation and monitoring.

## Supporting documents

- [DESIGN.md](DESIGN.md) — proposed architecture and detailed design rationale
- [README.md](README.md) — installation and interview commands
- [STAGING.md](STAGING.md) — stable and dynamic staging decisions
- [INTEGRATION.md](INTEGRATION.md) — integration boundaries
- [INTERVIEW.md](INTERVIEW.md) — short ready-to-speak answers
