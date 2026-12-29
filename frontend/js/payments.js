// Payments and the idempotency-key workflow.
import { authed, currentUser } from "./auth.js";
import { myAccount } from "./accounts.js";
import { PAGE_SIZE } from "./config.js";
import { badge, card, checkAmount, checkUuid, details, errorBox, field, form, h,
  invalid, money, pagedTable, shortId, toast, when } from "./ui.js";

// A request is "pending" from the moment it has a key until the server gives a
// definite answer. It is saved so that a retry, even after a reload or a new
// login, reuses the same key and cannot move money twice.
const slot = (name) => `ledger.pending.${currentUser().id}.${name}`;
const readPending = (name) => JSON.parse(sessionStorage.getItem(slot(name)));
const inFlight = new Set();

// Outcomes where the money may or may not have moved, or a retry is expected.
const unresolved = (error) =>
  error.status === 0 || error.status >= 500 || [401, 429].includes(error.status);

async function submitPending(storageKey) {
  const pending = JSON.parse(sessionStorage.getItem(storageKey));
  try {
    const result = await authed("POST", pending.path, {
      body: pending.body, headers: { "Idempotency-Key": pending.key },
    });
    sessionStorage.removeItem(storageKey);
    toast(result.replayed
      ? "This payment had already completed. No money moved twice."
      : "Payment completed");
    return result.data;
  } catch (error) {
    if (!unresolved(error)) sessionStorage.removeItem(storageKey);
    throw error;
  }
}

// Shows either the form for a new payment, or the retry panel for a pending one.
export function moneyForm({ name, testId, fields, button, path, buildBody, onDone }) {
  const box = h("div");

  async function run(work) {
    if (inFlight.has(name)) throw invalid("This payment is already being sent.");
    inFlight.add(name);
    const storageKey = slot(name);
    try {
      await work(storageKey);
      await onDone();
    } finally {
      inFlight.delete(name);
    }
  }

  function draw(error) {
    const pending = readPending(name);
    if (!pending) {
      box.replaceChildren(form(testId, fields, button, async (values) => {
        const body = buildBody(values);
        try {
          await run(async (storageKey) => {
            const { data } = await authed("POST", "/api/v1/idempotency-keys");
            sessionStorage.setItem(storageKey,
              JSON.stringify({ key: data.key, path, body }));
            await submitPending(storageKey);
          });
        } catch (failure) {
          if (currentUser() && readPending(name)) draw(failure);
          else throw failure;
        }
      }));
      return;
    }
    const retry = h("button", { "data-testid": "retry", onclick: async () => {
      retry.disabled = true;
      try {
        await run(submitPending);
      } catch (failure) {
        if (currentUser()) draw(failure);
      }
    } }, "Retry safely");
    const discard = h("button", { class: "secondary", onclick: () => {
      if (confirm("The payment may already have gone through. Check the payment " +
        "history first. Discard it anyway?")) {
        sessionStorage.removeItem(slot(name));
        draw();
      }
    } }, "Discard");
    box.replaceChildren(h("div", { class: "warning", "data-testid": "pending" },
      h("strong", {}, "A payment is waiting for confirmation."),
      h("p", {}, `${money(pending.body.amount)}` +
        (pending.body.to_account_id ? ` to ${pending.body.to_account_id}` : "") +
        ". Retrying uses the same key, so it cannot be charged twice."),
      error && errorBox(error),
      h("div", { class: "row" }, retry, discard)));
  }

  draw();
  return box;
}

export async function paymentsPage({ rerender }) {
  const account = await myAccount();
  const send = account
    ? card("Send money",
      h("p", {}, `From your account · available ${money(account.balance)}`),
      moneyForm({
        name: "transfer",
        testId: "send-payment",
        button: "Send payment",
        path: "/api/v1/payments",
        onDone: rerender,
        fields: [
          field("Receiver account ID", { name: "to" }),
          field("Amount (INR)", { name: "amount", inputmode: "decimal" }),
        ],
        buildBody: ({ to, amount }) => {
          const receiver = checkUuid(to, "Receiver account ID");
          if (receiver === account.id) throw invalid("You cannot pay yourself.");
          return { from_account_id: account.id, to_account_id: receiver,
            amount: checkAmount(amount), currency: "INR" };
        },
      }))
    : card("Send money",
      h("p", {}, "Create an account before sending money."),
      h("a", { href: "#/accounts" }, "Go to accounts"));

  return [
    h("h1", {}, "Payments"),
    send,
    card("Payment history", h("div", { "data-testid": "payments" }, pagedTable(
      async (limit, offset) =>
        (await authed("GET", `/api/v1/payments?limit=${limit}&offset=${offset}`)).data,
      PAGE_SIZE, ["Date", "Kind", "Amount", "To", "Status", ""],
      (p) => [when(p.created_at), p.kind, money(p.amount), shortId(p.to_account_id),
        badge(p.status), h("a", { href: `#/payments/${p.id}` }, "Details")],
      "No payments yet."))),
  ];
}

export async function paymentPage({ id }) {
  const { data: p } = await authed("GET", `/api/v1/payments/${encodeURIComponent(id)}`);
  return [
    h("h1", {}, "Payment details"),
    card(null, details([
      ["Payment ID", p.id], ["Kind", p.kind], ["Amount", money(p.amount)],
      ["Status", badge(p.status)], ["From account", p.from_account_id],
      ["To account", p.to_account_id], ["Created", when(p.created_at)],
      ["Completed", when(p.completed_at)],
    ]), h("div", { class: "row" }, h("a", { href: "#/payments" }, "Back to payments"))),
  ];
}
