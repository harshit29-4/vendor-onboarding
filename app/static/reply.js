const code = location.pathname.split("/").pop();
const form = $("form");
let details;

function showFiles() {
  const cheque = { name: "cancelled_cheque", label: "cancelled cheque" };
  const askedCheque = details.documents.some((d) => d.name === cheque.name);
  $("asked").replaceChildren(
    ...details.fields.map((f) => el("label", {}, capital(f.label),
      el("input", { type: "text", name: f.name, value: f.value ?? "", maxLength: 200 }))),
    ...details.documents.map(fileInput));
  $("cheque").replaceChildren(...(askedCheque ? [] : [fileInput(cheque)]));
}

form.onsubmit = (event) => {
  event.preventDefault();
  const values = Object.fromEntries([...new FormData(form)].filter(([, v]) => typeof v === "string" && v.trim()));
  during(event.submitter, () => sendUpload(`/api/reply/${code}`, values));
};

(async () => {
  details = await api(`/api/reply/${code}`);
  $("title").textContent = `Message for ${details.vendor_name}`;
  if (!details.open) {
    $("intro").textContent = "There is nothing to answer right now. Thank you.";
    return;
  }
  $("intro").textContent = "Please send only what is asked for below.";
  $("subject").textContent = details.subject;
  $("body").textContent = details.body;
  showFiles();
  form.hidden = false;
  const sample = (await api("/api/samples")).find((s) => s.reply && s.form.legal_name === details.vendor_name
    || s.reply && s.form.trade_name === details.vendor_name);
  if (!sample) return;
  $("sample-card").hidden = false;
  $("sample").onclick = () => during($("sample"), async () => {
    const { reply } = sample;
    form.from_email.value = reply.from_email;
    for (const key of ["bank_account_name", "account_number", "ifsc"]) form.elements[key].value = reply.form[key];
    $("bank").open = true;
    $("note").textContent = `The vendor writes: "${reply.message}"`;
    $("note").hidden = false;
    await pickSampleFiles(`${sample.id}/reply`, reply.documents);
    showFiles();
  });
})().catch(showProblem);
