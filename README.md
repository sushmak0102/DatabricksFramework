# Lakehouse table planner

A Python prototype for Databricks Unity Catalog. It validates a YAML request,
prints a Databricks SQL plan, and can simulate creation, access and monitoring
locally using SQLite. Engineers can use YAML and a CLI; analysts can use a
local browser form. It does not connect to Databricks or execute its SQL.

## Project request and development history

The assignment is to provide self-service lakehouse table provisioning for a
legacy consumer product and a regulated product, with traceable ownership and
cost, least-privilege access, audit evidence and separation of regulated data.
The final submission should include a runnable example, a README, a 1–2 page
design note, and one question challenging an underspecified requirement.

1. **Initial engine request:** The requested first step was a Python run engine
   that reads table creation details from YAML, validates them against policy,
   and generates a plan for catalog, schema and table creation. Further
   Databricks functionality would come later. For this phase, the user chose
   **plan only** and illustrative starter policies rather than live execution.
2. **Request format update:** The user supplied a versioned table request with
   product, domain, environment, owner, cost center, classification, description,
   columns and reader/writer access. The requested design derives workspace,
   catalog, managed Delta storage, identities and audit profile from platform
   policy rather than accepting arbitrary storage paths or credentials.
   The [example request](examples/financial_transactions.yaml) reflects the
   provided loan applications example.
3. **Documentation request:** Record these requests and the resulting changes
   here. A system design and architecture diagram are to be produced at the end
   of    the task.
4. **Legacy assessment request:** Check new requests against policy and assess
   existing legacy catalog tables, reporting violations for owners to fix. The
   user chose a local inventory and plan-only operation for now; findings in
   unrelated existing tables do not block a policy-compliant new request.
5. **Monitoring and priority adjustments:** Add local simulated creation,
   access checks, creator and grant events, monitoring metadata, drift
   detection, and documentation of isolation and cost attribution. The user
   chose local simulation rather than Databricks execution, rejection of
   changes, and optional user-supplied metric labels.
6. **Architecture diagrams:** Document the current local validation setup and
   a separate proposed end-to-end Databricks-on-AWS architecture.
7. **Analyst workflow:** Add a form so analysts can enter table details, submit,
   see success or actionable errors, correct mistakes and resubmit. Engineers
   retain the YAML and CLI workflow; both paths use the same policy engine.

### Changes implemented so far

- Added YAML validation, example policies and a CLI that produces a JSON plan
  containing Databricks SQL for catalog, schema and table creation.
- Switched from the original flat request to the versioned table request.
  Policy now maps product/environment to the target catalog and workspace, and
  domain to schema; it also validates owner, cost center and requested access.
- Added example-based tests and documented which derived settings are not yet
  enforced. The prototype does not execute Databricks SQL or grant actual access.
- Added a local legacy inventory report with per-table findings and suggested
  remediation, and a request-policy status on successful plans.
- Added a local SQLite simulator with isolated per-product state files,
  simulated grants, a monitoring metadata table, creation/grant events and
  drift rejection. These are demonstrations, not production security controls.
- Added a browser form with policy-driven choices and a loopback-only local
  server. Submission calls the same simulator and returns errors without
  discarding entered details.

See the [design note and architecture diagrams](DESIGN.md) for enforcement
boundaries, trade-offs, exceptions and a potential AWS deployment.

## Run

From this directory with Python 3.10 or later:

```powershell
python -m pip install -e .
# Generate a plan only.
python -m lakehouse_planner examples\financial_transactions.yaml
# Create the example in a local simulator and view its monitoring record.
python -m lakehouse_planner examples\financial_transactions.yaml --apply-local --actor alice
python -m lakehouse_planner examples\financial_transactions.yaml --show-monitoring
# Demonstrate an allowed read and a denied read.
python -m lakehouse_planner examples\financial_transactions.yaml --read-local lending_analysts
python -m lakehouse_planner examples\financial_transactions.yaml --read-local consumer_analysts
# Generate a legacy plan and report.
python -m lakehouse_planner examples\consumer_table.yaml --legacy-inventory examples\legacy_inventory.yaml
# Start the analyst form on http://127.0.0.1:8765.
python -m lakehouse_planner.web_server --legacy-inventory examples\legacy_inventory.yaml
# Stop the form with Ctrl+C. Run the tests separately.
python -m unittest discover -s tests -v
```

Use `--policy path\to\policies.yaml` to select a policy file. Errors go to
stderr and return a nonzero exit code; no plan is returned for rejected requests.
The installed `lakehouse-plan` command is equivalent to `python -m lakehouse_planner`.

### Local simulation and monitoring

The default state directory is `.lakehouse-state`; pass `--state-dir` to choose
another local directory. Each product/environment gets its own SQLite file.
The logical monitoring catalog is named `monitoring_<product>_<environment>`;
its `monitoring_table_metadata` is a SQLite table in that product's file, **not
an actual Unity Catalog**. For each newly created table it stores the simulated
creator, creation time, target, purpose, business owner, cost center,
classification, columns and optional request-supplied metric labels. An
`audit_events` table records creation and each simulated grant. Events are
created only when the simulator makes a change; an identical retry is a no-op.

The simulator creates a real, initially empty SQLite table, not a Delta table.
Its `--read-local` route checks the simulated reader grants before reading.
Use `--check-access PRINCIPAL --action read` or `--action write` to inspect
other decisions; denied checks return exit code 3. No write operation is exposed.
SQLite creation, grants, metadata and audit events are committed together; if
one fails, the creation is rolled back. Existing definitions, local schema,
metadata and grants are checked on retry; drift is rejected, not changed.

The actor and principal are **unverified labels**, not authenticated users.
The SQLite file and event log can be modified or read directly by anyone with
filesystem access, bypassing the simulated access check. Separate files are
not a security boundary or proof of isolation. Do not use real sensitive data
or regard the local event log as compliance evidence.

### Analyst quick start

1. Start the form server using the command above and open
   **http://127.0.0.1:8765** in a browser. Keep the terminal open.
2. Select the product, environment, domain, owner, cost center and sensitivity.
   Enter the table name, purpose, your demo name, columns and any allowed
   reader/writer groups. Optional labels are not measured metrics.
3. Select **Create table in local simulator**. The form shows the simulated
   outcome; on failure, correct the displayed reason and submit again. For a
   legacy product it also shows findings from the configured snapshot.

The form binds only to `127.0.0.1`; it has no login or verified identities.
It is for local evaluation, not a production or multi-user service. Actor
names can be impersonated and local files bypass its simulated access checks.
Do not expose it to a network or use real sensitive data. It reads policy at
startup; restart the server to pick up changes. The example legacy snapshot is
for demonstration only, and its completeness is unverified. If the server is
started without `--legacy-inventory`, regulated requests still work but legacy
submissions fail with instructions to configure a snapshot.

## Legacy inventory assessment

For a legacy request the CLI requires `--legacy-inventory` pointing to a local
YAML snapshot for the catalog derived by policy. See the
[example snapshot](examples/legacy_inventory.yaml). The request must pass policy
validation before a plan and report are emitted; a rejected request produces an
error and a nonzero exit code. The resulting `request_policy.status` is
`passed` only for the checks performed, and `execution` is `not_available`
for Databricks. `--apply-local` only applies to the SQLite simulation.

The report assesses **each supplied table** against the same domain rules used
for new requests: approved owner and cost-center pairing, classification, and
supplied reader/writer principals. It reports `non_compliant` for detected
violations, `unknown` when required evidence such as access is unavailable,
and `no_issues_in_checked_fields` when those checks find nothing. Individual
findings include a remediation suggestion; missing or unapproved domains
prevent dependent checks and are identified explicitly. Existing findings do
not block a compliant new request. An owner should investigate and correct
the affected table or seek a policy change, then supply a fresh snapshot and
rerun the assessment; the prototype makes no remediation changes.

This is not a live catalog scan. Snapshot completeness and freshness are
unverified; even an empty or clean snapshot is **not proof** that the catalog
is compliant. Null access is unknown, while empty reader/writer lists mean the
snapshot explicitly reports none. Effective or inherited grants, group
membership, column/schema controls, storage, auditing and actual costs are
not assessed. Users must not treat the report as audit evidence without a
trusted inventory and additional controls.

## Request and policy

See [the example](examples/financial_transactions.yaml) and
[starter policy](policies.yaml). The versioned `v1` request contains a table
name, product, domain, environment, owner, cost center, classification,
description, columns and requested reader/writer principals. The domain
becomes the schema. Policy maps the product and environment to a workspace,
catalog, technical owner, execution identity and audit profile; the plan
specifies a managed Delta table using catalog-managed storage. These are desired
settings, not claims about existing resources.

The starter policy is illustrative: it permits the example lending team,
cost center and principals for restricted tables. Product/domain-specific
policies must explicitly permit an owner and its cost center, the table
classification and each requested principal for the corresponding role.
Empty reader or writer lists are allowed. Column classification defaults to
the table classification and cannot be more sensitive than the table;
the ordering is `internal`, `confidential`, `restricted`.

Names and principal IDs must be lowercase identifiers beginning with a letter
and containing only letters, digits and underscores (maximum 128 characters).
Cost centers may include uppercase letters, digits, hyphens and underscores.
Columns support `STRING`, `BOOLEAN`, `TINYINT`, `SMALLINT`, `INT`, `BIGINT`,
`FLOAT`, `DOUBLE`, `DATE`, `TIMESTAMP`, `BINARY`, and
`DECIMAL(precision,scale)` (precision 1–38, scale 0–precision). Nullability
defaults to true.

Optional `table.metrics` is a mapping of up to 20 identifier keys to nonempty
string labels, such as `refresh_frequency: daily`. Labels are user-supplied,
not observed metrics or costs; never include sensitive data in them or in the
description.

The planner rejects unknown fields (including caller-supplied locations and
execution identities), disallowed policy values, duplicate names and YAML
keys, unsupported types and reuse of a catalog by multiple product/environment
pairs. Table owner, cost center, product and classification are included as
table properties. The description and column classifications appear only in
the JSON plan; the SQL does not persist them. No access-grant SQL is generated.

The SQL uses `IF NOT EXISTS`: without a live connection it cannot know whether
objects exist, validate their settings or detect drift. It does not alter an
existing table or its properties. The catalog SQL does not configure managed
storage; an eventual executor must provision or verify the catalog's managed
storage and prevent fallback to an unsuitable location before applying the plan.

## Important limitations

This is **not a security or compliance boundary**. Users can choose or edit a
local policy and can bypass this prototype. The SQL is only a proposal; applying
it requires appropriate Databricks privileges. It neither grants nor restricts
Databricks access, verifies identities, ensures secure storage isolation, records trusted audit evidence,
nor allocates costs. Team ownership metadata alone does not measure table cost.
Catalog separation in the policy is a naming rule, not proof of isolation.
Real enforcement needs protected policy and service identity, restricted direct
creation privileges, access policies, storage boundaries, durable audit logs,
and reconciliation of existing resources. The starter policies and entity/team
relationships are examples, not approved company policy.

Workspace selection, identity, technical ownership and audit profile are
derived labels in the plan, not actual Databricks connections or configuration
changes. The requested access is checked against example policy and applied
only in the simulator. This prototype excludes real execution, changes to
existing tables, actual access management, a production UI, an exception/
approval workflow, and other Databricks operations. The older flat request
format is no longer accepted.
