// Admin-only page. Hiding it is convenience; the backend enforces the role.
import { authed, currentUser } from "./auth.js";
import { getAccount } from "./accounts.js";
import { moneyForm } from "./payments.js";
import { PAGE_SIZE } from "./config.js";
import { badge, card, checkAmount, checkUuid, details, field, form, h, money,
  pagedTable, shortId, toast } from "./ui.js";

function manage(account, rerender) {
  const nextStatus = account.status === "active" ? "inactive" : "active";
  return [
    card(`Manage: ${account.owner_name}`, details([
      ["Account ID", account.id],
      ["Balance", h("span", { "data-testid": "balance" }, money(account.balance))],
      ["Status", badge(account.status)],
      ["Owner user ID", account.owner_user_id ?? "Unowned"],
    ])),
    h("div", { class: "grid" },
      card("Fund account", moneyForm({
        name: `fund.${account.id}`,
        testId: "fund-account",
        button: "Add funds",
        path: `/api/v1/admin/accounts/${account.id}/fund`,
        onDone: rerender,
        fields: [field("Amount (INR)", { name: "amount", inputmode: "decimal" })],
        buildBody: ({ amount }) => ({ amount: checkAmount(amount), currency: "INR" }),
      })),
      card("Account status",
        form("set-status", [],
          nextStatus === "inactive" ? "Deactivate account" : "Activate account",
          async () => {
            await authed("PATCH", `/api/v1/admin/accounts/${account.id}/status`,
              { body: { status: nextStatus } });
            toast(`Account is now ${nextStatus}`);
            rerender();
          })),
      // The backend only assigns accounts that have no owner (pre-upgrade data).
      !account.owner_user_id && card("Assign owner",
        h("p", { class: "muted" }, "Permanent. The user must not have an account."),
        form("assign-owner", [field("User ID", { name: "user_id" })], "Assign owner",
          async ({ user_id }) => {
            await authed("POST", `/api/v1/admin/accounts/${account.id}/owner`,
              { body: { user_id: checkUuid(user_id, "User ID") } });
            toast("Owner assigned");
            rerender();
          }))),
  ];
}

export async function adminPage({ id, rerender, go }) {
  if (currentUser().role !== "admin") {
    return [h("h1", {}, "Admin"), card(null, "You need the admin role for this page.")];
  }
  const selected = id ? manage(await getAccount(id), rerender) : null;
  return [
    h("h1", {}, "Admin"),
    card("Find an account",
      form("find-account", [field("Account ID", { name: "account" })], "Open",
        async ({ account }) => go(`#/admin/${checkUuid(account, "Account ID")}`))),
    selected,
    card("All accounts", pagedTable(
      async (limit, offset) =>
        (await authed("GET", `/api/v1/accounts?limit=${limit}&offset=${offset}`)).data,
      PAGE_SIZE, ["Name", "Account ID", "Balance", "Status", "Owner", ""],
      (a) => [a.owner_name, shortId(a.id), money(a.balance), badge(a.status),
        a.owner_user_id ? shortId(a.owner_user_id) : "Unowned",
        h("a", { href: `#/admin/${a.id}` }, "Manage")],
      "No accounts yet.")),
  ];
}
