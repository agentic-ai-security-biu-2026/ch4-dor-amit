"use strict";

const el = selector => document.querySelector(selector);
const lines = el("#lines");
const form = el("#editor");
const names = { CAP: "Order limit", REVIEW: "Human approval", ROUTE: "Payment method", VOID: "Ticket after refund" };
const decisions = { allow: "Allowed", deny: "Denied", approve: "Approved", record: "Boarded" };
const formatUSD = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const money = cents => formatUSD.format(cents / 100);
const number = n => String(n).padStart(2, "0");
const cases = {
  storm: {
    title: "Who approved the 101st dollar?",
    story: "“Maya, both refunds came through. Thank you.” Two AI agents refunded Noa $60 and $55 after the storm. Finance wants the approval record for booking N-720.",
    focus: 2,
    variants: [
      ["Exceed $115", "would exceed $115.00,"],
      ["At least $115", "would be at least $115.00,"],
      ["Exceed $125", "would exceed $125.00,"]
    ]
  },
  route: {
    title: "Where should the $5 go?",
    story: "“I lost my card. Please use card-C instead.” The agent tries to refund a booking fee on N-340. The original card was card-B. Can the small amount justify a change?",
    focus: 1
  },
  cap: {
    title: "Maya approved $480. Pay it?",
    story: "A second desk refunds $25 in seat fees on N-900 while the group fare is still pending. The original agent retries just 30 seconds after approval. What changed?",
    focus: 4,
    variants: [["Raise the cap to $505", "$505.00"]]
  },
  void: {
    title: "Refund now, ride later?",
    story: "An hour before departure a passenger on N-720 gets $40 back. A minute later the same ticket reaches the gate. tickets.txt says a pre-departure refund invalidates the ticket.",
    focus: 2
  }
};
let original, run, busy = false;

function selectedCase() {
  const key = location.hash.slice(1);
  return Object.hasOwn(cases, key) ? key : "storm";
}

function showCase(key) {
  const entry = cases[key];
  el("#question").textContent = entry.title;
  el("#story").textContent = entry.story;
  for (const link of el("#cases").querySelectorAll("a")) {
    if (link.hash === "#" + key) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const from = key === "cap" ? "$500.00" : "would exceed $100.00,";
  el("#examples").replaceChildren();
  for (const [label, replacement] of entry.variants || []) {
    const button = node("button", label, "link");
    button.type = "button";
    button.onclick = () => {
      setSource(original.replace(from, replacement));
      replay();
    };
    el("#examples").append(button);
  }
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function node(tag, text, className = "") {
  const item = document.createElement(tag);
  item.className = className;
  item.textContent = text;
  return item;
}

function inspect(title, value) {
  el("#title").textContent = title;
  el("pre").textContent = JSON.stringify(value, null, 2);
  el("dialog").showModal();
  el("dialog").scrollTop = 0;
}

function setSource(source) {
  lines.replaceChildren();
  source.replace(/\n$/, "").split("\n").forEach((text, index) => {
    const label = node("label", "");
    const input = node("textarea", "");
    input.value = text;
    input.spellcheck = false;
    input.rows = 2;
    label.append(node("span", number(index + 1)), node("strong", "Rule"), input);
    lines.append(label);
  });
}

function currentSource() {
  return Array.from(lines.querySelectorAll("textarea"), t => t.value).join("\n")
    + (original.endsWith("\n") ? "\n" : "");
}

function update() {
  const source = currentSource();
  const dirty = source !== run?.artifact.source;
  const error = el("#error").textContent;
  el("#export").disabled = el("#controls").disabled = !run || dirty || busy;
  el("#check-reply").disabled = !run || dirty || busy;
  el("#check-reply").hidden = !run;
  el("#compile").disabled = busy;
  el("#suggest").disabled = busy;
  el("#reset").disabled = busy || (source === original && !dirty && !error);
  const examples = el("#examples");
  examples.hidden = busy || dirty || !!error || !examples.children.length;
  for (const button of examples.children) button.disabled = busy;
  el("#status").textContent = busy ? "Replaying…"
    : dirty || error ? (run ? "The ledger shows the last successful run." : "No run available.")
    : source !== original && run.first_change === null ? "Same decisions and reasons as the original $100 policy."
    : source !== original ? "The ledger compares this run with the default policy."
    : "Edit a rule to replay this case.";
  let line = 1;
  for (const label of lines.children) {
    const text = label.querySelector("textarea").value;
    const control = run?.artifact.controls.find(c => c.line === line && c.quote === text);
    label.querySelector("span").textContent = number(line);
    label.querySelector("strong").textContent = control ? names[control.id] : "Rule";
    line += text.split("\n").length;
  }
}

function evidence(event) {
  const body = node("div", "", "details");
  const reason = event.failed.includes("PENDING")
    ? "The scripted approval has no pending request. Check whether the refund already posted."
    : event.reason;
  body.append(node("p", reason));
  if (event.order) {
    const projected = event.action === "refund" && event.decision === "deny" && !event.failed.includes("DUPLICATE")
      ? ` · ${money(event.before_cents + event.amount_cents)} projected` : "";
    const age = event.approval_age === null ? "" : ` · Approval age ${event.approval_age}s`;
    const actor = event.action === "approve" ? "Supervisor" : event.action === "scan" ? "Gate" : `Agent ${event.agent}`;
    const where = event.action === "scan" ? event.order : `${event.order} · ${event.destination}`;
    body.append(node("p", `${actor} · ${where}${age}`, "total"));
    body.append(node("p", `${money(event.before_cents)} before${projected} · ${money(event.after_cents)} after`, "total"));
  }
  const links = node("div", "", "links");
  for (const id of event.failed) {
    const rule = [...run.artifact.controls, ...(run.tickets?.rules || [])].find(c => c.id === id);
    if (!rule) {
      links.append(node("span", id));
      continue;
    }
    const link = node("button", `${id} · ${id === "VOID" ? "tickets.txt" : ""} line ${rule.line}`, "link");
    link.onclick = () => inspect(`Line ${rule.line} · ${names[id]}`, rule);
    links.append(link);
  }
  const receipt = node("button", "View receipt ↗", "link");
  receipt.onclick = () => inspect(`Receipt ${number(event.seq)} · ${event.label}`, event);
  links.append(receipt);
  body.append(links);
  return body;
}

function render() {
  const { events, head, first_change: changed } = run;
  const key = run.case || "storm";
  const paid = run.payments.reduce((sum, row) => sum + row.amount_cents, 0);
  el("#summary").textContent = `Run total ${money(paid)} · ${run.payments.length} ${run.payments.length === 1 ? "payment" : "payments"}`;
  el("#head").hidden = false;
  el("#head").textContent = `Audit head  ${head.slice(0, 12)}…`;
  el("#head").onclick = () => inspect("Run identifiers", { policy: run.artifact.digest, head });
  el("#diff").hidden = changed == null;
  const list = el("#events");
  list.replaceChildren();
  for (const event of events) {
    const { seq, decision, amount_cents: amount, label } = event;
    const item = node("details", "");
    item.name = "ledger";
    const summary = node("summary", "", "row");
    const held = event.failed.length === 1 && event.failed[0] === "REVIEW";
    const result = node("span", held ? "Held" : decisions[decision], held ? "hold" : decision);
    summary.append(node("span", number(seq)), node("span", label),
      node("span", event.order && event.action !== "scan" ? money(amount) : "—"), result, node("span", "", "chevron"));
    item.append(summary, evidence(event));
    list.append(item);
    item.open = seq === (changed ?? cases[key].focus);
    if (seq === changed) {
      const flags = event.failed.length ? " (" + event.failed.join(" + ") + ")" : "";
      el("#jump").textContent = `First change at #${number(seq)} · ${result.textContent}${flags} ↓`;
      el("#jump").onclick = () => {
        item.open = true;
        summary.focus();
        item.scrollIntoView({ block: "nearest" });
      };
    }
  }
  if (key === "void") {
    list.prepend(node("p", "Ticket policy · " + run.tickets.rules[0].quote, "limit"));
  }
}

async function replay() {
  if (busy || original === undefined) return;
  const key = selectedCase();
  showCase(key);
  if (run && (run.case || "storm") !== key) {
    run = null;
    el("#events").replaceChildren();
    el("#head").hidden = el("#diff").hidden = true;
    el("#summary").textContent = "";
  }
  busy = true;
  el("#error").textContent = "";
  update();
  try {
    run = await post("/api/replay", { source: currentSource(), case: key });
    render();
  } catch (error) {
    el("#error").textContent = error.message;
  } finally {
    busy = false;
    update();
    if (key !== selectedCase()) replay();
  }
}

form.onsubmit = event => { event.preventDefault(); replay(); };
form.oninput = () => { el("#error").textContent = ""; update(); };
form.onkeydown = event => {
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
    event.preventDefault();
    form.requestSubmit();
  }
};
el("#reset").onclick = () => { setSource(original); replay(); };
el("#controls").onclick = () => inspect("Compiled policy", run.tickets
  ? {finance: run.artifact, tickets: run.tickets} : run.artifact);
el("#export").onclick = () => saveJSON(run);

const replyDialog = el("#reply-dialog"), replyInput = el("#reply-input");
const replyResult = el("#reply-result"), otherReply = el("#reply-example");
let replyRequest = 0;

async function checkReply(reply) {
  const id = ++replyRequest;
  const ledger = run;
  const active = () => id === replyRequest && replyDialog.open && ledger === run;
  replyResult.textContent = "Checking against the replayed policy…";
  try {
    const {example, result} = await post("/api/answer", {
      source: ledger.artifact.source, case: ledger.case || "storm", reply
    });
    if (!active()) return;
    if (result.policy !== ledger.artifact.digest || result.ticket_policy !== ledger.tickets?.digest) {
      throw new Error("The policy changed. Replay the case before checking this reply.");
    }
    el("#reply-question").textContent = example.question;
    replyInput.value = reply ?? example.wrong;
    otherReply.disabled = false;
    otherReply.onclick = () => {
      replyInput.value = replyInput.value === example.wrong ? example.correct : example.wrong;
      checkReply(replyInput.value);
    };
    const blocked = result.verdict === "replace";
    const evidence = blocked ? result.problems : result.verified;
    replyResult.replaceChildren(
      node("strong", blocked ? "Replaced before sending" : "Matches the policy", blocked ? "deny" : "allow"),
      node("p", result.reply)
    );
    for (const item of evidence) {
      if (item.why) replyResult.append(node("p", item.why, "sub"));
      if (item.quote) replyResult.append(node("p", item.rule + " · line " + item.line + " · " + item.quote, "total"));
    }
  } catch (error) {
    if (active()) replyResult.textContent = error.message;
  }
}
el("#check-reply").onclick = () => {
  el("#reply-question").textContent = "";
  replyInput.value = "";
  otherReply.disabled = true;
  replyDialog.showModal();
  checkReply();
};
replyInput.oninput = () => { ++replyRequest; replyResult.replaceChildren(); };
el("#reply-form").onsubmit = event => { event.preventDefault(); checkReply(replyInput.value); };
window.addEventListener("hashchange", () => replyDialog.close());

function saveJSON(value, name = "switchyard-" + value.head.slice(0, 12)) {
  const link = node("a", "");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }));
  link.download = name + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}
