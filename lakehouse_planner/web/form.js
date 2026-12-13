"use strict";

const byId = (id) => document.getElementById(id);
let policy;
let token;
let legacyConfigured = false;

function setOptions(select, values, placeholder) {
  const previous = select.value;
  select.replaceChildren(new Option(placeholder, ""));
  for (const value of values) select.add(new Option(value, value));
  if (values.includes(previous)) select.value = previous;
}

function currentProduct() {
  return policy && policy[byId("product").value];
}

function currentDomain() {
  const product = currentProduct();
  return product && product.domains[byId("domain").value];
}

function updateDestination() {
  const product = currentProduct();
  const settings = product && product.environments[byId("environment").value];
  const domain = byId("domain").value;
  byId("destination").textContent = settings && domain
    ? `Planned destination: ${settings.catalog}.${domain} (managed Delta in Databricks; SQLite locally).`
    : "The catalog and schema are chosen from the platform policy.";
  const hint = byId("legacy-hint");
  hint.hidden = !(product && product.boundary === "legacy");
  hint.textContent = legacyConfigured
    ? "Legacy requests include the configured local inventory report. Snapshot completeness is not verified."
    : "Legacy requests need a server-configured inventory snapshot. Ask the platform team to configure it.";
}

function updateChoices() {
  const domain = currentDomain();
  const permissions = domain && domain.access[byId("classification").value];
  for (const role of ["readers", "writers"]) {
    const container = byId(role);
    const selected = new Set([...container.querySelectorAll("input:checked")].map((item) => item.value));
    container.replaceChildren();
    if (!permissions || permissions[role].length === 0) {
      container.textContent = permissions ? "No groups are available for this role." : "Choose a domain and sensitivity first.";
      continue;
    }
    for (const principal of permissions[role]) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = principal;
      input.checked = selected.has(principal);
      label.append(input, document.createTextNode(principal));
      container.append(label);
    }
  }
}

function updateCostCenters() {
  const domain = currentDomain();
  const owners = domain ? domain.owners : {};
  setOptions(byId("cost-center"), owners[byId("owner").value] || [], "Select a cost center");
}

function updateDomain() {
  const domain = currentDomain();
  setOptions(byId("owner"), domain ? Object.keys(domain.owners) : [], "Select an owner");
  setOptions(byId("classification"), domain ? Object.keys(domain.access) : [], "Select sensitivity");
  updateCostCenters();
  updateChoices();
  updateDestination();
}

function updateProduct() {
  const product = currentProduct();
  setOptions(byId("environment"), product ? Object.keys(product.environments) : [], "Select an environment");
  setOptions(byId("domain"), product ? Object.keys(product.domains) : [], "Select a domain");
  updateDomain();
}

function field(labelText, control) {
  const label = document.createElement("label");
  label.append(document.createTextNode(labelText), control);
  return label;
}

function makeInput(className, placeholder) {
  const input = document.createElement("input");
  input.className = className;
  input.placeholder = placeholder;
  return input;
}

function rowHeader(text, row) {
  const header = document.createElement("div");
  header.className = "row-head";
  const title = document.createElement("strong");
  title.textContent = text;
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "remove";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => {
    if (row.parentElement.id === "columns" && byId("columns").children.length === 1) {
      showResult("error", "At least one column is required.");
      return;
    }
    row.remove();
  });
  header.append(title, remove);
  return header;
}

function addColumn() {
  const row = document.createElement("div");
  row.className = "row column-row";
  const grid = document.createElement("div");
  grid.className = "grid";
  const name = makeInput("column-name", "application_id");
  name.required = true;
  name.pattern = "[a-z][a-z0-9_]{0,127}";
  name.maxLength = 128;
  const type = document.createElement("select");
  type.className = "column-type";
  const types = [
    ["STRING", "Text"], ["BOOLEAN", "Yes / no"], ["TINYINT", "Small whole number"],
    ["SMALLINT", "Short whole number"], ["INT", "Whole number"], ["BIGINT", "Large whole number"],
    ["FLOAT", "Number (float)"], ["DOUBLE", "Number (double precision)"], ["DATE", "Date"],
    ["TIMESTAMP", "Date and time"], ["BINARY", "Binary data"], ["DECIMAL", "Decimal number"],
  ];
  for (const [value, label] of types) type.add(new Option(`${label} (${value})`, value));
  const classification = document.createElement("select");
  classification.className = "column-classification";
  classification.add(new Option("Same as table", ""));
  for (const value of ["internal", "confidential", "restricted"]) classification.add(new Option(value, value));
  grid.append(field("Column name", name), field("Data type", type), field("Column sensitivity", classification));
  const decimal = document.createElement("div");
  decimal.className = "grid decimal-fields";
  decimal.hidden = true;
  const precision = makeInput("precision", "18");
  precision.type = "number"; precision.min = "1"; precision.max = "38"; precision.value = "18";
  const scale = makeInput("scale", "2");
  scale.type = "number"; scale.min = "0"; scale.max = "38"; scale.value = "2";
  decimal.append(field("Total digits (1–38)", precision), field("Decimal places", scale));
  type.addEventListener("change", () => {
    decimal.hidden = type.value !== "DECIMAL";
    precision.required = !decimal.hidden;
    scale.required = !decimal.hidden;
  });
  const nullable = document.createElement("input");
  nullable.type = "checkbox"; nullable.className = "nullable"; nullable.checked = true;
  const nullableLabel = field("Allow empty values", nullable);
  nullableLabel.className = "checkbox";
  row.append(rowHeader("Column", row), grid, decimal, nullableLabel);
  byId("columns").append(row);
}

function addMetric() {
  const row = document.createElement("div");
  row.className = "row metric-row";
  const grid = document.createElement("div");
  grid.className = "grid";
  const key = makeInput("metric-key", "refresh_frequency");
  key.required = true; key.pattern = "[a-z][a-z0-9_]{0,127}"; key.maxLength = 128;
  const value = makeInput("metric-value", "daily");
  value.required = true; value.maxLength = 256;
  grid.append(field("Label name", key), field("Label value", value));
  row.append(rowHeader("Label", row), grid);
  byId("metrics").append(row);
}

function showResult(kind, message) {
  const result = byId("result");
  result.className = kind;
  result.textContent = message;
  result.hidden = false;
  result.focus();
}

function buildRequest() {
  const columns = [...document.querySelectorAll(".column-row")].map((row) => {
    const type = row.querySelector(".column-type").value;
    const column = {
      name: row.querySelector(".column-name").value.trim(),
      type: type === "DECIMAL" ? `DECIMAL(${row.querySelector(".precision").value},${row.querySelector(".scale").value})` : type,
      nullable: row.querySelector(".nullable").checked,
    };
    const classification = row.querySelector(".column-classification").value;
    if (classification) column.classification = classification;
    return column;
  });
  const metrics = Object.create(null);
  for (const row of document.querySelectorAll(".metric-row")) {
    const key = row.querySelector(".metric-key").value.trim();
    if (Object.hasOwn(metrics, key)) throw new Error(`Label "${key}" is duplicated.`);
    metrics[key] = row.querySelector(".metric-value").value.trim();
  }
  const groups = (role) => [...byId(role).querySelectorAll("input:checked")].map((input) => input.value);
  return {
    actor: byId("actor").value.trim(),
    table: {
      name: byId("table-name").value.trim(),
      product: byId("product").value,
      environment: byId("environment").value,
      domain: byId("domain").value,
      owner: byId("owner").value,
      cost_center: byId("cost-center").value,
      classification: byId("classification").value,
      description: byId("description").value.trim(),
      columns,
      access: {readers: groups("readers"), writers: groups("writers")},
      metrics,
    },
  };
}

function reportText(report) {
  if (!report) return "";
  const flagged = report.tables.filter((table) => table.status !== "no_issues_in_checked_fields");
  const details = flagged.map((table) => {
    const messages = table.findings.map((item) => `${item.message} ${item.remediation}`).join(" ");
    return `- ${table.schema}.${table.table}: ${messages}`;
  });
  return `\n\nLegacy snapshot: ${report.tables_checked} tables checked; ${flagged.length} have findings or unknowns. Coverage is unverified.${details.length ? "\n" + details.join("\n") : ""}`;
}

byId("product").addEventListener("change", updateProduct);
byId("environment").addEventListener("change", updateDestination);
byId("domain").addEventListener("change", updateDomain);
byId("owner").addEventListener("change", updateCostCenters);
byId("classification").addEventListener("change", updateChoices);
byId("add-column").addEventListener("click", addColumn);
byId("add-metric").addEventListener("click", addMetric);
addColumn();

byId("request-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = byId("submit");
  submit.disabled = true;
  try {
    const response = await fetch("/api/submit", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Form-Token": token},
      body: JSON.stringify(buildRequest()),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The request could not be completed.");
    const target = `${result.target.catalog}.${result.target.schema}.${result.target.table}`;
    const outcome = result.status === "created" ? "Created" : "Already exists with the same definition";
    showResult("success", `${outcome}: ${target} in the local simulator.\nLogical monitoring catalog: ${result.monitoring_catalog}.${reportText(result.legacy_inventory_report)}`);
  } catch (error) {
    showResult("error", `Could not create the table: ${error.message}. Your entries are unchanged; correct them and try again.`);
  } finally {
    submit.disabled = false;
  }
});

fetch("/api/options")
  .then((response) => {
    if (!response.ok) throw new Error("Could not load the platform policy.");
    return response.json();
  })
  .then((data) => {
    policy = data.products;
    token = data.token;
    legacyConfigured = data.legacy_inventory_configured;
    setOptions(byId("product"), Object.keys(policy), "Select a product");
    byId("submit").disabled = false;
  })
  .catch((error) => {
    const message = byId("startup-error");
    message.textContent = `${error.message} Restart the local server and reload this page.`;
    message.hidden = false;
  });
