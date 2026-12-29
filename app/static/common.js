// Small helpers used by every page.

const STATUS = {
  requested: ["Waiting for the vendor's form", ""],
  processing: ["Running", ""],
  not_read: ["Reading stopped", "wait"],
  ready_for_approval: ["Ready for approval", "good"],
  approved: ["Approved", "good"],
  pending_vendor: ["Pending: ask the vendor", "wait"],
  pending_reviewer: ["Pending: ask the reviewer", "wait"],
  frozen: ["Frozen: call the vendor", "bad"],
  rejected: ["Rejected", "bad"],
};

const $ = (id) => document.getElementById(id);

// Make an element. Text is always set as text, so nothing a vendor typed can run as code.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

const badge = (status) => {
  const [text, tone] = STATUS[status] || [status, ""];
  return el("span", { className: `badge ${tone}` }, text);
};

const when = (iso) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

async function api(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The app could not be reached. Check your connection and try again.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail
      : "Please fill in every field and try again.");
  }
  return body;
}

const postJson = (path, body) => api(path, {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

function showProblem(error) {
  $("problem").textContent = error ? error.message : "";
  $("problem").hidden = !error;
  if (error) $("problem").scrollIntoView({ block: "center" });
}

// Run an action once, with the button switched off meanwhile.
async function during(button, action) {
  button.disabled = true;
  showProblem(null);
  try {
    await action();
  } catch (error) {
    showProblem(error);
  } finally {
    button.disabled = false;
  }
}

// ---- Shared by the pages where a vendor uploads files ----

const chosen = {};  // The file picked for each document.
const capital = (text) => text[0].toUpperCase() + text.slice(1);

function fileInput({ name, label }) {
  const picked = el("span", { className: "soft" }, chosen[name] ? ` (selected: ${chosen[name].name})` : "");
  const input = el("input", { type: "file", accept: ".pdf,.jpg,.jpeg,.png" });
  input.onchange = () => {
    chosen[name] = input.files[0];
    picked.textContent = "";
  };
  return el("label", {}, capital(label), picked, input);
}

// Load a sample's PDFs as if the vendor had picked them, and link to them.
async function pickSampleFiles(folder, names) {
  for (const key of Object.keys(chosen)) delete chosen[key];
  const files = await Promise.all(names.map(async (name) => {
    const response = await fetch(`/samples/${folder}/${name}`);
    if (!response.ok) throw new Error(`The sample file ${name} could not be loaded.`);
    return new File([await response.blob()], name, { type: "application/pdf" });
  }));
  for (const file of files) chosen[file.name.replace(".pdf", "")] = file;
  $("downloads").hidden = false;
  $("downloads").replaceChildren("Sample files: ", ...names.flatMap((name) => [
    el("a", { href: `/samples/${folder}/${name}`, target: "_blank" }, name), "  "]));
}

async function sendUpload(path, values) {
  const body = new FormData();
  body.append("form", JSON.stringify(values));
  for (const [name, file] of Object.entries(chosen)) if (file) body.append(name, file);
  const sent = await api(path, { method: "POST", body });
  $("form").hidden = true;
  $("intro").hidden = true;
  $("case").href = `/case/${sent.case_id}`;
  $("sent").hidden = false;
  $("case").focus();
}
