"use strict";

// Use text nodes for every policy, receipt and compiler error.
function button(text, fn, style = "link") {
  const b = node("button", text, style);
  b.type = "button";
  b.onclick = fn;
  return b;
}

function outcome(event) {
  if (event.failed.length === 1 && event.failed[0] === "REVIEW") return ["Held", "hold"];
  return [event.decision === "allow" ? "Paid" : decisions[event.decision], event.decision];
}

function mark(parent, value, attr) {
  for (const b of el(parent).querySelectorAll("button[data-" + attr + "]")) {
    b.setAttribute("aria-pressed", b.dataset[attr] === value);
  }
}

function paidAmount(bundle) {
  return bundle.payments.reduce((sum, row) => sum + row.amount_cents, 0);
}

// Every operator choice is replayed from scratch against a fixed synthetic booking.
let exerciseId = 0, situation = "storm";
async function exercise(step = 0, age = 30, receipt = "") {
  const id = ++exerciseId;
  mark("#situations", situation, "case");
  const status = el("#review-status");
  el("#session").hidden = true;
  status.textContent = "Running the exercise…";
  try {
    const bundle = await post("/api/rehearse", {case:situation, step, age, receipt});
    if (id !== exerciseId) return;
    el("#session").hidden = false;
    status.textContent = "";
    const last = bundle.events.at(-1);
    const racing = situation === "race", cap = situation === "cap";
    el("#booking").textContent = "Booking " + last.order + " · " + last.destination;
    el("#rule").onclick = () => inspect("Shipped policy", bundle.artifact);
    el("#ledger-value").textContent = money(paidAmount(bundle));
    el("#save-review").onclick = () => saveJSON(bundle);
    const actions = el("#actions");
    actions.replaceChildren();
    const next = (label, fn, cls = "primary") => actions.append(button(label, fn, cls));
    let title, text;
    if (racing) {
      title = "One payment. One hold.";
      text = "Both desks started together. " + bundle.events[0].agent.toUpperCase() +
        " committed first. The other desk saw that payment inside its own transaction and stopped at the review threshold.";
      next("Race again", () => exercise());
    } else if (step === 0) {
      title = "Approve " + money(last.amount_cents) + "?";
      text = (cap ? "West requests a group fare refund." : "West paid $60. East requests $55 for the cancelled return.") +
        " This would bring the booking to " + money(last.before_cents + last.amount_cents) + ". Check the exact receipt before approving.";
      next("Approve receipt " + number(last.seq), () => exercise(1, 30, last.hash));
      next("Inspect hold", () => inspect("Held request", last), "secondary");
    } else if (step === 1) {
      title = "Approved. No money moved.";
      text = cap ? "Another desk will pay a $25 seat fee before the retry. Does a fresh approval override the cap?" :
        "Only an exact retry can use the approval. Test the last valid second or wait until the grant expires.";
      next(cap ? "Post fee & retry at 30s" : "Retry at 30s", () => exercise(2, 30, receipt));
      if (!cap) for (const t of [299, 300]) next("At " + t + "s", () => exercise(2, t, receipt), "secondary");
    } else {
      title = last.decision === "allow" ? "Both legs paid once." : ({
        REVIEW: "The approval expired.", CAP: "Even an approval has limits.", DUPLICATE: "No second payment."
      })[last.failed[0]];
      text = cap ? "At 30 seconds the approval is still fresh. The $480 retry would now bring the total to $505, over the $500 cap." :
        step === 3 ? "The original request ID has already been paid. Only two credits appear in the ledger." :
        age === 300 ? "The rule requires an age below 300 seconds. The return needs fresh approval." :
        "The approval was consumed at " + age + " seconds. Try the same request ID again.";
      if (last.decision === "allow") next("Repeat request", () => exercise(3, age, receipt));
      else next("Start again", () => exercise());
    }
    el("#review-title").textContent = title;
    el("#review-text").textContent = text;
    const steps = el("#steps");
    steps.replaceChildren();
    for (const e of bundle.events) {
      const [label, cls] = outcome(e);
      const row = button("", () => inspect("Receipt " + number(e.seq), e), "step");
      const actor = e.action === "approve" ? "Supervisor" : e.agent === "west" ? "West" : "East";
      const title = node("span", actor + " · " + money(e.amount_cents));
      title.append(node("small", (e.failed.join(" + ") || (e.ref ? "Approval" : "Payment")) + " · " + e.at + "s"));
      row.append(node("span", number(e.seq)), title, node("strong", label, cls), node("span", "↗"));
      steps.append(row);
    }
    el("#verified").textContent = "Replay verified · " + bundle.payments.length + (bundle.payments.length === 1 ? " payment row · " : " payment rows · ") + bundle.head.slice(0, 12);
  } catch (error) { if (id === exerciseId) status.textContent = error.message; }
}

el("#restart").onclick = () => exercise();
for (const b of document.querySelectorAll("[data-case]")) {
  b.onclick = () => { situation = b.dataset.case; exercise(); };
}

function route() {
  const hash = location.hash.slice(1);
  const mode = Object.hasOwn(cases, hash) ? "casework" : "review";
  for (const section of document.querySelectorAll(".mode")) section.hidden = section.id !== mode;
  for (const a of el("#modes").children) {
    if (a.hash === "#" + (mode === "casework" ? "storm" : mode)) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  window.scrollTo(0, 0);
  if (mode === "casework") replay();
  if (mode === "review" && !exerciseId) exercise();
}

for (const [i, slot] of document.querySelectorAll(".art").entries()) {
  const train = el("#casework .train").cloneNode(true);
  train.querySelector("pattern").id = "windows-" + i;
  train.querySelector('[fill="url(#windows)"]').setAttribute("fill", "url(#windows-" + i + ")");
  slot.append(train);
}
api("/api/source").then(({source}) => {
  original = source;
  setSource(source);
  route();
  window.addEventListener("hashchange", route);
}).catch(error => { el("#offline").textContent = "Could not open the lab. " + error.message; });

const wording = el("#wording");
function showWording(source, result) {
  const originalText = el("#wording-original"), changed = [];
  originalText.replaceChildren();
  let offset = 0;
  const clauses = Object.entries(result.evidence)
    .map(([key, item]) => ({...item, name: names[key.toUpperCase()]}))
    .sort((a, b) => a.start - b.start);
  for (const item of clauses) {
    if (!item.inferred) continue;
    changed.push(item.name.toLowerCase());
    originalText.append(source.slice(offset, item.start), node("mark", item.quote));
    offset = item.start + item.quote.length;
  }
  originalText.append(source.slice(offset));
  el("#wording-summary").textContent = changed.length
    ? "Review the highlighted wording for " + changed.join(", ") + "."
    : "All three clauses compile directly. No edits needed.";
  const warning = result.evidence.review.warning;
  el("#wording-warning").textContent = warning || "";
  el("#wording-warning").hidden = !warning;
  el("#wording-draft").textContent = result.draft;
  el("#use-wording").hidden = source === result.draft;
}

let suggestionId = 0;
el("#suggest").onclick = async () => {
  const id = ++suggestionId, source = currentSource();
  const status = el("#wording-status"), panel = el("#wording-preview");
  const use = el("#use-wording"), help = el("#wording-help");
  const stale = () => {
    if (currentSource() === source) return false;
    panel.hidden = true;
    status.textContent = "The policy changed. Close this window and request a new suggestion.";
    return true;
  };
  el("#wording-title").textContent = "Review the English policy · Offline";
  status.textContent = "Checking wording…";
  panel.hidden = true;
  help.hidden = true;
  panel.querySelector("details").open = false;
  wording.showModal();
  try {
    const result = await post("/api/suggest", {source});
    if (id !== suggestionId || !wording.open || stale()) return;
    const {max_total_cents, review_from_cents, expires_at_second} = result.check;
    status.textContent = "";
    el("#wording-limits").textContent = "Maximum " + money(max_total_cents) +
      " per order. Human review starts at " + money(review_from_cents) +
      ". Approval expires at " + expires_at_second + "s.";
    showWording(source, result);
    el("#wording-digest").textContent = result.digest;
    el("#save-wording").onclick = () => {
      if (id !== suggestionId || !wording.open || stale()) return;
      saveJSON(result, "proposal-" + result.digest.slice(0, 12));
    };
    use.textContent = "Replace the policy text";
    use.onclick = () => {
      if (id !== suggestionId || !wording.open || stale()) return;
      setSource(result.draft);
      update();
      wording.close();
      lines.querySelector("textarea")?.focus();
    };
    panel.hidden = false;
  } catch (error) {
    if (id === suggestionId && wording.open) {
      status.textContent = "No suggestion. " + error.message;
      help.hidden = false;
    }
  }
};
