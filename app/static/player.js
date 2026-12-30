// Walks through the stages at a speed people can follow. It only shows a stage once the server
// has really finished it, so the picture can be behind the real run but never ahead of it.

const ENDED = (c) => !["processing", "requested"].includes(c.status);

const player = (() => {
  let c, samples = [], at = 0, seen = 0, playing = false, paused = false, turn = 0, drawn = "";
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));

  const resting = () => ["ready_for_approval", "approved"].includes(c.status) || c.stages[8]?.state === "failed" ? 9 : 8;
  const sameVendor = () => samples.find((s) => s.request.type === c.request.type && [s.form.legal_name, s.form.trade_name].includes(c.vendor_name));
  const sampleOf = () => samples.find((s) => s.reply && c.version === 1 && [s.form.legal_name, s.form.trade_name].includes(c.vendor_name));

  // The page follows the run. Someone who scrolls takes over, until they press the button.
  let following = true;
  const band = document.querySelector(".run");
  const scroll = (top) => scrollTo({ top, behavior: CALM ? "auto" : "smooth" });
  const toStage = () => scroll(document.querySelector("header").offsetHeight);
  // Scrolls only as far as needed to see the whole node, or its top if it is too tall.
  function bringIntoView(node) {
    if (!following || !node) return;
    const { top, bottom, height } = node.getBoundingClientRect();
    const start = band.offsetHeight + 16, end = innerHeight - 20;
    const by = top < start || height > end - start ? top - start : Math.max(0, bottom - end);
    if (Math.abs(by) > 4) scroll(scrollY + by);
  }
  function follows(yes) {
    following = yes;
    $("follow").hidden = yes || !playing;
  }
  const letGo = () => { if (playing && following && !viewer.box.open) follows(false); };
  addEventListener("wheel", letGo, { passive: true });
  addEventListener("touchmove", letGo, { passive: true });
  addEventListener("pointerdown", (event) => { if (event.clientX >= document.documentElement.clientWidth) letGo(); });
  addEventListener("keydown", (event) => {
    const scrolls = ["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown"].includes(event.key) || event.key === " " && !event.target.closest("button, a, input, textarea, summary");
    if (scrolls) letGo();
  });
  $("follow").onclick = () => { follows(true); toStage(); };

  // Waits, but not while paused. Ends early when another turn has started or Next is pressed.
  let hurry = false, looking = false;  // looking: a file is open over the page.
  async function hold(ms, mine) {
    for (let left = ms; (left > 0 || paused || looking) && !hurry && mine === turn; left -= paused || looking ? 0 : 50) await wait(50);
  }

  // The real run can be ahead of the picture, so the page keeps asking and the label about the AI stays true.
  async function keepAsking(mine) {
    while (mine === turn && !ENDED(c)) {
      await wait(500);
      if (mine === turn && !ENDED(c)) await fetchCase().then(controls).catch(() => {});
    }
  }

  let asked = 0, answered = 0;
  async function fetchCase() {
    const mine = ++asked, fresh = await api(`/api/cases/${id}`);
    if (mine < answered) return;  // A newer answer is already on the page.
    answered = mine;
    if (fresh.version && (c?.version !== fresh.version || c.documents.length !== fresh.documents.length)) await sent.load();
    // Mira answered about the case as it was, so an old answer goes when the case changes.
    if (c && (c.status !== fresh.status || c.version !== fresh.version)) $("answer").replaceChildren();
    c = fresh;
    document.title = `${c.vendor_name}: ${STATUS[c.status][0]}`;
    $("name").textContent = c.vendor_name.replace(/ Private Limited$/, "");
    $("name").title = c.vendor_name;
    $("about").textContent = `Case ${c.id}. ${c.request.type === "bank_change" ? "Change of bank account, asked for" : `${c.request.supplies}. Asked for`} by ${c.request.requester}, ${c.request.department}.`;
    $("unsent").hidden = c.status !== "requested";
    $("link").href = `/form/${c.link_code}`;
    $("history").replaceChildren(...c.history.map((h) => el("tr", {},
      el("td", { className: "soft small" }, when(h.at)), el("td", {}, h.who), el("td", {}, h.what))));
  }

  const bar = chapters($("map"));
  let filming = false;  // The film plays the run. Without it the stages are shown as cards, one below the other.
  function roll(on) {
    filming = on;
    document.body.classList.toggle("filming", on);
    if (!on) film.stop();
  }
  new ResizeObserver(() => document.documentElement.style.setProperty("--band", `${band.offsetHeight}px`)).observe(band);

  function line() {
    $("map").hidden = !c.stages.length;
    if (!c.stages.length) return;
    const states = c.stages.map((s) => s.number <= seen ? s.state : s.number === at ? "running" : "waiting");
    const end = ENDED(c) && seen >= resting() ? endOf(c.status)?.id : undefined;
    const open = (number) => { document.activeElement?.blur(); halt(); at = number; draw(); toStage(); };
    bar.show({
      states: states.slice(0, 8), looking: at < 9 && !(end && at >= 8) ? at : 0, end, onStop: open, onEnd: () => open(resting()),
    });
  }

  function controls() {
    $("controls").hidden = !c.stages.length;
    $("source").textContent = c.stages[2]?.state === "running" ? "The AI is reading the files right now..." : readBy(c.reading);
    $("source").className = `source ${c.stages[2]?.state === "running" ? "live" : c.reading?.source || ""}`;
    for (const name of ["pause", "next", "skip"]) $(name).hidden = !playing;
    $("replay").hidden = playing || !ENDED(c);
    $("again").hidden = playing || !ENDED(c) || c.status === "approved" || !sameVendor();
    $("pause").textContent = paused ? "Continue" : "Pause";
    $("follow").hidden = following || !playing;
    $("more").hidden = playing || !ENDED(c);
    $("ask-card").hidden = !c.checks.length || c.status === "not_read";
  }

  let reading;  // The document view of stage 3, while it is on screen.
  function draw() {
    line();
    controls();
    if (!at) return $("scene").replaceChildren();
    if (filming) return;
    const s = c.stages[at - 1];
    const busy = s.number > seen;
    const key = JSON.stringify([at, busy, busy || [c.status, c.version, c.questions, c.message?.sent_at, c.stages]]);
    if (key === drawn) return;  // Do not wipe a form that someone is filling in.
    drawn = key;
    reading = null;
    const reply = at === 1 && c.version > 1;
    const change = c.request.type === "bank_change" && CHANGE[at];
    const [, question, why] = reply ? ["", "The vendor sent a reply", "The whole case is checked again, because a reply can change anything."] : change || STAGES[at];
    // The result speaks for itself, so it gets the whole page.
    const ended = at >= 8 && ENDED(c) && !busy && s.state !== "skipped" && (at === resting() || at === 8);
    $("say").hidden = ended;
    const result = reply || at >= 8 && ENDED(c) && !busy ? "" : s.result;
    $("say").replaceChildren(el("h2", {}, question), el("p", { className: "soft" }, why),
      ...(result && !CHECKS[at] && at !== 3 ? [el("p", {}, el("strong", {}, result))] : []));
    $("scene").className = `scene${playing ? " moving" : ""}${ended ? " result" : ""}`;
    if (busy) {
      const files = at === 3 ? [el("div", { className: "wide reading" }, filePanel("The AI is reading these files", "", ...sent.now.files.map((f) => fileButton(f, sent.now.version))))] : [];
      return $("scene").replaceChildren(el("div", { className: "wide working" }, s.result || "Working on it..."), ...files);
    }
    const parts = at === 1 ? arrived(c)
      : at === 3 && c.documents.length ? readingScene()
      : CHECKS[at] && s.state !== "skipped" ? checks(c, at)
      : ended ? outcome(c, sampleOf())
      : [el("div", { className: "wide working" }, s.result || "This stage has not been reached.")];
    $("scene").replaceChildren(...parts);
    if (reading && !playing) reading.open(0).then(() => reading?.point(0));
  }

  function readingScene() {
    reading = documents(sent.now.files, sent.now.version, halt);
    return [el("div", { className: "wide" }, reading.tabs), ...reading.nodes];
  }

  // Stop the walk where it is, because the visitor wants to look around.
  function halt() {
    if (!playing) return;
    turn++;
    playing = paused = false;
    roll(false);
    seen = 9;
    if (!ENDED(c)) follow();
    drawn = "";
    $("scene").classList.remove("moving");
    controls();
  }

  async function follow() {
    while (!ENDED(c)) { await wait(400); await fetchCase(); line(); controls(); }
  }

  async function readAloud(mine) {
    for (const [i, d] of sent.now.files.entries()) {
      if (mine !== turn || hurry) return;
      await reading.open(i);
      bringIntoView(reading.nodes[0]);
      await hold(700, mine);
      for (let f = 0; f < d.fields.length && mine === turn && !hurry; f++) {
        reading.point(f);
        await hold(900, mine);
      }
      if (!d.fields.length) await hold(1400, mine);
    }
  }

  // Each result appears a second after the one before it, and the page moves down with them.
  async function showChecks(mine) {
    const items = [...document.querySelectorAll(".checks li")];
    for (const [i, item] of items.entries()) {
      // A problem stays on screen long enough to read before the next result moves the page.
      const before = items[i - 1];
      await hold(!before ? 200 : before.className.includes("passed") || before.className.includes("skipped") ? 1000 : 4000, mine);
      if (mine !== turn || hurry) return;
      item.classList.add("shown");
      bringIntoView(item);
    }
    await hold(3000, mine);
  }

  async function play() {
    const mine = ++turn;
    playing = true;
    paused = hurry = false;
    at = 1;
    seen = 0;
    drawn = "";
    follows(true);
    await fetchCase();
    keepAsking(mine);
    if (c.stages.length && film.fits) return shoot(mine);
    while (mine === turn) {
      const s = c.stages[seen];
      if (!s || ENDED(c) && ["waiting", "running"].includes(s.state)) break;
      if (at !== s.number || !drawn) {
        at = s.number;
        if (following) toStage();
      }
      if (["waiting", "running"].includes(s.state)) {  // The server is still at it.
        draw();
        await wait(300);
        await fetchCase();
        continue;
      }
      seen = at;
      hurry = false;
      draw();
      if (at === 3 && reading) await readAloud(mine);
      else if (at === 8 && ENDED(c)) await hold(resting() === 9 ? 2200 : 0, mine);
      else if (s.state === "skipped") await hold(at === 7 ? 1600 : 500, mine);
      else if (at === 1) await hold(3500, mine);
      else {
        await showChecks(mine);
        if (s.state !== "passed") await hold(1500, mine);
      }
    }
    if (mine === turn) finish(following);
  }

  // The same walk as a film. A scene only starts once the server has finished its stage.
  async function shoot(mine) {
    roll(true);
    controls();
    scrollTo({ top: 0, behavior: "instant" });
    film.start(c);
    const step = async (ms) => { await hold(ms, mine); return mine === turn && !hurry; };
    while (mine === turn && seen < 8) {
      const s = c.stages[seen];
      if (ENDED(c) && ["waiting", "running"].includes(s.state)) break;
      at = s.number;
      line();
      if (["waiting", "running"].includes(s.state) || at === 8 && !ENDED(c)) {  // The server is still at it.
        await film.idle(at, c, step);
        await wait(300);
        await fetchCase();
        continue;
      }
      hurry = false;
      // A stop that was skipped is passed without halting, except the one that says why nothing changed.
      if (s.state !== "skipped" || at === 7 && c.stages[5].state !== "skipped") await film.scene(at, c, step);
      if (mine !== turn) return;  // The visitor stopped the film to look around.
      seen = at;
      if (at < 8) at++;
      line();
    }
    hurry = false;
    if (mine === turn) finish(following);
  }

  function finish(move = false) {
    turn++;
    const filmed = filming;  // Then the page takes the film's place, without a scroll that anyone sees.
    playing = paused = false;
    roll(false);
    seen = 9;
    at = resting();
    drawn = "";
    history.replaceState(null, "", location.pathname);
    draw();
    if (move && filmed) scrollTo({ top: document.querySelector("header").offsetHeight, behavior: "instant" });
    else if (move) toStage();
  }

  // After an action. A refused one leaves the form as it is, unless the case itself has moved on.
  async function reload(refused) {
    const before = c.status;
    await fetchCase();
    if (ENDED(c) && !(refused && c.status === before)) finish(true);
  }

  // Holds the run while a file is open.
  function keepWaiting(yes) {
    looking = yes;
    film.pause(yes || paused);
    if (c) controls();
  }
  viewer.box.addEventListener("close", () => keepWaiting(false));

  $("pause").onclick = () => { paused = !paused; film.pause(paused); controls(); };
  $("next").onclick = () => { paused = false; film.pause(false); hurry = true; controls(); };
  $("skip").onclick = async () => {
    turn++;
    await follow();
    finish(true);
  };
  $("replay").onclick = () => play().catch(showProblem);
  // The same form and files as a new case, so the AI reads them again.
  $("again").onclick = () => during($("again"), async () => { location.href = `/case/${await startSample(sameVendor())}#play`; });
  $("ask").onsubmit = (event) => {
    event.preventDefault();
    during(event.submitter, async () => {
      $("answer").replaceChildren(el("p", { className: "soft" }, "Mira is reading the case..."));
      try {
        const reply = await postJson(`/api/cases/${id}/ask`, { question: $("ask").question.value });
        $("answer").replaceChildren(el("p", { className: "reply" }, reply.answer), ...reply.policy.map((p) =>
          el("details", {}, el("summary", {}, `Policy ${p.id}. ${p.title}`), el("p", {}, p.text))));
      } catch (error) {
        $("answer").replaceChildren();
        throw error;
      }
    });
  };

  async function begin() {
    samples = await api("/api/samples");
    await fetchCase();
    if (c.status === "requested") return;
    if (location.hash === "#play" || !ENDED(c)) await play();
    else finish();
  }
  return { begin, play, reload, wait: keepWaiting };
})();
player.begin().catch(showProblem);
