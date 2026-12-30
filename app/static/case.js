// What each stage looks like, and the forms a person fills in. player.js decides which stage is on screen.

const CALM = matchMedia("(prefers-reduced-motion: reduce)").matches;
const id = location.pathname.split("/").pop();
const MARKS = { passed: "✓", failed: "✕", attention: "!", stopped: "!", skipped: "–" };
// Who does the work, the question the stage answers, and why it matters.
const STAGES = {
  1: ["Employee", "Someone asked for this vendor", "A vendor is never added just because it sent an invoice. An employee has to ask for it."],
  2: ["Code", "Do we already know this vendor?", "A blocked, duplicate or already rejected vendor is stopped here, before anyone opens a document."],
  3: ["AI", "What do the documents say?", "The AI only reads. It must show the exact words for every value, and it decides nothing."],
  4: ["Code", "Is everything here?", "Everything missing is collected now, so the vendor gets one message and not five."],
  5: ["Code", "Are the numbers valid?", "Tax and bank numbers follow fixed rules, so a typo shows at once. The app checks the format and does not look the GST number up on the GST portal."],
  6: ["Code", "Does it all belong to one business?", "The money must go to the business on the tax documents, and to nobody else."],
  7: ["Code", "Did anything change since last time?", "Slipping a new bank account into a reply is a known payment fraud."],
  8: ["Code", "What should happen next?", "Fixed rules pick the outcome. The AI has no say in it."],
  9: ["Person", "A person decides", "Nobody becomes an active vendor without a named person's click."],
};
// A bank change is about a vendor that is already active.
const CHANGE = {
  1: ["Vendor", "The vendor asked for a new bank account", "Anyone can write such a request, so the app treats it as a possible fraud until someone calls."],
  9: ["Person", "A person decides", "A bank account never changes without a phone call and a named person's click."],
};
const CHECKS = { 2: [10, 11, 15], 4: [1, 14], 5: [2, 3, 4, 5], 6: [6, 7, 8, 9], 7: [12, 13] };
const FIELDS = { pan: "PAN", gstin: "GST number", ifsc: "IFSC", iso_number: "ISO number" };
// Says in one line whether the AI really read the files for this run.
function readBy(r) {
  const count = (n) => `${n} file${n === 1 ? "" : "s"}`;
  if (r?.source === "now") return `The AI (${r.model}) read ${count(r.files_now)} for this run in ${r.seconds.toFixed(1)} seconds, ${when(r.at)}.`;
  if (r?.source === "saved") return `${r.why_saved ? "The AI was not available, so this run" : "This run"} used an earlier AI reading of the same files. The checks are new.`;
  if (r?.source === "this_case") return "No new file, so the AI's reading from the last version was used. The checks are new.";
  return "";
}
const words = (name) => FIELDS[name] || capital(name.replaceAll("_", " ").replace(/\b(pan|gstin|ifsc)\b/g, (w) => w.toUpperCase()));
const facts = (...rows) => el("dl", { className: "facts" }, ...rows.filter(([, value]) => value)
  .map(([label, value]) => el("div", {}, el("dt", {}, label), el("dd", {}, value))));

// ---- What the vendor sent, in every version ----

const sent = {
  all: [],
  async load() { this.all = await api(`/api/cases/${id}/files`); },
  get now() { return this.all.at(-1); },
  get before() { return this.all.at(-2); },
};
const address = (file, version, rest = "") => `/api/cases/${id}/files/${file.asked_for}${rest}?version=${version}`;
const isWrong = (file) => file.read && (!file.readable || file.kind !== file.asked_for);

// One file as a small picture with its name. A click opens it.
function fileButton(file, version, note = "") {
  const text = note || (file.read && !file.readable ? "Could not be read" : isWrong(file) ? "A different document" : file.new ? "New in this reply" : "");
  const node = el("button", { type: "button", className: `file${isWrong(file) ? " bad" : ""}` },
    el("img", { src: address(file, version, "/page/1"), alt: "" }),
    el("span", {}, el("strong", {}, capital(file.label)), text ? el("span", { className: "small" }, text) : null));
  node.onclick = () => viewer.open(file.asked_for, version);
  return node;
}

function formButton(version = sent.now.version) {
  const node = el("button", { type: "button", className: "file" }, el("span", { className: "form-icon", ariaHidden: "true" }, "Form"),
    el("span", {}, el("strong", {}, "The vendor's form")));
  node.onclick = () => viewer.open("form", version);
  return node;
}

const filePanel = (title, note, ...items) => el("section", { className: "panel files" }, el("h3", {}, title),
  note ? el("p", { className: "small soft" }, note) : null, el("div", { className: "file-list" }, ...items));

// The files that a stage really works with, next to its result.
function filesOf(c, number) {
  const { files, version } = sent.now;
  const all = files.map((f) => fileButton(f, version));
  if (number === 1) {
    const count = files.length === 1 ? "1 file" : `${files.length} files`;
    return filePanel(version > 1 ? `${count} on this case now` : `${count} uploaded`, "Click a file to open it.", ...all);
  }
  if (number === 2) {
    const read = c.stages[1].state === "failed" && files.some((f) => f.read);
    return read ? filePanel("Used in this step", "The numbers on the form and on the documents.", formButton(), ...all)
      : filePanel("Used in this step", "Only the form. This step does not need the documents.", formButton());
  }
  if (number === 4) {
    const needed = c.checks.find((x) => x.check_number === 1)?.evidence.map((e) => e.value) || [];
    const missing = needed.filter((label) => !files.some((f) => f.label === label));
    return filePanel("Used in this step", "The form and every file.", formButton(), ...all, ...missing.map((label) =>
      el("div", { className: "file missing" }, el("span", { className: "form-icon", ariaHidden: "true" }, "?"),
        el("span", {}, el("strong", {}, capital(label)), el("span", { className: "small" }, "Missing")))));
  }
  if (number === 5) {
    const iso = files.filter((f) => f.asked_for === "iso_certificate");
    return filePanel("Used in this step", iso.length ? "The numbers on the form, and the date on the ISO certificate." : "The numbers on the form.",
      formButton(), ...iso.map((f) => fileButton(f, version)));
  }
  if (number === 6) return filePanel("Used in this step", "The form is compared with every file.", formButton(), ...all);
  if (number === 7) {
    const old = sent.before?.files.find((f) => f.asked_for === "cancelled_cheque");
    const now = files.find((f) => f.asked_for === "cancelled_cheque");
    if (!old || !now?.new) return filePanel("Used in this step", "The form is compared with the details we had before.", formButton());
    return filePanel("Used in this step", "The form is compared with the details we had before. The bank details are also on these two cheques.", formButton(),
      fileButton(old, sent.before.version, "Sent before"), fileButton(now, version, "Sent now"));
  }
  return filePanel("What the vendor sent", "Click a file to open it.", formButton(), ...all);
}

// Every value on the form. A value that differs from the version before it is marked.
function formFacts(version) {
  const i = sent.all.findIndex((s) => s.version === version), { form } = sent.all[i], old = sent.all[i - 1]?.form;
  const text = (value) => value === true ? "Yes" : value === false ? "No" : value;
  return el("dl", { className: "facts" }, ...Object.entries(form).filter(([, value]) => value !== null && value !== "").map(([name, value]) =>
    el("div", {}, el("dt", {}, words(name)), el("dd", {}, text(value)),
      old && old[name] !== value ? el("dd", { className: "small changed" }, `Changed. Before: ${text(old[name]) ?? "not given"}`) : null)));
}

// Opens over the page, so the run waits behind it and nobody loses their place.
const viewer = (() => {
  const box = $("viewer");
  function show(name, version) {
    const entry = sent.all.find((s) => s.version === version);
    const label = (s) => s.version === 1 ? "First sent" : `Reply ${s.version - 1}`;
    const versions = sent.all.length < 2 ? [] : [el("div", { className: "tabs", role: "group", ariaLabel: "Which version" }, ...sent.all.map((s) => {
      const tab = el("button", { type: "button", ariaPressed: String(s === entry) }, label(s));
      tab.onclick = () => show(name, s.version);
      return tab;
    }))];
    const at = entry.files.findIndex((f) => f.asked_for === name);
    const body = el("div", { className: "scene" });
    const formTab = el("button", { type: "button" }, "Form");
    const view = documents(entry.files, version, () => { formTab.setAttribute("aria-pressed", "false"); body.replaceChildren(...view.nodes); });
    view.tabs.prepend(formTab);
    formTab.onclick = () => {
      view.close();
      formTab.setAttribute("aria-pressed", "true");
      body.replaceChildren(el("div", { className: "panel wide" }, formFacts(version)));
    };
    $("viewer-body").replaceChildren(el("p", { className: "soft small" }, `Sent by ${entry.from_email}, ${when(entry.sent_at)}`), ...versions, view.tabs, body);
    if (at < 0) return formTab.onclick();
    body.replaceChildren(...view.nodes);
    view.open(at).then(() => view.point(0));
  }
  $("viewer-close").onclick = () => box.close();
  box.onclick = (event) => { if (event.target === box) box.close(); };
  return {
    box,
    async open(name, version) {
      player.wait(true);
      try {
        await sent.load();  // The AI may have read the files since the page last looked.
        box.showModal();
        show(name, version);
      } catch (error) {
        player.wait(false);
        showProblem(error);
      }
    },
  };
})();

// ---- Stage 1: what came in ----

function arrived(c) {
  const f = c.form || {}, r = c.request;
  const request = c.version > 1
    ? [el("h3", {}, "The vendor replied"), facts(["Sent from", c.from_email], ["Version", String(c.version)])]
    : r.type === "bank_change"
    ? [el("h3", {}, "The request"), facts(["Asks for", "A new bank account"], ["Sent by", c.from_email])]
    : [el("h3", {}, "The request"), facts(["Asked for by", `${r.requester}, ${r.department}`], ["Why", r.reason], ["Will supply", r.supplies])];
  const whole = el("button", { type: "button", className: "link" }, "See the whole form");
  whole.onclick = () => viewer.open("form", sent.now.version);
  return [el("div", {}, filesOf(c, 1), el("div", { className: "panel" }, ...request)),
    el("div", { className: "panel" }, el("h3", {}, c.version > 1 ? "The form as it stands now" : "What the vendor filled in"),
      facts(["Business", f.legal_name], ["PAN", f.pan], ["GST number", f.gstin || (r.type === "new_vendor" ? "Not registered" : "")],
        ["Bank account", `${f.account_number}, ${f.ifsc}`], ["Email", f.email]), whole)];
}

// ---- Stage 3: what the AI read ----

// Shows one document with its values marked on the page. Returns the nodes and a way to step through the values.
function documents(files, version, onStep) {
  const tabs = el("div", { className: "tabs" }), list = el("dl", { className: "facts read" });
  const mark = el("span", { className: "mark", hidden: true });
  const view = el("div", { className: "page", tabIndex: 0, role: "group", ariaLabel: "The document" });
  const note = el("p", { className: "small soft" }), panel = el("div", { className: "panel" }, el("h3", {}, "What the AI found"), list);
  const buttons = files.map((d, i) => {
    const tab = el("button", { type: "button", className: isWrong(d) ? "bad" : "" }, capital(d.label));
    tab.onclick = () => { onStep(); open(i).then(() => point(0)); };
    return tab;
  });
  let current = -1, places = {};

  async function open(index) {
    if (index === current) return;
    current = index;
    const d = files[index];
    buttons.forEach((t, i) => t.setAttribute("aria-pressed", String(i === index)));
    mark.hidden = true;
    places = {};
    const pictures = Array.from({ length: d.pages }, (_, i) => el("img", { src: address(d, version, `/page/${i + 1}`),
      alt: d.pages > 1 ? `${capital(d.label)}, page ${i + 1}` : capital(d.label) }));
    view.replaceChildren(...pictures.map((picture) => el("div", { className: "sheet" }, picture)));
    view.scrollTop = 0;
    note.replaceChildren(d.read && !d.readable ? el("strong", {}, "The AI could not read this file, so it says so and does not guess. ")
      : isWrong(d) ? el("strong", {}, `This is not the ${d.label}. `) : "", el("a", { href: address(d, version), target: "_blank" }, "Open the file"));
    list.replaceChildren(...d.fields.map((f, i) => {
      const row = el("div", { onclick: () => point(i) }, el("dt", {}, words(f.name)), el("dd", {}, f.value));
      if (f.quote.replace(/\W/g, "").toLowerCase() !== f.value.replace(/\W/g, "").toLowerCase()) row.append(el("dd", { className: "small soft" }, "On the page: ", el("q", {}, f.quote)));
      return row;
    }));
    if (!d.fields.length) list.replaceChildren(el("p", { className: "soft" }, d.read ? "No values were taken from this file." : "The AI has not read this file yet."));
    const [found] = await Promise.all([api(address(d, version, "/marks")).catch(() => ({})), ...pictures.map((p) => p.decode().catch(() => {}))]);
    if (current === index) places = found;
  }

  function point(index) {
    const field = files[current]?.fields[index];
    if (!field) return;
    [...list.children].forEach((row, i) => row.classList.toggle("on", i === index));
    const place = places[field.name], sheet = view.children[field.page - 1];
    mark.hidden = !place || !sheet;
    if (mark.hidden) return;
    sheet.append(mark);
    const [left, top, width, height] = place;
    Object.assign(mark.style, { left: `${left - 0.7}%`, top: `${top - 0.5}%`, width: `${width + 1.4}%`, height: `${height + 1}%` });
    view.scrollTo({ top: sheet.offsetTop + sheet.clientHeight * top / 100 - view.clientHeight / 2, behavior: CALM ? "auto" : "smooth" });
  }

  function close() {
    current = -1;
    buttons.forEach((t) => t.setAttribute("aria-pressed", "false"));
  }

  tabs.append(...buttons);
  return { open, point, close, tabs, nodes: [el("div", { className: "reader" }, view, note), panel] };
}

// ---- Stages 2 and 4 to 7: the checks ----

const PAIRS = [["Email on file", "Sent from"], ["PAN", "PAN inside the GSTIN"], ["GSTIN on file", "GSTIN now"]];
const belong = (a, b) => b && (a.label === b.label && a.label !== "Needed" || a.label.replace(/ before$/, "") + " now" === b.label
  || PAIRS.some(([x, y]) => a.label === x && b.label === y));

// The value with the part that differs from the other value marked.
function different(value, other) {
  if (value === other) return [value];
  let start = 0, end = 0;
  while (start < Math.min(value.length, other.length) && value[start] === other[start]) start++;
  while (end < Math.min(value.length, other.length) - start && value.at(-1 - end) === other.at(-1 - end)) end++;
  return [value.slice(0, start), el("mark", {}, value.slice(start, value.length - end)), value.slice(value.length - end)];
}

// The name of a source, as a link if it is something the vendor sent.
function source(name) {
  const file = sent.now.files.find((f) => name.toLowerCase().includes(f.label.toLowerCase()));
  if (!file && name !== "Form" && name !== "This submission") return name;
  const link = el("button", { type: "button", className: "link" }, name);
  link.onclick = () => viewer.open(file ? file.asked_for : "form", sent.now.version);
  return link;
}

function compare(evidence) {
  const box = el("div", { className: "compare" });
  for (let i = 0; i < evidence.length; i++) {
    const a = evidence[i], b = evidence[i + 1];
    const tile = (e, value) => el("div", {}, el("span", { className: "small" }, e.label), el("strong", {}, ...value), el("span", { className: "small soft" }, source(e.source)));
    if (belong(a, b)) {
      box.append(el("div", { className: "pair" }, tile(a, different(a.value, b.value)), tile(b, different(b.value, a.value))));
      i++;
    } else box.append(el("div", { className: "pair" }, tile(a, [a.value])));
  }
  return box;
}

function check(c) {
  const failed = c.outcome === "failed";
  const state = c.accepted ? "passed" : failed ? (c.action === "reject" ? "failed" : "attention") : c.outcome === "passed" ? "passed" : "skipped";
  const evidence = c.evidence.filter((e) => e.label !== "Needed");
  return el("li", { className: state },
    el("span", { className: "dot", ariaHidden: "true" }, MARKS[state]),
    el("div", {}, el("h3", {}, c.title, c.accepted ? el("span", { className: "small soft" }, " (did not pass, accepted by a person)") : ""), el("p", {}, c.message.replace(" Not checked with the GST portal.", "")),
      !evidence.length ? null : failed ? compare(evidence)
        : el("p", { className: "small soft" }, ...evidence.flatMap((e, i) => [`${i ? "  ·  " : ""}${e.label}: ${e.value} (`, source(e.source), ")"]))));
}

function checks(c, number) {
  const mine = CHECKS[number].map((n) => c.checks.find((x) => x.check_number === n)).filter(Boolean);
  const wanted = mine.filter((x) => x.outcome !== "not_needed");
  if (!mine.length) return [el("div", { className: "working" }, c.stages[number - 1].result), filesOf(c, number)];
  const left = mine.length - wanted.length;
  return [el("div", {}, el("ol", { className: "checks" }, ...wanted.map((x) => check(x))),
    left ? el("p", { className: "soft small" }, `Not needed for this vendor: ${mine.filter((x) => x.outcome === "not_needed").map((x) => x.title).join(", ")}.`) : null), filesOf(c, number)];
}

// ---- Stages 8 and 9: the outcome, and what a person does next ----

const OUTCOME = {
  not_read: ["The documents could not be read", "Nothing was guessed. Read them again in a moment."],
  ready_for_approval: ["Ready for approval", "Every check that the app can do is passed. Now a person decides."],
  pending_vendor: ["We need something from the vendor", "The case waits, and the vendor gets one message that says what is needed."],
  pending_reviewer: ["A person has to look at this", "The rules cannot settle it, so the app does not guess."],
  frozen: ["Frozen. Do not pay.", "The only way on is a phone call to a number we had before the change."],
  rejected: ["Rejected", "This vendor is not added."],
};

function verdict(c) {
  const change = c.request.type === "bank_change", accepted = c.checks.filter((x) => x.accepted);
  const [title, text] = c.status === "ready_for_approval" && accepted.length
    ? ["Ready for approval", "A person accepted what did not pass, and everything else that the app can check is passed. Now another person decides."]
    : c.status === "rejected" && change ? ["Rejected", "The bank account on file stays as it is."]
    : c.status === "approved"
    ? change ? ["New bank account approved", `${c.approved_by} approved the change.`]
      : ["This vendor is now active", `${c.approved_by} approved it. A payment still needs an order and an invoice.`]
    : OUTCOME[c.status];
  const last = c.history.at(-1);
  const failed = c.checks.filter((x) => x.outcome === "failed").map((x) => x.message);
  const byPerson = c.status === "rejected" && c.history.findLast((h) => h.who !== "App" && /^(Rejected the case|Called)/.test(h.what));
  const reasons = byPerson ? [byPerson.what] : c.status === "not_read" ? [last.what] : failed;
  const said = el("div", {}, el("h2", {}, title), el("p", {}, text)), box = el("div", { className: "why" });
  if (c.vendor_code && c.status === "approved") box.append(el("p", { className: "code" }, c.vendor_code), el("p", { className: "small" }, "Vendor code"));
  if (reasons.length) box.append(el("h3", {}, "Why"), el("ul", {}, ...reasons.map((r) => el("li", {}, r))));
  if (accepted.length) box.append(el("h3", {}, "Did not pass, but a person accepted it"), el("ul", {}, ...accepted.map((x) => el("li", {}, x.message))));
  return el("div", { className: `panel verdict ${STATUS[c.status][1]}` }, said, box.childNodes.length ? box : null);
}

// The name is remembered, so a visitor types it once.
const myName = () => localStorage.getItem("name") || "Demo reviewer";
const input = (label, name, props = {}) => el("label", {}, label, el("input", { type: "text", name, required: true, maxLength: 80, ...props }));
const nameInput = () => input("Your name", "name", { value: myName(), autocomplete: "name" });
const button = (text, value = "", className = "") => el("button", { value, className }, text);

// Who already had a part in this case. They cannot approve it, so their name is not filled in either.
const sameName = (a, b) => a.trim().toLowerCase().replace(/\s+/g, " ") === b.trim().toLowerCase().replace(/\s+/g, " ");
const otherName = (names) => input("Your name", "name", { value: names.some((n) => sameName(n, myName())) ? "" : myName(), autocomplete: "name" });
const listed = (items) => items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;

// A form that sends its fields and then shows the case again.
function actionForm(fields, buttons, send, look = "") {
  const form = el("form", { className: `stack ${look}` }, ...fields, el("div", { className: "buttons" }, ...buttons));
  form.onsubmit = (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    if (values.name) localStorage.setItem("name", values.name);
    during(event.submitter, async () => {
      try {
        await send(values, event.submitter.value);
      } catch (error) {
        await player.reload(true);  // A refused approval can also change the case.
        throw error;
      }
      await player.reload();
    });
  };
  return form;
}

const rejectForm = () => actionForm([el("p", { className: "small soft" }, "You can read the message to the vendor before it goes out."), input("Reason", "reason", { maxLength: 300 }), nameInput()],
  [button("Reject the case", "", "danger")], (values) => postJson(`/api/cases/${id}/reject`, values));
const rejectInstead = () => el("details", {}, el("summary", {}, "Reject instead"), rejectForm());

function approveCard(c) {
  const change = c.request.type === "bank_change", worth = c.checks.filter((x) => x.highlight && !x.accepted);
  const accepted = c.checks.filter((x) => x.accepted);
  const open = [!change && c.form.gstin ? "Whether the GST number is active on the government portal" : "", change ? "" : "Whether the PAN is active",
    "Whether the bank agrees who owns the account", "Whether the papers are genuine"].filter(Boolean);
  return [el("h2", {}, "Your turn: approve"), el("div", { className: "split" }, el("div", {}, facts(["Vendor", c.form.legal_name], ["Pay into", `${c.form.account_number}, ${c.form.ifsc}`], ["Account name", c.form.bank_account_name],
    ["Small business", c.form.udyam_number]),
    ...[...worth, ...accepted].map((x) => el("div", { className: x.accepted ? "note" : "note fine" }, el("strong", {}, x.accepted ? "Did not pass, but a person accepted it" : x.title), el("br"), x.message)),
    el("div", { className: "open" }, el("h3", {}, "What the app did not check"), el("ul", {}, ...open.map((text) => el("li", {}, text))))),
    el("div", {}, el("p", { className: "small soft" }, `${listed(Object.entries(c.took_part).map(([name, what]) => `${name} ${what}`))}, so someone else has to approve.`),
    actionForm([otherName(Object.keys(c.took_part))], [button(c.request.type === "bank_change" ? "Approve the new account" : "Approve this vendor")],
      (values) => postJson(`/api/cases/${id}/approve`, values)), rejectInstead()))];
}

function letter(m, ...foot) {
  return el("div", { className: "letter" }, el("p", { className: "small soft" }, `To ${m.to}`), el("p", {}, el("strong", {}, m.subject)), el("p", { className: "message" }, m.body), ...foot);
}

function messageCard(c) {
  const m = c.message;
  if (m.sent_at) {
    return [el("h2", {}, "Message sent"), el("p", { className: "small soft" }, `By ${m.sent_by}, ${when(m.sent_at)}. ${c.history.findLast((h) => h.what.includes(" real email "))?.what || "This is a simulated outbox, so no real email went out"}.`), letter(m)];
  }
  const source = m.written_by === "standard"
    ? c.status === "approved" ? `This text is the same for everyone. ${c.request.type === "bank_change" ? "" : `${c.request.requester}, who asked for this vendor, is told too. `}You check it and send it.`
    : "This text gives the vendor the reason. It leaves out other vendors' details and anything that would help a fraudster. You check it and send it."
    : m.written_by === "Mira" ? `Mira, the AI assistant, wrote this from policy ${m.policy_ids.join(", ")}. You check it and send it.`
    : `This is the standard text, because Mira's draft could not be used: ${m.problems.join("; ").replace(/\.$/, "")}.`;
  const edit = [input("Subject", "subject", { value: m.subject, maxLength: 200 }),
    el("label", {}, "Message", el("textarea", { name: "body", required: true, maxLength: 3000, value: m.body }))];
  return [el("h2", {}, c.status === "pending_vendor" ? "Your turn: send the message" : c.status === "approved" ? "Send the good news" : "Tell the vendor"), el("p", { className: "small soft" }, source),
    actionForm([letter(m, c.trusted && m.to !== c.from_email ? el("p", { className: "small soft" }, "It goes to the address on file, not to the address this came from.") : null),
      el("details", {}, el("summary", {}, "Change the text"), el("div", { className: "stack" }, ...edit)), nameInput()], [button("Send to the vendor")],
    (values) => postJson(`/api/cases/${id}/send`, values), "letter-form")];
}

function vendorTurn(c, sample) {
  const page = el("a", { className: sample ? "button quiet" : "button", href: `/reply/${c.link_code}` }, sample ? "Write the reply myself" : "Open the vendor's reply page");
  if (!sample) return [el("h2", {}, "The vendor's turn"), el("p", {}, "The case waits for the vendor. You can play the vendor and answer."), page];
  const send = el("button", { type: "button" }, "Let the vendor reply");
  send.onclick = () => during(send, async () => {
    await sendSampleReply(c.link_code, sample);
    await player.play();
  });
  return [el("h2", {}, "The vendor's turn"), el("p", {}, "This reply is waiting in the inbox."),
    el("div", { className: "letter" }, el("p", { className: "small soft" }, `From ${sample.reply.from_email}`), el("p", {}, sample.reply.message),
      el("p", { className: "small soft" }, `Attached: ${sample.reply.documents.map((d) => capital(d.replace(".pdf", "").replaceAll("_", " "))).join(", ")}`)),
    el("div", { className: "buttons" }, send, page)];
}

function reviewCard(c) {
  return [el("h2", {}, "Your turn: decide"), ...c.questions.map((number) => {
    const item = c.checks.find((x) => x.check_number === number);
    return el("div", { className: "question" }, el("p", {}, el("strong", {}, item.message)), compare(item.evidence.filter((e) => e.label !== "Needed")),
      actionForm([input("Reason", "reason", { maxLength: 300 }), otherName([c.request.requester])], [button("Accept this", "answer"), button("Reject the case", "reject", "danger")],
        (values, action) => postJson(`/api/cases/${id}/${action}`, { ...values, check: number })));
  })];
}

function callCard(c) {
  const phone = c.trusted?.phone;
  if (!phone) {
    return [el("h2", {}, "Nobody can confirm this yet"),
      el("p", {}, "We never had a phone number for this vendor. The number in the request may belong to the person who sent it, so the app refuses to use it."), rejectForm()];
  }
  const form = actionForm([el("div", { className: "fields" }, input("Number you called", "number", { maxLength: 30 }), input("Who you spoke to", "spoke_to"),
    input("What they said", "said", { maxLength: 300 }),
    input("Last four digits of the new account, as they read them out", "digits", { maxLength: 4, inputMode: "numeric", required: false }),
    otherName([c.request.requester]))],
  [button("They did not ask for it", "no", "danger"), button("They confirmed the change", "yes", "quiet")],
  (values, answer) => postJson(`/api/cases/${id}/call`, { ...values, confirmed: answer === "yes" }));
  const example = el("button", { type: "button", className: "link" }, "Fill in an example call");
  example.onclick = () => {
    Object.assign(form.elements.number, { value: phone });
    form.elements.spoke_to.value = c.form.contact_name || "";
    form.elements.said.value = "We did not change our bank account";
  };
  return [el("h2", {}, "Your turn: call the vendor"), el("p", {}, "Call ", el("strong", {}, phone), ". We had it before the change. A number that came with the change is refused."),
    el("p", {}, "Ask them to read out the last four digits of the new account. Do not say the digits yourself. The app compares them, so a plain yes does not release the case."), example, form];
}

function outcome(c, sample) {
  const cards = c.status === "ready_for_approval" ? [approveCard(c)]
    : c.status === "pending_vendor" && c.message ? (c.message.sent_at ? [vendorTurn(c, sample), messageCard(c)] : [messageCard(c)])
    : c.status === "pending_reviewer" && c.questions.length ? [reviewCard(c)]
    : c.status === "frozen" ? [callCard(c)] : [];
  if (c.message && ["pending_reviewer", "frozen", "rejected"].includes(c.status) || c.status === "approved" && /registered as our vendor|account is in use/.test(c.message?.subject)) cards.push(messageCard(c));
  if (c.status === "not_read") {
    const again = el("button", { type: "button" }, "Read again");
    again.onclick = () => during(again, async () => {
      await postJson(`/api/cases/${id}/retry`, {});
      await player.play();
    });
    cards.push([again]);
  }
  if (["approved", "rejected"].includes(c.status)) cards.push([el("h2", {}, "What next?"), el("div", { className: "buttons" },
    el("a", { className: "button", href: "/" }, "Run another vendor"), el("a", { className: "button quiet", href: "/cases" }, "See all past runs"))]);
  // The status goes across the top. Below it, what a person does next gets most of the width.
  return [verdict(c), el("div", { className: "turn" }, ...cards.map((parts) => el("section", { className: "panel" }, ...parts.filter(Boolean)))), filesOf(c, 8)];
}
