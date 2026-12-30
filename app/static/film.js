// The run as a short animated film. The vendor's folder rides the route from left to right and the
// camera goes with it. Every stop shows what the app really did there: the scenes are drawn from the
// saved results of this case, so nothing on screen is made up. player.js decides when a scene starts.

const film = (() => {
  const W = 1280, H = 600, PITCH = 1420, GROUND = 500, CART = 70, WHEEL = 15;
  const TRAVEL = 1350;
  const box = $("film");
  let c, at = 0, step, world, far, cart, caption, panels = [], waited = 0, clock;

  // ---- Small tools ----

  const put = (node, x, y, w, h) => {
    Object.assign(node.style, { left: `${x}px`, top: `${y}px`, ...(w ? { width: `${w}px` } : {}), ...(h ? { height: `${h}px` } : {}) });
    return node;
  };
  const div = (className, ...children) => el("div", { className }, ...children);
  const shape = (className) => el("i", { className, ariaHidden: "true" });
  const SPRING = "cubic-bezier(.2, 1.3, .4, 1)", SMOOTH = "cubic-bezier(.45, 0, .2, 1)";
  const animate = (node, frames, duration, more = {}) => node.animate(frames, { duration, easing: SMOOTH, fill: "both", ...more });
  const enter = (node, delay = 0) => animate(node, [{ opacity: 0, transform: "translateY(18px)" }, { opacity: 1, transform: "none" }], 450, { delay, easing: SPRING, fill: "backwards" });
  const shake = (node) => animate(node, [0, -9, 8, -6, 4, 0].map((x) => ({ translate: `${x}px` })), 480, { easing: "ease-out" });

  // Moves a node in an arc, from its place to another one, or the other way round.
  function arc(node, x, y, scale, duration, { back = false, delay = 0, lift = 90 } = {}) {
    const frames = [{ transform: "none", offset: 0 }, { transform: `translate(${x * 0.45}px, ${Math.min(0, y) - lift}px) scale(${(1 + scale) / 2})`, offset: 0.5 },
      { transform: `translate(${x}px, ${y}px) scale(${scale})`, offset: 1 }];
    return animate(node, back ? frames.map((f) => ({ ...f, offset: 1 - f.offset })).reverse() : frames, duration, { delay, easing: "ease-in-out" });
  }

  function say(text, tone = "") {
    if (!text || caption.dataset.text === text) return;
    caption.dataset.text = text;
    const line = el("p", { className: tone }, text);
    caption.replaceChildren(line);
    animate(line, [{ opacity: 0, transform: "translateX(-26px)" }, { opacity: 1, transform: "none" }], 420);
  }

  const good = (x) => x.outcome !== "failed" || x.accepted;
  const clean = (text) => text.replace(" Not checked with the GST portal.", "");
  const tone = (x) => x.outcome === "passed" || x.accepted ? "good" : good(x) ? "" : x.action === "reject" ? "bad" : "wait";
  const found = (number) => c.checks.find((x) => x.check_number === number && x.outcome !== "not_needed");
  const signOf = (x) => x.accepted || x.outcome === "passed" ? "✓" : x.outcome === "failed" ? x.action === "reject" ? "✕" : "!" : "–";
  const stamp = (x) => {
    const node = el("b", { className: `f-stamp ${tone(x)}` }, signOf(x));
    animate(node, [{ opacity: 0, transform: "scale(2.4) rotate(-20deg)" }, { opacity: 1, transform: "none" }], 320, { easing: SPRING });
    return node;
  };
  // A problem stays on screen long enough to read.
  const reading = (x) => good(x) ? 1300 : 4200;

  // ---- The set ----

  function person(color = "#2b5fd9") {
    const node = div("f-person", shape("head"), shape("body"));
    node.style.setProperty("--shirt", color);
    return node;
  }

  function page(file, version, w = 96, h = 124) {
    const node = div("f-page", el("img", { src: address(file, version, "/page/1"), alt: "" }), el("span", {}, capital(file.label)));
    node.style.setProperty("--w", `${w}px`);
    node.style.setProperty("--h", `${h}px`);
    return node;
  }

  const formPage = (w = 96, h = 124) => {
    const node = div("f-page form", div("sheet", ...Array.from({ length: 6 }, () => shape("line"))), el("span", {}, "Form"));
    node.style.setProperty("--w", `${w}px`);
    node.style.setProperty("--h", `${h}px`);
    return node;
  };

  function build(fresh) {
    c = fresh;
    at = 0;
    clearInterval(clock);
    far = div("f-far", ...Array.from({ length: 34 }, (_, i) => {
      const h = 120 + (i * 97) % 210;
      return put(div("f-block"), i * 190 - 300, GROUND - h, 120 + (i * 53) % 60, h);
    }));
    panels = STOPS.map(([title, who], i) => {
      const change = c.request.type === "bank_change" && CHANGE[i + 1], reply = i === 0 && c.version > 1;
      const question = reply ? "The vendor sent a reply" : (change || STAGES[i + 1])[1];
      const by = reply || change ? "Vendor" : who;
      const set = div("f-set");
      const panel = div("f-panel", div("f-title", el("span", { className: `f-who ${by.toLowerCase()}` }, by), el("h2", {}, question)), set, shape("f-post"));
      panel.set = set;
      return put(panel, i * PITCH, 0, W, H);
    });
    const name = c.vendor_name.replace(/ Private Limited$/, "");
    cart = div("f-cart", div("f-folder", shape("tab"), shape("sheets"), div("front", name)), shape("f-chassis"), shape("f-wheel one"), shape("f-wheel two"));
    world = div("f-world", shape("f-ground"), shape("f-line"), shape("f-done"), ...panels, cart);
    caption = div("f-caption");
    caption.setAttribute("aria-live", "polite");
    box.replaceChildren(far, world, caption);
    fit();
    drive(-420, 0);
    camera(0, 0);
  }

  // The scene is drawn on a fixed canvas and scaled, so it looks the same on every screen.
  function fit() {
    if (!world) return;
    const top = document.querySelector(".run").offsetHeight, height = Math.min(Math.max(380, innerHeight - top), box.clientWidth / W * H * 1.25);
    box.style.height = `${height}px`;
    const scale = Math.min(box.clientWidth / W, height / H);
    box.style.setProperty("--scale", scale);
    box.style.setProperty("--left", `${(box.clientWidth - W * scale) / 2}px`);
    box.style.setProperty("--top", `${(height - H * scale) * 0.55}px`);
  }
  new ResizeObserver(() => { if (!box.hidden) fit(); }).observe(box);
  addEventListener("resize", () => { if (!box.hidden) fit(); });

  function camera(x, duration = TRAVEL) {
    for (const [node, share] of [[world, 1], [far, 0.3]]) {
      node.style.transition = `transform ${duration}ms cubic-bezier(.5, 0, .15, 1)`;
      node.style.transform = `translateX(${-x * share}px)`;
    }
  }

  // The wheels turn as far as the cart rolls.
  function drive(x, duration = TRAVEL) {
    const ease = `${duration}ms cubic-bezier(.45, .05, .25, 1)`;
    cart.style.transition = `translate ${ease}`;
    cart.style.translate = `${x}px 0`;
    for (const wheel of cart.querySelectorAll(".f-wheel")) {
      wheel.style.transition = `rotate ${ease}`;
      wheel.style.rotate = `${x / WHEEL}rad`;
    }
    const line = world.querySelector(".f-done");
    line.style.transition = `width ${ease}`;
    line.style.width = `${Math.max(0, x + 1000 + 80)}px`;
    if (duration) animate(cart.querySelector(".f-folder"), [{ rotate: "0deg" }, { rotate: "-5deg", offset: 0.25 }, { rotate: "4deg", offset: 0.82 }, { rotate: "0deg" }], duration + 250, { easing: "ease-in-out", fill: "none" });
  }

  const bump = () => animate(cart.querySelector(".f-folder"), [{ scale: "1" }, { scale: "1.07 .93" }, { scale: ".98 1.03" }, { scale: "1" }], 300, { fill: "none" });

  // Rolls to a stop. Stops that were skipped are passed without halting.
  async function go(number) {
    if (at === number) return;
    const far = Math.max(1, number - at), first = !at;
    at = number;
    clearInterval(clock);
    const time = first ? 1100 : TRAVEL + (far - 1) * 350, panel = panels[number - 1];
    say(" ");
    camera((number - 1) * PITCH, first ? 0 : time);
    drive((number - 1) * PITCH + CART, time);
    const [tag, title] = panel.firstChild.children;
    animate(tag, [{ opacity: 0, transform: "translateX(60px)" }, { opacity: 1, transform: "none" }], 600, { delay: time - 750 });
    animate(title, [{ opacity: 0, transform: "translateX(110px)" }, { opacity: 1, transform: "none" }], 700, { delay: time - 700 });
    if (await step(time)) panel.classList.add("lit");
  }

  // ---- 1. Someone asks for the vendor, and the vendor sends its papers ----

  async function requested(set) {
    const r = c.request, { files, version } = sent.now, change = r.type === "bank_change", reply = version > 1;
    let bubble;
    if (change || reply) {
      const mail = put(div("f-mail", shape("flap")), 320, 236);
      bubble = put(div("f-bubble", el("strong", {}, reply ? "Here is what you asked for" : "Please pay into a new account"),
        el("span", {}, `From ${c.from_email}`)), 500, 214, 330);
      set.append(mail, bubble);
      animate(mail, [{ opacity: 0, transform: "translateX(-160px) rotate(-14deg)" }, { opacity: 1, transform: "none" }], 700, { easing: SPRING });
    } else {
      const who = put(person(), 325, 268);
      bubble = put(div("f-bubble", el("strong", {}, r.reason), el("span", {}, `${r.requester}, ${r.department}`)), 480, 190, 330);
      set.append(who, bubble);
      animate(who, [{ opacity: 0, transform: "translateY(60px)" }, { opacity: 1, transform: "none" }], 550, { easing: SPRING });
    }
    animate(bubble, [{ opacity: 0, transform: "scale(.4)" }, { opacity: 1, transform: "none" }], 420, { delay: 450, easing: SPRING });
    say(reply ? "The vendor answered. The whole case is checked again." : change ? "A vendor we already pay asks for a new bank account." : `${r.requester} asks for a new vendor: ${r.supplies[0].toLowerCase()}${r.supplies.slice(1)}.`);
    if (!await step(2100)) return;

    const news = reply ? files.filter((f) => f.new) : files;
    const papers = [formPage(112, 146), ...news.map((f) => page(f, version, 112, 146))];
    // The person steps back, so every paper can be seen before it goes into the folder.
    for (const node of [...set.children]) animate(node, [{ opacity: 1, translate: "0 0" }, { opacity: 0, translate: "-90px 0" }], 400, { fill: "forwards" });
    const gap = Math.min(150, 880 / papers.length), left = 340;
    papers.forEach((node, i) => {
      put(node, left + i * gap, 225 + (i % 2) * 14);
      set.append(node);
      animate(node, [{ opacity: 0, transform: "translateX(420px) rotate(16deg)" }, { opacity: 1, transform: `rotate(${(i % 3 - 1) * 3}deg)` }], 650, { delay: i * 110, easing: SPRING });
    });
    say(`The vendor sends the form and ${news.length === 1 ? "1 document" : `${news.length} documents`}.`);
    if (!await step(1500 + papers.length * 110)) return;
    for (const [i, node] of papers.entries()) {
      arc(node, CART + 25 - (left + i * gap), 130, 0.45, 620, { lift: 150 }).finished.then(() => { node.style.visibility = "hidden"; bump(); }).catch(() => {});
      if (!await step(190)) return;
    }
    say("Everything travels together in one folder, from here to the decision.");
    await step(1500);
  }

  // ---- 2. Three lists are searched, one after the other ----

  const LISTS = { 10: "Blocked and active vendors", 11: "PAN numbers we have", 15: "Rejected and frozen cases" };

  async function known(set) {
    const mine = CHECKS[2].map(found).filter(Boolean);
    const rows = mine.map((x, i) => {
      const cards = Array.from({ length: 11 }, () => div("f-card", shape("line"), shape("line")));
      const row = put(div("f-list", el("span", {}, LISTS[x.check_number]), div("cards", ...cards)), 330, 142 + i * 116, 760);
      set.append(row);
      enter(row, i * 120);
      return { row, cards };
    });
    say("The app searches what the company already has.");
    if (!await step(900)) return;
    for (const [i, x] of mine.entries()) {
      const { row, cards } = rows[i], lens = put(div("f-lens"), 330, 160 + i * 116), hit = good(x) ? -1 : 7;
      set.append(lens);
      const far = hit < 0 ? 700 : hit * 69 + 12;
      animate(lens, [{ transform: "translateX(-40px)", opacity: 0 }, { opacity: 1, offset: 0.08 }, { transform: `translateX(${far}px)`, opacity: 1 }], 1150, { easing: "cubic-bezier(.4, 0, .5, 1)" });
      cards.slice(0, hit < 0 ? 11 : hit).forEach((card, n) => animate(card, [{ transform: "none" }, { transform: "translateY(-9px)" }, { transform: "none" }], 320, { delay: 90 + n * 95 }));
      if (!await step(1150)) return;
      if (hit >= 0) { cards[hit].classList.add(tone(x)); shake(cards[hit]); }
      else animate(lens, [{ opacity: 1, transform: `translateX(${far}px)` }, { opacity: 0, transform: `translateX(${far + 50}px)` }], 250);
      row.append(stamp(x));
      say(clean(x.message), tone(x));
      if (!await step(good(x) ? 850 : 4200)) return;
    }
    await step(500);
  }

  // ---- 3. The AI reads. Until it answers, the light keeps moving over the pages ----

  let desk;
  function setDesk(set) {
    if (desk?.set === set) return desk;
    const view = put(div("f-desk"), 330, 140, 430, 340);
    const list = put(div("f-values"), 810, 140, 420), total = put(div("f-total"), 810, 440, 420);
    set.append(view, list, total);
    return desk = { set, view, list, total };
  }

  async function lay(file, version, number) {
    const { view } = desk, old = view.querySelector(".f-paper");
    if (old) animate(old, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translate(90px, -30px) scale(.9)" }], 350).finished.then(() => old.remove()).catch(() => {});
    const picture = el("img", { src: address(file, version, `/page/${number}`), alt: "" });
    const paper = div("f-paper", div("f-roll", picture)), light = shape("f-light");
    paper.append(light);
    view.append(paper);
    animate(paper, [{ opacity: 0, transform: "translate(-260px, 180px) scale(.25) rotate(-12deg)" }, { opacity: 1, transform: "none" }], 520);
    await picture.decode().catch(() => {});
    return { paper, picture, roll: paper.firstChild, light };
  }

  const sweep = (light, times = 1) => animate(light, [{ left: "-14%" }, { left: "104%" }], 850, { delay: 380, iterations: times, direction: "alternate", easing: "ease-in-out" });

  // Shows that the AI is at work, for as long as it takes.
  function idle(number) {
    if (number !== 3 || clock) return;
    setDesk(panels[2].set);
    const { files, version } = sent.now, started = performance.now();
    let i = 0;
    const next = async () => {
      const { light } = await lay(files[i++ % files.length], version, 1);
      sweep(light, 2);
    };
    next();
    say(`The AI is reading ${files.length === 1 ? "the file" : `${files.length} files`} right now.`, "live");
    clock = setInterval(() => {
      if (box.classList.contains("paused")) return;
      waited = (performance.now() - started) / 1000;
      next();
    }, 2300);
  }

  async function read(set) {
    clearInterval(clock);
    clock = null;
    setDesk(set);
    const { files, version } = sent.now, { view, list, total } = desk;
    let count = 0;
    for (const [i, file] of files.entries()) {
      say("The AI only reads. It has to point at the exact words, and it decides nothing.");
      const heading = el("h3", {}, capital(file.label), el("small", {}, `${i + 1} of ${files.length}`));
      list.replaceChildren(heading);
      const [shown, places] = await Promise.all([lay(file, version, file.fields[0]?.page || 1), api(address(file, version, "/marks")).catch(() => ({}))]);
      sweep(shown.light);
      if (!await step(1050)) return;
      if (isWrong(file)) {
        const text = file.readable ? `This is not the ${file.label}.` : "The AI cannot read this file, so it says so and does not guess.";
        list.append(div("f-value wait", el("strong", {}, file.readable ? "A different document" : "Not readable")));
        shake(shown.paper);
        say(text, "wait");
        if (!await step(3000)) return;
        continue;
      }
      for (const [n, field] of file.fields.entries()) {
        const row = div("f-value", el("span", {}, words(field.name)), el("strong", {}, field.value));
        list.append(row);
        const place = field.page === (file.fields[0]?.page || 1) && places[field.name];
        let from = [-300, 60];
        if (place) {
          const [left, top, width, height] = place, high = shown.picture.clientHeight, room = view.clientHeight;
          const roll = Math.min(Math.max(0, high * (top + height / 2) / 100 - room / 2), Math.max(0, high - room));
          shown.roll.style.translate = `0 ${-roll}px`;
          const mark = shape("f-mark");
          Object.assign(mark.style, { left: `${left - 0.8}%`, top: `${top - 0.6}%`, width: `${width + 1.6}%`, height: `${height + 1.2}%` });
          shown.roll.append(mark);
          animate(mark, [{ clipPath: "inset(0 100% 0 0)" }, { clipPath: "inset(0 0 0 0)" }], 260);
          from = [330 + 430 * left / 100 - 810, 140 + high * top / 100 - roll - (190 + n * 66)];
        }
        animate(row, [{ opacity: 0, transform: `translate(${from[0]}px, ${from[1]}px) scale(.55)` }, { opacity: 1, offset: 0.3 }, { opacity: 1, transform: "none" }], 560, { delay: 180 });
        total.replaceChildren(el("b", {}, String(++count)), count === 1 ? "value read" : "values read");
        if (!await step(620)) return;
      }
      if (!await step(450)) return;
    }
    if (c.reading?.source === "now") say(`${readBy(c.reading).replace(/ for this run/, "").replace(/ seconds, .*$/, " seconds.")}`);
    await step(1300);
  }

  // ---- 4. Every paper has a place, and an empty place is a missing paper ----

  async function complete(set) {
    const x = found(1), { files, version } = sent.now;
    const needed = x?.evidence.filter((e) => e.label === "Needed").map((e) => e.value) || [];
    const labels = needed.length ? needed : files.map((f) => f.label);
    const slots = [["form", null], ...labels.map((label) => [label, files.find((f) => f.label === label)])];
    const gap = Math.min(170, 900 / slots.length), w = Math.min(130, gap - 16), h = w * 1.3, left = 330 + (900 - gap * slots.length) / 2;
    const frames = slots.map(([label], i) => {
      const frame = put(div("f-slot", el("span", {}, capital(label))), left + i * gap, 200, w, h);
      set.append(frame);
      enter(frame, i * 70);
      return frame;
    });
    say(`This vendor needs the form and ${labels.length} documents.`);
    if (!await step(1100)) return;
    for (const [i, [label, file]] of slots.entries()) {
      const frame = frames[i], x0 = left + i * gap;
      if (label !== "form" && !file) {
        frame.classList.add("missing");
        frame.prepend(el("b", {}, "?"));
        shake(frame);
        say(`The ${label} is missing.`, "wait");
        if (!await step(1500)) return;
        continue;
      }
      const paper = file ? page(file, version, w, h) : formPage(w, h);
      paper.lastChild.remove();
      frame.append(paper);
      arc(paper, CART + 40 - x0, 190, 0.35, 560, { back: true, lift: 120 });
      if (!await step(430)) return;
      frame.classList.add(file && isWrong(file) ? "wrong" : "full");
      const sign = el("b", { className: `f-stamp ${file && isWrong(file) ? "wait" : "good"}` }, file && isWrong(file) ? "!" : "✓");
      animate(sign, [{ transform: "scale(0)" }, { transform: "none" }], 260, { easing: SPRING });
      frame.append(sign);
      if (!await step(120)) return;
    }
    for (const check of CHECKS[4].map(found).filter(Boolean)) {
      say(clean(check.message), tone(check));
      if (!await step(reading(check))) return;
    }
  }

  // ---- 5. Each number is read character by character ----

  // Boxes with one character each. The ones in `off` are the ones that differ.
  const cells = (value, off = () => false) => {
    const node = div("f-cells", ...[...value].map((letter, i) => el("i", { className: off(i) ? "off" : "" }, letter)));
    node.style.setProperty("--cell", `${Math.min(38, 640 / value.length)}px`);
    return node;
  };
  const light = (node, state) => [...node.children].forEach((cell, i) => {
    setTimeout(() => cell.classList.add(state), 0);
    cell.style.transitionDelay = `${i * 45}ms`;
    animate(cell, [{ transform: "none" }, { transform: "translateY(-7px)" }, { transform: "none" }], 260, { delay: i * 45, fill: "none" });
  });

  const PARTS = { GSTIN: [[2, "State"], [10, "The PAN again"], [3, "Check digit last"]], PAN: [[3, ""], [1, "Type"], [6, ""]] };

  async function valid(set) {
    const rows = CHECKS[5].map(found).filter(Boolean).flatMap((x) => x.evidence.filter((e) => e.label !== "State").map((e, i, all) => ({ x, e, last: i === all.length - 1 })));
    const high = Math.min(74, 340 / Math.max(1, rows.length));
    rows.forEach((row, i) => {
      row.cells = cells(row.e.value);
      const parts = PARTS[row.e.label], fits = parts && row.e.value.length === parts.reduce((sum, [n]) => sum + n, 0);
      const under = fits ? div("f-parts", ...parts.map(([n, text]) => Object.assign(el("small", { className: text ? "" : "none" }, text), { style: `width: calc(var(--cell) * ${n})` }))) : null;
      if (under) under.style.setProperty("--cell", row.cells.style.getPropertyValue("--cell"));
      row.node = put(div("f-number", el("span", {}, row.e.label), el("div", {}, row.cells, under)), 330, 140 + i * high, 900);
      set.append(row.node);
      enter(row.node, i * 90);
    });
    say("Tax and bank numbers follow fixed rules, so a typo shows at once.");
    if (!await step(1100)) return;
    for (const { x, e, cells: boxes, node, last } of rows) {
      light(boxes, tone(x) || "seen");
      if (!await step(e.value.length * 45 + 180)) return;
      node.append(stamp(x));
      if (!good(x)) shake(node);
      if (last) say(clean(x.message), tone(x));
      if (!await step(last ? good(x) ? 1100 : 4200 : 150)) return;
    }
    if (!rows.length) say(c.stages[4].result);
    await step(500);
  }

  // ---- 6. The name on every paper has to line up ----

  const TITLES = { 6: "Papers match the form", 7: "GST number and PAN belong together", 8: "Bank account is the vendor's own", 9: "No other vendor uses these details" };

  async function consistent(set) {
    const mine = CHECKS[6].map(found).filter(Boolean), { files } = sent.now;
    const names = [["Form", c.form.legal_name], ...files.map((f) => [f.label, f.fields.find((x) => ["legal_name", "name", "account_name"].includes(x.name))?.value]),
      ...(c.form.trade_name && c.form.trade_name !== c.form.legal_name ? [["Trade name", c.form.trade_name]] : []),
      ...(c.request.type === "bank_change" && c.trusted ? [["Vendor on file", c.trusted.legal_name]] : [])].filter(([, name]) => name);
    const high = Math.min(62, 340 / names.length);
    // A strip that a failed check points at is pushed out of line.
    const wrong = (label) => mine.find((x) => !good(x) && [6, 8].includes(x.check_number) && label !== "Form" && label !== "Vendor on file"
      && (x.check_number === 8 ? label === "cancelled cheque" : x.evidence.some((e) => e.source.toLowerCase().includes(label.toLowerCase()) && /name/i.test(e.label))));
    const strips = names.map(([label, name], i) => {
      const strip = put(div("f-strip", el("span", {}, capital(label)), el("strong", {}, name)), 330, 140 + i * high, 545, high - 10);
      set.append(strip);
      const side = i % 2 ? 1 : -1;
      animate(strip, [{ opacity: 0, transform: `translateX(${side * 300}px) rotate(${side * 7}deg)` }, { opacity: 1, transform: `translateX(${side * 46}px) rotate(${side * 1.6}deg)` }], 600, { delay: i * 90, easing: SPRING });
      return { strip, side, problem: wrong(label) };
    });
    say("The money must go to the business on the tax papers, and to nobody else.");
    if (!await step(1500)) return;
    const checks = mine.map((x, i) => {
      const row = put(div("f-check", el("i"), el("span", {}, TITLES[x.check_number])), 915, 146 + i * 82, 320);
      set.append(row);
      enter(row, i * 80);
      return row;
    });
    for (const { strip, side, problem } of strips) {
      animate(strip, [{ transform: `translateX(${side * 46}px) rotate(${side * 1.6}deg)` }, { transform: problem ? "translateX(0)" : "none" }], 480);
      setTimeout(() => strip.classList.add(problem ? "touch" : "set"), 300);
    }
    if (!await step(750)) return;
    for (const { strip, problem } of strips) {
      if (!problem) continue;
      strip.classList.add(tone(problem));
      animate(strip, [{ transform: "none" }, { transform: "translateX(30px) rotate(1.2deg)" }], 420, { easing: SPRING });
    }
    for (const [i, x] of mine.entries()) {
      checks[i].firstChild.replaceWith(stamp(x));
      checks[i].classList.add("on");
      if (!good(x)) shake(checks[i]);
      say(clean(x.message), tone(x));
      if (!await step(reading(x))) return;
    }
  }

  // ---- 7. Before and now, one above the other ----

  async function changed(set) {
    const bank = found(12), mail = found(13), f = c.form;
    if (!bank && !mail) {
      const now = put(div("f-note", el("span", {}, "Now"), el("strong", {}, `Account ${f.account_number}`)), 790, 230, 400);
      const old = put(div("f-note none", el("span", {}, "Before"), el("strong", {}, "Nothing on file yet")), 340, 230, 400);
      set.append(old, now);
      enter(old);
      enter(now, 150);
      say(`${c.stages[6].result}.`);
      return void await step(2300);
    }
    const pairs = [];
    const add = (x, label, old, now) => old && now && pairs.push({ x, label, old, now });
    const from = (x, start) => x?.evidence.find((e) => e.label.startsWith(start))?.value;
    add(bank, "Bank account", from(bank, "Account number before") || f.account_number, from(bank, "Account number now") || f.account_number);
    add(mail, "Email", from(mail, "Email on file") || c.from_email, from(mail, "Sent from") || c.from_email);
    const blocks = pairs.map(({ x, label, old, now }, i) => {
      const off = (n) => old[n] !== now[n], top = cells(old), under = cells(now, off);
      const node = put(div("f-pair", el("h3", {}, label), div("", el("span", {}, "Before"), top), div("", el("span", {}, "Now"), under)), 330, 136 + i * 176, 900);
      set.append(node);
      enter(node, i * 160);
      return { x, node, top, under };
    });
    say("Slipping a new bank account into a message is a known payment fraud.");
    if (!await step(1900)) return;
    for (const { x, node, top, under } of blocks) {
      light(top, "seen");
      light(under, "seen");
      if (!await step(top.children.length * 45 + 300)) return;
      node.classList.add(good(x) ? "good" : "wait", "done");
      node.firstChild.append(stamp(x));
      if (!good(x)) shake(under);
      say(clean(x.message), tone(x));
      if (!await step(reading(x))) return;
    }
  }

  // ---- 8. The rules are tried in order, and the line turns to the one that fits ----

  async function decision(set) {
    const end = endOf(c.status), X = 880, Y = (i) => 166 + i * 74;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    // Each branch leaves the ground a little later than the one above it.
    const way = (i) => { const turn = 330 + i * 42, up = GROUND - Y(i); return [turn, up]; };
    svg.innerHTML = ENDS.map((e, i) => { const [turn, up] = way(i); return `<path id="f-${e.id}" pathLength="1" stroke="${e.color}" d="M${turn - 30} ${GROUND}H${turn}L${turn + up} ${Y(i)}H${X}"/>`; }).join("");
    set.append(svg);
    [...svg.children].forEach((path, i) => animate(path, [{ strokeDasharray: "0 1" }, { strokeDasharray: "1 1" }], 750, { delay: i * 80 }));
    const signs = ENDS.map((e, i) => {
      const sign = put(div("f-end", shape("dot"), el("strong", {}, e.title), el("span", {}, e.note)), X - 14, Y(i) - 22, 390);
      sign.style.setProperty("--end", e.color);
      set.append(sign);
      enter(sign, 350 + i * 80);
      return sign;
    });
    say("Fixed rules pick the way. The strictest comes first, and the AI has no say in it.");
    if (!await step(2100)) return;
    const picked = ENDS.indexOf(end);
    for (let i = ENDS.length - 1; i >= 0; i--) {  // The same order as in decide.py.
      signs[i].classList.add("asked");
      if (!await step(i === picked ? 350 : 420)) return;
      if (i === picked) break;
      signs[i].classList.add("no");
      svg.children[i].classList.add("no");
    }
    ENDS.forEach((_, i) => { if (i !== picked) { signs[i].classList.add("no"); svg.children[i].classList.add("no"); } });
    if (picked < 0) return void await step(1500);
    signs[picked].classList.add("yes");
    svg.children[picked].classList.add("yes");
    const [turn, up] = way(picked), zero = (at - 1) * PITCH, half = 85;
    const stops = [[CART, 0, 0], [turn - half, 0, 0], [turn + up - half, -up, -8], [X - 160, -up, 0]];
    const lengths = stops.map(([x, y], i) => i ? Math.hypot(x - stops[i - 1][0], y - stops[i - 1][1]) : 0), all = lengths.reduce((a, b) => a + b);
    let gone = 0;
    animate(cart, stops.map(([x, y, tilt], i) => ({ translate: `${zero + x}px ${y}px`, rotate: `${tilt}deg`, scale: i > 1 ? ".55" : "1", offset: Math.min(1, (gone += lengths[i]) / all) })), 1900, { easing: "cubic-bezier(.5, 0, .2, 1)" });
    for (const wheel of cart.querySelectorAll(".f-wheel")) animate(wheel, [{ rotate: `${(zero + CART) / WHEEL}rad` }, { rotate: `${(zero + CART + all) / WHEEL}rad` }], 1900);
    if (!await step(1900)) return;
    const [title, text] = OUTCOME[c.status] || ["This vendor is now active", `${c.approved_by} approved it.`];
    animate(signs[picked], [{ scale: "1" }, { scale: "1.16" }, { scale: "1.08" }], 420, { easing: SPRING });
    say(`${title.replace(/\.$/, "")}. ${text}`, end.id === "approve" ? "good" : ["reject", "call"].includes(end.id) ? "bad" : "wait");
    await step(3400);
  }

  const SCENES = [requested, known, read, complete, valid, consistent, changed, decision];

  return {
    // Phones are too narrow for the scenes, and some people have asked for less movement.
    get fits() { return !CALM && innerWidth >= 760; },
    start(fresh) { box.hidden = false; desk = null; clock = null; build(fresh); },
    // wait: holds for a moment, and says whether the scene may go on.
    async scene(number, fresh, wait) { c = fresh; step = wait; await go(number); if (await step(0)) await SCENES[number - 1](panels[number - 1].set); },
    async idle(number, fresh, wait) { c = fresh; step = wait; await go(number); idle(number); },
    pause(yes) {
      if (box.classList.toggle("paused", yes)) box.getAnimations({ subtree: true }).forEach((a) => { if (a.playState === "running") a.pause(); });
      else box.getAnimations({ subtree: true }).forEach((a) => { if (a.playState === "paused") a.play(); });
    },
    stop() { clearInterval(clock); clock = null; box.hidden = true; box.classList.remove("paused"); },
    fit,
  };
})();

// The thin bar above the film: one part for each stop, like the chapters of a video.
function chapters(box) {
  const parts = STOPS.map(([title]) => el("button", { type: "button", className: "part" }, el("i", {}, el("i")), el("span", {}, title)));
  const last = el("button", { type: "button", className: "part last" }, el("i", {}, el("i")), el("span", {}, "Result"));
  box.classList.add("chapters");
  box.replaceChildren(...parts, last);
  return {
    show({ states, end, looking, onStop, onEnd }) {
      parts.forEach((part, i) => {
        const word = states[i];
        part.className = `part ${word}${looking === i + 1 ? " here" : ""}`;
        part.lastChild.replaceChildren(...(SIGNS[word] ? [el("b", {}, `${SIGNS[word]} `)] : []), STOPS[i][0]);
        part.disabled = word === "waiting" || word === "running";
        part.onclick = () => onStop(i + 1);
        if (looking === i + 1) part.setAttribute("aria-current", "step"); else part.removeAttribute("aria-current");
      });
      const reached = ENDS.find((e) => e.id === end);
      last.className = `part last${reached ? ` passed${looking ? "" : " here"}` : ""}`;
      last.style.setProperty("--end", reached?.color || "");
      last.lastChild.textContent = reached?.title || "Result";
      last.disabled = !reached;
      last.onclick = onEnd;
    },
  };
}
