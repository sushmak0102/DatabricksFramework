# Lakehouse provisioning design

## Context and decision

Meridian needs self-service for engineers and analysts without treating an
informal request as a security boundary. Engineers can use a versioned YAML
request and CLI; analysts can use a local browser form with policy-driven
choices. Both use the same validation and local SQLite simulator. The CLI can
also show SQL proposed for Databricks Unity Catalog. Neither path deploys to
Databricks.

## 1. Current architecture: local validation and evaluation

```mermaid
flowchart TD
    ENG["Engineer"] --> Y["YAML table request"]
    Y --> CLI["Python CLI"]
    ANALYST["Analyst"] --> FORM["Browser form"]
    FORM --> SERVER["Loopback-only local form server"]
    P["Local example policies.yaml"] --> SERVER
    P --> CLI
    I["Legacy inventory YAML: required for legacy requests"] -.-> CLI
    I -.-> SERVER
    CLI --> V["Validate request and derive target"]
    SERVER --> V
    V -->|"Legacy only"| REPORT["Snapshot findings and remediation report"]
    V --> PLAN["JSON plan and proposed Databricks SQL"]
    V -->|"CLI apply-local or form submission"| SIM["SQLite simulator"]
    SIM -->|"Local success or actionable error"| FORM
    ACTOR["User-supplied actor label"] --> SIM
    SIM -->|"Local transaction"| LEGACYDB
    SIM -->|"Local transaction"| REGDB

    subgraph LEGACYDB["Consumer product/environment SQLite file"]
        LT["Local data tables and simulated grants"]
        LM["Monitoring metadata and audit events"]
    end
    subgraph REGDB["Regulated product/environment SQLite file"]
        RT["Local data tables and simulated grants"]
        RM["Monitoring metadata and audit events"]
    end

    Q["CLI access check or read"] -->|"Simulated grant lookup"| LEGACYDB
    Q -->|"Simulated grant lookup"| REGDB
    SHOW["CLI show-monitoring"] --> LEGACYDB
    SHOW --> REGDB
```

Only the selected product/environment file is used for a request. The
monitoring metadata and events are SQLite tables inside that file; the
monitoring catalog name is a label, not a Unity Catalog. The generated SQL is
a proposal and is not executed against Databricks.

The form runs on the local machine and submits directly to the simulator. The
server supplies any configured legacy snapshot; analysts do not edit YAML.
Validation failures remain visible in the form so the analyst can correct and
resubmit without losing entries. Host/origin and per-server token checks reduce
cross-origin requests, but the form has no user authentication or authorization.
It is for trusted local evaluation only, not a shared or production web service.

In the simulator, product/environment state is stored in separate files. The
monitoring catalog is a logical name, with metadata in the corresponding
SQLite file. `--actor` and principal names are unverified inputs; a user with
filesystem access can bypass or change everything. This is a demonstration,
not isolation, authenticated access or compliance evidence.

## Controls and demonstrated behavior

- **Enforced in the local flow:** Validate product, environment, domain,
  owner/cost-center pair, classification and requested groups. Reject
  unapproved access and caller-supplied storage or execution identity. A
  simulated read is denied unless its supplied principal has a reader grant.
  Create the local table, monitoring metadata, grants and creation/grant events
  in one SQLite transaction. Reject mismatched definitions, local schema,
  metadata or grants on retry; an identical retry is a no-op.
- **Not enforced in Databricks:** There is no live executor, authenticated
  identity, Unity Catalog grant, verified storage separation, actual audit
  export or automatic cost collection. Local labels and events are editable.
  Legacy assessment only checks supplied snapshots; its coverage and freshness
  are unknown. Existing manual/ingestion/dbt paths can bypass this prototype.
- **Monitoring:** Each simulated creation records the claimed creator, time,
  target, purpose, owner, cost center, classification, columns and optional
  user-provided metric labels. Events record table creation and each grant;
  no table or grant changes are supported yet. Do not place sensitive customer
  data in descriptions or labels. The local simulator neither measures costs
  nor records denied attempts.

For cost reporting in a real deployment, join historical ownership and cost
center mappings to measured storage usage and to billing and workload telemetry.
Allocate shared compute using an agreed, documented driver such as workload
runtime or usage attributed to a tagged job; mark shared and unattributable
costs explicitly rather than claiming precise per-table spend. Define the
allocation period, treatment of shared queries and ownership changes with
Finance. The current prototype collects none of these measurements.

## 2. End-to-end Databricks architecture (proposed, not deployed)

The following is a target design, **not functionality available today**.
The boundaries, permissions and implementation choices must be verified
against the organization's regulatory and operational requirements.

```mermaid
flowchart TD
    ANALYST["Analyst"] --> FORM["Authenticated analyst form"]
    ENGINEER["Engineer"] --> YAML["YAML and CI"]
    FORM --> ENTRY["Authenticated provisioning API"]
    YAML --> ENTRY
    PIPES["dbt and ingestion pipelines"] --> ENTRY
    ID["Enterprise identity and groups"] --> ENTRY
    ENTRY --> VALIDATE["Validate request and derive target"]
    POLICY["Protected, versioned policies"] --> VALIDATE
    VALIDATE -->|"Standard compliant request"| ORCH["Provisioning service and durable operation state"]
    VALIDATE -->|"Exception request"| REVIEW["Owner and security approval"]
    REVIEW -->|"Approved"| ORCH
    ORCH -->|"Reconcile, then execute"| RID["Regulated service identity"]
    ORCH -->|"Reconcile, then execute"| LID["Consumer service identity"]

    subgraph REG["Regulated boundary"]
        direction TB
        RW["Regulated Databricks workspace"]
        RC["Unity Catalog: regulated data catalog and grants"]
        RS["Regulated S3 managed storage"]
        RM["Regulated monitoring catalog and metadata"]
        RW --> RC --> RS
    end

    subgraph LEG["Legacy boundary"]
        direction TB
        LW["Consumer Databricks workspace"]
        LC["Unity Catalog: consumer data catalog and grants"]
        LS["Consumer S3 managed storage"]
        LM["Consumer monitoring catalog and metadata"]
        LW --> LC --> LS
        LC --> SCAN["Inventory and compliance assessment"]
        SCAN --> REPORT["Remediation report to owners"]
    end

    POLICY -.-> SCAN
    RID --> RW
    LID --> LW
    ORCH -->|"Write and reconcile after apply"| RM
    ORCH -->|"Write and reconcile after apply"| LM
    RC -->|"Platform audit events"| AUDIT["Protected audit pipeline and retained S3 logs"]
    LC -->|"Platform audit events"| AUDIT
    ORCH -->|"Requester, operation and outcome"| AUDIT
    ORCH --> RESULT["Submission status and actionable errors"]
    RESULT --> FORM
    COST["Billing, storage and workload telemetry"] --> RALLOC["Regulated cost allocation"]
    COST --> LALLOC["Consumer cost allocation"]
    RM --> RALLOC
    LM --> LALLOC
    RALLOC -->|"Approved aggregates only"| FINANCE["Finance reporting"]
    LALLOC -->|"Approved aggregates only"| FINANCE
    ID -->|"Authorized data access"| RW
    ID -->|"Authorized data access"| LW
```

Each boundary's identity and storage permissions must prevent access to the
other boundary; separate boxes or catalogs alone do not provide that guarantee.
Monitoring writes happen after provisioning and require retry and reconciliation
on partial failure; the form must report pending or partial failure rather than
premature success. Users can correct validation errors and resubmit. Cost
allocation consumes measured telemetry rather than treating user-provided
metric labels as actual costs.

Use Databricks on AWS with Unity Catalog, protected versioned policies, an
authenticated request service/CI workflow and a narrowly privileged
provisioning identity. Restrict direct table creation and grants to prevent
other tools bypassing policy; integrate dbt and ingestion by invoking the same
workflow. Use separate regulated and consumer workspaces/catalogs and
appropriately isolated S3 managed locations, IAM roles, encryption and network
boundaries. Verify actual inherited permissions and storage settings, and
apply minimum catalog/schema usage plus table-level privileges. Limit access
to regulated monitoring metadata as carefully as the data itself.

Capture authenticated requester, service identity, policy version, before and
after definitions, creation and grants via platform audit logs and a durable,
access-controlled event pipeline. Export logs with retention and integrity
controls, for example to an appropriately configured S3 audit destination.
Maintain a separate monitoring catalog per boundary and environment. Databricks
table creation and monitoring writes are not assumed to be one transaction:
use durable operation state, idempotency, retries and reconciliation, and
surface partial failure rather than reporting full success. Recheck existing
objects and effective grants before and after changes. Establish who can make,
approve and review changes before enabling execution.

## Trade-offs, exceptions and open question

YAML supports engineer automation and version control, while the local form
reduces analyst friction without creating a separate rules engine. Direct
manual SQL is faster but bypasses controls; a production portal and live
integration are beyond this prototype.
Exceptional requirements should create a time-limited, documented request
approved by the data owner and security/compliance, with explicit policy
changes and audit evidence; no exception workflow is implemented here.
Schema migrations, real identity and access enforcement, ingestion/dbt
integration, monitoring ingestion, measured costs and a production deployment
remain out of scope.

**Question to clarify:** What does regulated/legacy separation mean for the
applicable regulation: separate catalogs and storage, separate cloud accounts,
or stronger organizational and network isolation? The answer changes the
architecture, evidence required, operational burden and cost.
