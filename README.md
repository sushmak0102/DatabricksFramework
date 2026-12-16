# Meridian Lakehouse Table Provisioning

Meridian is a Python prototype for policy-checked lakehouse table requests. It gives engineers a YAML/CLI workflow and analysts a local browser form, while both paths use the same validation and planning logic.

The prototype:
- validates a versioned `v1` YAML request;
- derives catalog, schema, workspace, ownership and audit settings from policy;
- produces proposed Databricks SQL for a managed Delta table;
- optionally demonstrates creation, grants and monitoring in isolated local SQLite databases;
- assesses a supplied legacy inventory snapshot and reports policy findings.

This is a prototype, not a Databricks or security implementation. It does not execute SQL, grant Unity Catalog access, authenticate users, isolate cloud storage or record compliance evidence.

## Interview pitch

> Meridian is a shared declarative provisioning library for Databricks and AWS. Engineers submit versioned YAML through protected Git and CI; analysts use a guided request. Both flows pass through the same policy engine. Terraform can establish infrastructure, Databricks Asset Bundles can deploy workloads, and Unity Catalog plus IAM would enforce access in production. The local prototype proves validation, planning, idempotency and audit behavior using SQLite, while clearly separating those demonstrations from real cloud controls.

## Architecture

```mermaid
flowchart TD
    E[Engineer: YAML / CLI] --> G[Protected Git contracts]
    A[Analyst: guided form] --> G
    G --> P[Validate / classify / authorize / plan]
    R[Protected policy and identity registry] --> P
    P -->|Standard| APPLY[Apply / verify]
    P -->|Sensitive or destructive| REVIEW[Independent review] --> APPLY
    P -->|Prohibited| DENY[Fail closed]
    APPLY --> L[Legacy boundary]
    APPLY --> S[Regulated boundary]
    L --> D[Legacy workspace / catalog / storage]
    S --> DD[Regulated workspace / catalog / storage]
    PIPE[Scoped pipeline identity] --> D
    PIPE --> DD
```

For the current implementation, the arrow from validation to apply stops at a local SQLite simulator. The proposed production architecture and its boundaries are described in [DESIGN.md](DESIGN.md).

## Repository map

| Area | Purpose |
|---|---|
| [policies.yaml](policies.yaml) | Starter policy: products, environments, domains, owners, cost centers, classifications and principals |
| [examples/financial_transactions.yaml](examples/financial_transactions.yaml) | Valid regulated/restricted example |
| [examples/consumer_table.yaml](examples/consumer_table.yaml) | Valid legacy/internal example |
| [examples/legacy_inventory.yaml](examples/legacy_inventory.yaml) | Unverified demonstration inventory snapshot |
| [lakehouse_planner/planner.py](lakehouse_planner/planner.py) | YAML validation, policy checks, legacy assessment and SQL plan generation |
| [lakehouse_planner/simulator.py](lakehouse_planner/simulator.py) | Atomic SQLite creation, simulated grants, metadata, audit events and drift rejection |
| [lakehouse_planner/web_server.py](lakehouse_planner/web_server.py) | Loopback-only analyst form |
| [lakehouse_planner/__main__.py](lakehouse_planner/__main__.py) | CLI entry point |
| [tests/](tests) | Unit and CLI coverage |

## Install

Requires Python 3.10 or later. Run from the repository root.

```powershell
python -m pip install -e .
```

Verify the setup:

```powershell
python -m unittest discover -s tests -v
```

## Step-by-step interview demo

Use these steps in order. They show increasing depth without implying that the local prototype is production Databricks.

### 1. Explain the problem

The organization has legacy and regulated products, multiple creation paths, inconsistent ownership and no single way to produce least-privilege access or audit evidence.

The goal is not to replace Databricks. It is to make one policy-checked and traceable route easier than ad hoc SQL:

1. capture business intent;
2. validate against policy;
3. derive platform configuration;
4. require review only when risk warrants it;
5. apply and verify;
6. retain ownership and audit evidence.

### 2. Show the request

Open [examples/financial_transactions.yaml](examples/financial_transactions.yaml).

Point out:
- `api_version: v1` makes the contract explicit;
- product and environment map to a policy-defined catalog and workspace;
- domain becomes the schema;
- owner and cost center establish accountability;
- classification and column classifications express sensitivity;
- reader/writer groups are the requested roles;
- metrics are descriptive labels, not observed metrics or costs;
- caller-supplied storage paths and execution identities are not accepted.

Generate the plan:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml
```

The result contains derived settings, table metadata, requested access and proposed SQL. It prints `"mode": "plan_only"` and `"execution": "not_available"` because no live Databricks connection exists.

### 3. Explain the policy boundary

Open [policies.yaml](policies.yaml).

The planner validates:
- allowed product, environment and domain;
- owner and cost-center pairing;
- classification;
- reader and writer principals;
- supported SQL types and nullability;
- column sensitivity;
- unique names and no duplicate YAML keys;
- catalog reuse across product/environment pairs.

Validation occurs before a plan is returned. Any unknown or disallowed value fails closed. Policy is illustrative and is not approved company policy.

### 4. Demonstrate a policy rejection

Create a temporary copy or use Python to change the reader principal to an unapproved consumer group. The CLI should return no JSON plan and a nonzero exit code.

```powershell
@'
import copy
import yaml

with open("examples/financial_transactions.yaml", encoding="utf-8") as f:
    request = yaml.safe_load(f)
request["table"]["access"]["readers"] = ["consumer_analysts"]
with open("rejected_request.yaml", "w", encoding="utf-8") as f:
    yaml.safe_dump(request, f)
'@ | python
python -m lakehouse_planner rejected_request.yaml
```

Expected result: planning fails because `consumer_analysts` is not approved for the regulated lending domain.

Clean up the temporary file after the interview:

```powershell
Remove-Item rejected_request.yaml
```

### 5. Apply locally

Create a real SQLite table and local metadata/grant records:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --apply-local --actor alice
```

Repeat the exact command:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --apply-local --actor alice
```

The second run is unchanged rather than creating or auditing duplicate events. The simulator also rejects drift; it does not mutate the existing definition.

Show monitoring and events:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --show-monitoring
```

The output is demonstration metadata and a creation/grant event sequence. The actor is an unverified label, not authentication.

### 6. Demonstrate least-privilege behavior

Allowed reader:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --check-access lending_analysts --action read
```

Denied reader:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --check-access consumer_analysts --action read
```

The denied command returns exit code `3`.

Read through the simulated grant check:

```powershell
python -m lakehouse_planner examples\financial_transactions.yaml --read-local lending_analysts
```

This is not Unity Catalog authorization. SQLite is an application demonstration and can be bypassed by direct filesystem or database access.

### 7. Demonstrate legacy inventory assessment

Legacy requests require an inventory snapshot:

```powershell
python -m lakehouse_planner examples\consumer_table.yaml
python -m lakehouse_planner examples\consumer_table.yaml --legacy-inventory examples\legacy_inventory.yaml
```

The first command fails because legacy requests require inventory evidence. The second produces a plan and a table-by-table report for ownership, cost center, classification and supplied access findings.

Explain that this is a snapshot assessment, not a live catalog scan. It does not establish completeness, effective or inherited grants, storage security, lineage or actual costs.

### 8. Show the analyst workflow

Start the loopback-only form:

```powershell
python -m lakehouse_planner.web_server --legacy-inventory examples\legacy_inventory.yaml
```

Open `http://127.0.0.1:8765`.

Walk through:
1. select product, environment and domain;
2. enter owner, cost center and classification;
3. enter table name, description and columns;
4. add optional reader/writer principals;
5. create in the local simulator;
6. correct an actionable validation error and resubmit.

Stop the server with `Ctrl+C`.

The form uses a host/origin check and an in-memory CSRF token. It is for local evaluation only: it has no login or verified identity and must not be exposed to a network or used with sensitive data.

### 9. Explain production execution

Do not describe the prototype as executing Databricks. In production:

1. protected policy and identity registries provide trusted values;
2. protected CI validates the approved revision and plans against actual state;
3. separate identities perform provisioning, deployment and runtime work;
4. standard requests can be applied automatically;
5. sensitive access expansion or destructive changes require independent review;
6. Terraform provisions infrastructure and DABs deploys workloads;
7. Unity Catalog, IAM and storage boundaries enforce access;
8. the executor verifies effective grants and reconciles partial failures;
9. protected audit storage records the authenticated requester, policy version, approvals and before/after state.

## Lifecycle and staging interview answer

### Stable staging

Stable CDC staging tables are provisioned once with an explicit contract. Subsequent pipeline writes use DML such as `MERGE` or `INSERT OVERWRITE`, not repeated DDL.

For a failed batch:
- keep work isolated or run-specific;
- serialize fixed-stage runs;
- advance the watermark only after a successful merge;
- retain failed/replayable data according to the lifecycle policy.

An overwrite is not physical deletion.

### Dynamic staging

Dynamic sensitive work objects inherit an approved processing envelope: owner, cost center, source and destination boundaries, maximum sensitivity, execution identity and expiry.

For restricted or regulated work, a controlled creator validates each request, retains ownership and grants only required runtime access. This avoids a human ticket for every run while preventing runtime code from becoming a privileged owner.

Lower-risk direct `CREATE TABLE` delegation is possible only after explicitly accepting creator-ownership and grant risks.

### Analytical exploration

Analysts can use session or sandbox objects under source, compute and export controls. Permanent reporting assets use guided contracts and reproducible SQL. Reporting SQL should run under a scoped runtime identity, not the privileged provisioner.

## Failure and migration behavior

### Partial create/grant failure

DDL and grants are not atomic. A production executor must:
- keep access restricted after a partial create;
- persist the failure;
- inspect actual state;
- retry missing steps;
- verify effective grants;
- reconcile rather than blindly drop populated objects.

### Existing objects

The generated SQL uses `IF NOT EXISTS`. Without a live connection it cannot detect schema drift or existing settings.

The simulator handles drift explicitly: an identical retry is unchanged, while changed definitions, local schema, metadata or grants are rejected. It does not migrate or alter them.

### Legacy onboarding

1. inventory existing assets and effective grants;
2. prioritize serious violations;
3. adopt contracts without recreating safe assets;
4. enforce policy for new assets;
5. migrate workloads and notebook/dbt DDL;
6. revoke bypass privileges after testing.

## Pushback: table-level cost

The project should not claim exact per-table compute billing unless dedicated compute and cost data can support it.

A defensible answer is:
- measure storage directly;
- attribute runnable jobs or direct compute where observable;
- allocate shared compute using documented, stable drivers;
- publish an unattributed bucket;
- make the allocation method and assumptions visible.

Dedicated compute can improve attribution but generally lowers utilization and increases cost.

Before rollout, leadership should also clarify regulated isolation requirements and evidence retention periods.

## Request and validation reference

The versioned request has this shape:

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
  metrics:
    refresh_frequency: daily
  columns:
    - name: application_id
      type: STRING
      nullable: false
  access:
    readers: [lending_analysts]
    writers: [lending_pipeline_sp]
```

Names and principal IDs:
- lowercase identifiers;
- begin with a letter;
- contain letters, digits or underscores;
- maximum 128 characters.

Cost centers allow uppercase letters, digits, hyphens and underscores.

Supported column types:
- `STRING`, `BOOLEAN`;
- `TINYINT`, `SMALLINT`, `INT`, `BIGINT`;
- `FLOAT`, `DOUBLE`;
- `DATE`, `TIMESTAMP`, `BINARY`;
- `DECIMAL(precision,scale)`;
- decimal precision 1–38 and scale 0–precision.

Sensitivity order is `internal`, `confidential`, `restricted`. A column cannot be more sensitive than its table.

Unknown fields are rejected. The older flat request format is not supported.

## Important limitations

This repository is not:
- a Databricks executor;
- a Unity Catalog policy engine;
- an identity or authentication system;
- a cloud security boundary;
- a billing or cost measurement system;
- a trusted audit system;
- a migration tool.

Local policy and SQLite files can be edited or bypassed. The SQL is only a proposal. The plan's workspace, technical owner, execution identity, storage and audit profile are desired settings, not verified Databricks resources.

The SQL does not create access grants. Catalog creation does not provision or verify managed storage.

## 15-minute interview script

| Time | Talk track |
|---|---|
| 0–2 min | State the problem and why a shared policy/contract layer is needed |
| 2–5 min | Draw or explain the architecture and show the request/policy split |
| 5–8 min | Run the valid plan and explain derived settings and SQL |
| 8–10 min | Show a rejection, local apply and idempotent retry |
| 10–11 min | Show read authorization and monitoring |
| 11–13 min | Explain legacy assessment and legacy/product isolation |
| 13–15 min | Defend staging, partial-failure handling and cost attribution |

## Success measures

- provisioning lead time;
- first-attempt success rate;
- adoption by product;
- policy and inventory drift age;
- support burden;
- independent review delay;
- unauthorized-access incidents;
- migration progress;
- spend-attribution coverage.

## Related documents

- [SYSTEM_DESIGN_CASE_STUDY.md](SYSTEM_DESIGN_CASE_STUDY.md) - polished system-design handout for interviewer presentation
- [DESIGN.md](DESIGN.md) — proposed architecture, enforcement, lifecycle, trade-offs and exceptions
- [STAGING.md](STAGING.md) — staging lifecycle guidance
- [INTEGRATION.md](INTEGRATION.md) — integration and current boundaries
- [INTERVIEW.md](INTERVIEW.md) — additional ready-to-speak answers
