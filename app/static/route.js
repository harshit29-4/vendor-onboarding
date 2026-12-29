// The route map: every vendor travels the same stops, and the decision sends it to one of five ends.
// The start page shows it empty, a run shows where the vendor is, and past runs show how many ended where.

const STOPS = [["Requested", "Employee"], ["Known?", "Code"], ["Read", "AI"], ["Complete?", "Code"],
  ["Valid?", "Code"], ["Consistent?", "Code"], ["Changed?", "Code"], ["Decision", "Code"]];
// In the order they stand on the map, from top to bottom.
const ENDS = [
  { id: "approve", title: "Approval", note: "a person's click", color: "#0b7a43", statuses: ["ready_for_approval", "approved"] },
  { id: "vendor", title: "Ask the vendor", note: "one clear message", color: "#a86200", statuses: ["pending_vendor"] },
  { id: "review", title: "Ask a reviewer", note: "when rules can't settle it", color: "#101314", statuses: ["pending_reviewer"] },
  { id: "call", title: "Call the vendor", note: "frozen until then", color: "#2b5fd9", statuses: ["frozen"] },
  { id: "reject", title: "Reject", note: "with the reason", color: "#c22a14", statuses: ["rejected"] },
];
const endOf = (status) => ENDS.find((end) => end.statuses.includes(status));
const SIGNS = { passed: "✓", failed: "✕", attention: "!", stopped: "!", skipped: "–" };

function routeMap(box, { gap = 50 } = {}) {
  const TOP = 20;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const train = el("span", { className: "train", hidden: true, ariaHidden: "true" }, el("b"));
  const stops = STOPS.map(([title, who], i) => el("button", { type: "button", className: i === 7 ? "stop fork" : "stop", disabled: true },
    el("span", { className: "dot", ariaHidden: "true" }), el("span", { className: "title" }, title), el("span", { className: "who" }, who)));
  const ends = ENDS.map((end) => {
    const node = el("button", { type: "button", className: "end", disabled: true }, el("span", { className: "dot", ariaHidden: "true" }),
      el("span", { className: "title" }, end.title), el("span", { className: "who" }, end.note));
    node.style.setProperty("--end", end.color);
    return node;
  });
  const inner = el("div", { className: "route-inner" }, svg, ...stops, ...ends, train);
  box.classList.add("route");
  box.replaceChildren(inner);
  let state = {}, places, seenAt = null;

  // Lines are drawn in real pixels, so they keep their shape at every width.
  function lay() {
    // A window between a phone and a laptop gets smaller labels, so the whole map still fits.
    const tight = box.clientWidth >= 900 && box.clientWidth < 1080, LEFT = tight ? 40 : 50, RIGHT = tight ? 176 : 214;
    box.classList.toggle("tight", tight);
    const step = tight ? 36 : box.clientWidth < 700 ? 30 : innerHeight < 800 ? gap * 0.78 : gap;
    const width = inner.clientWidth, middle = TOP + 2 * step, fork = width - RIGHT - 2 * step - 70, last = width - RIGHT;
    const stopX = (i) => LEFT + i * (fork - LEFT) / 7;
    inner.style.height = `${middle + Math.max(2 * step + 26, 72)}px`;
    places = { stops: STOPS.map((_, i) => [stopX(i), middle]), ends: ENDS.map((_, i) => [last, middle + (i - 2) * step]) };
    stops.forEach((node, i) => Object.assign(node.style, { left: `${stopX(i)}px`, top: `${middle}px` }));
    ends.forEach((node, i) => Object.assign(node.style, { left: `${last}px`, top: `${places.ends[i][1]}px` }));
    svg.setAttribute("viewBox", `0 0 ${width} ${inner.offsetHeight}`);
    const path = (d, color, className = "") => `<path d="${d}" stroke="${color}" class="${className}"/>`;
    // The outer lines go under the inner ones, so each leaves the shared stretch cleanly.
    const branch = (i) => {
      const y = places.ends[i][1], turn = fork + 34;
      return path(`M${fork} ${middle}H${turn}L${turn + Math.abs(y - middle)} ${y}H${last}`, ENDS[i].color,
        state.end ? (state.end === ENDS[i].id ? "taken" : "faded") : "");
    };
    const order = [0, 4, 1, 3, 2].sort((a, b) => (ENDS[a].id === state.end) - (ENDS[b].id === state.end));
    svg.innerHTML = order.map(branch).join("") + path(`M${LEFT} ${middle}H${fork}`, "#101314", "main") + path(`M${LEFT} ${middle}H${fork}`, "#ff4a1c", "gone");
    move();
  }

  function move() {
    const at = state.at || 0, gone = svg.querySelector(".gone");
    const [from] = places.stops[0], [to] = places.stops[7], total = to - from;
    const reached = at ? places.stops[Math.min(at, 8) - 1][0] - from : 0;
    gone.style.strokeDasharray = `${reached} ${total + 20}`;
    gone.style.visibility = reached ? "" : "hidden";
    train.hidden = !at;
    if (!at) return;
    const [x, y] = state.end ? places.ends[ENDS.findIndex((e) => e.id === state.end)] : places.stops[Math.min(at, 8) - 1];
    train.style.transform = `translate(${x}px, ${y}px)`;
    // Near the edge the label moves inwards, and its pointer stays on the stop.
    train.style.setProperty("--shift", `${Math.max(0, train.firstChild.offsetWidth / 2 - x)}px`);
    train.classList.toggle("arrived", !!state.end);
  }

  // at: the stop where the train is. states: one word for each stop. end: the id of the end it reached.
  // looking: the stop on screen, which can be an earlier one that the visitor opened.
  function show(next) {
    state = next;
    const { states = [], end, looking, name = "", counts, onStop, onEnd, picked } = state;
    if (train.firstChild.textContent !== name) train.firstChild.textContent = name;
    stops.forEach((node, i) => {
      const word = states[i] || "waiting";
      node.className = `stop ${i === 7 ? "fork " : ""}${word}${looking === i + 1 ? " here" : ""}`;
      node.firstChild.replaceChildren(el("span", {}, SIGNS[word] || ""));
      node.disabled = !onStop || word === "waiting" || word === "running";
      node.onclick = () => onStop(i + 1);
      if (looking === i + 1) node.setAttribute("aria-current", "step"); else node.removeAttribute("aria-current");
    });
    ends.forEach((node, i) => {
      const { id, title } = ENDS[i];
      node.className = `end${end ? (end === id ? " taken" : " faded") : ""}${picked === id ? " taken" : ""}`;
      node.disabled = !onEnd || (!counts && end !== id);
      node.onclick = () => onEnd(id);
      node.children[1].replaceChildren(title, ...(counts ? [el("b", {}, String(counts[id] || 0))] : []));
      if (counts) node.setAttribute("aria-pressed", String(picked === id));
    });
    lay();
    // On a phone the map is wider than the screen, so it moves along with the train.
    const target = end ? places.ends[0][0] : state.at ? places.stops[Math.min(state.at, 8) - 1][0] : 0;
    if (target && target !== seenAt && box.scrollWidth > box.clientWidth) box.scrollTo({ left: target - box.clientWidth / 2, behavior: "smooth" });
    seenAt = target;  // Asking again for the same place would restart the movement.
  }

  new ResizeObserver(lay).observe(box);
  show({});
  return { show };
}
