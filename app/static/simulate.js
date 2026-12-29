// Plays the vendor: sends a sample's form and files through the same doors a real vendor uses.

async function sampleUpload(folder, names, values) {
  const body = new FormData();
  body.append("form", JSON.stringify(values));
  await Promise.all(names.map(async (name) => {
    const response = await fetch(`/samples/${folder}/${name}`);
    if (!response.ok) throw new Error(`The sample file ${name} could not be loaded.`);
    body.append(name.replace(".pdf", ""), new File([await response.blob()], name, { type: "application/pdf" }));
  }));
  return { method: "POST", body };
}

// Returns the number of the new case.
async function startSample(sample) {
  const { type, ...request } = sample.request;
  const upload = await sampleUpload(sample.id, sample.documents, sample.form);
  if (type === "bank_change") return (await api("/api/bank-change", upload)).case_id;
  const name = sample.form.trade_name || sample.form.legal_name;
  const saved = await postJson("/api/cases", { ...request, vendor_name: name });
  return (await api(`/api/form/${saved.link_code}`, upload)).case_id;
}

async function sendSampleReply(linkCode, sample) {
  const { reply } = sample;
  return api(`/api/reply/${linkCode}`, await sampleUpload(`${sample.id}/reply`, reply.documents,
    { ...reply.form, from_email: reply.from_email }));
}
