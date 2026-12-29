const code = location.pathname.split("/").pop();
const form = $("form");
const YES_NO = ["gst_registered", "micro_or_small"];
let details, samples = [];

const answers = () => {
  const values = Object.fromEntries([...new FormData(form)].filter(([, v]) => typeof v === "string"));
  for (const key of YES_NO) values[key] = values[key] === "" ? null : values[key] === "yes";
  return values;
};

// Show the fields and documents that fit the answers so far.
let round = 0;
async function refresh() {
  const values = answers();
  $("gstin-field").hidden = !values.gst_registered;
  $("udyam-field").hidden = !values.micro_or_small;
  const mine = ++round;
  const wanted = await postJson("/api/needed", { ...values, iso_required: details.iso_required });
  if (mine !== round) return;  // A newer answer is already on its way.
  $("files").replaceChildren(...wanted.map(fileInput));
}

async function useSample(id) {
  const sample = samples.find((s) => s.id === id);
  $("downloads").hidden = !sample;
  if (!sample) return;
  $("sample").value = id;
  for (const [key, value] of Object.entries(sample.form)) {
    if (form[key]) form[key].value = YES_NO.includes(key) ? (value ? "yes" : "no") : value ?? "";
  }
  await pickSampleFiles(id, sample.documents);
  await refresh();
}

form.onchange = (event) => {
  if (event.target.id === "sample") useSample(event.target.value).catch(showProblem);
  else if (["business_type", ...YES_NO].includes(event.target.name)) refresh().catch(showProblem);
};

form.onsubmit = (event) => {
  event.preventDefault();
  during(event.submitter, () => sendUpload(`/api/form/${code}`, answers()));
};

(async () => {
  details = await api(`/api/form/${code}`);
  $("title").textContent = `Details for ${details.vendor_name}`;
  if (!details.open) {
    $("intro").textContent = "This form was already sent. Thank you.";
    return;
  }
  const states = await api("/api/states");
  form.state.append(...states.map((name) => el("option", {}, name)));
  samples = (await api("/api/samples")).filter((s) => s.request.type === "new_vendor");
  $("sample").append(...samples.map((s) => el("option", { value: s.id }, `${s.form.trade_name}: ${s.situation}`)));
  $("samples").hidden = false;
  form.hidden = false;
  await refresh();
  const wanted = new URLSearchParams(location.search).get("sample");
  if (wanted) await useSample(wanted);
})().catch(showProblem);
