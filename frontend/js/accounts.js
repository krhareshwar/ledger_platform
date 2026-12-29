// Dashboard, accounts and ledger transactions.
import { authed, currentUser } from "./auth.js";
import { PAGE_SIZE } from "./config.js";
import { badge, card, checkUuid, details, field, form, h, invalid, money,
  pagedTable, shortId, toast, when } from "./ui.js";

const get = async (path) => (await authed("GET", path)).data;
const listAccounts = (limit, offset) =>
  get(`/api/v1/accounts?limit=${limit}&offset=${offset}`);
export const getAccount = (id) => get(`/api/v1/accounts/${encodeURIComponent(id)}`);

// The logged-in user's single account, or null. One small request, admins too.
export async function myAccount() {
  const page = await get("/api/v1/accounts?mine=true&limit=1");
  return page.items[0] ?? null;
}

const accountDetails = (a) => details([
  ["Account ID", h("code", { "data-testid": "account-id" }, a.id)],
  ["Name", a.owner_name],
  ["Balance", h("span", { "data-testid": "balance" }, money(a.balance))],
  ["Currency", a.currency],
  ["Status", badge(a.status)],
  ["Owner user ID", a.owner_user_id ?? "Unowned"],
  ["Created", when(a.created_at)],
]);

export async function dashboardPage() {
  const user = currentUser();
  const account = await myAccount();
  return [
    h("h1", {}, "Dashboard"),
    h("div", { class: "grid" },
      card("Your account", account
        ? [h("p", { class: "balance", "data-testid": "balance" }, money(account.balance)),
           h("p", {}, badge(account.status)),
           h("a", { href: `#/accounts/${account.id}` }, "View account details")]
        : [h("p", {}, "You do not have an account yet."),
           h("a", { href: "#/accounts" }, "Create your account")]),
      card("Profile", details([
        ["Email", user.email],
        ["Role", badge(user.role)],
        ["User ID", h("code", { "data-testid": "user-id" }, user.id)],
        ["Member since", when(user.created_at)],
      ]))),
  ];
}

export async function accountsPage({ rerender }) {
  const account = await myAccount();
  const create = !account && card("Create your account",
    h("p", { class: "muted" },
      "Each user has one account. The name cannot be changed later."),
    form("create-account",
      [field("Account holder name", { name: "owner_name", maxlength: 100 })],
      "Create account",
      async ({ owner_name }) => {
        if (!owner_name.trim()) throw invalid("Enter the account holder's name.");
        await authed("POST", "/api/v1/accounts",
          { body: { owner_name: owner_name.trim(), currency: "INR" } });
        toast("Account created");
        rerender();
      }));
  return [
    h("h1", {}, "Accounts"),
    create,
    card(currentUser().role === "admin" ? "All accounts" : "Your account",
      pagedTable(listAccounts, PAGE_SIZE,
        ["Name", "Account ID", "Balance", "Status", ""],
        (a) => [a.owner_name, shortId(a.id), money(a.balance), badge(a.status),
          h("a", { href: `#/accounts/${a.id}` }, "View")],
        "No accounts yet.")),
  ];
}

export async function accountPage({ id }) {
  const account = await getAccount(id);
  return [
    h("h1", {}, "Account details"),
    card(null, accountDetails(account), h("div", { class: "row" },
      h("a", { href: `#/transactions/${account.id}` }, "Transaction history"),
      currentUser().role === "admin" &&
        h("a", { href: `#/admin/${account.id}` }, "Manage as admin"))),
  ];
}

export async function transactionsPage({ id, go }) {
  const own = id ? null : await myAccount();
  const accountId = id ?? own?.id;
  const chooser = currentUser().role === "admin" && card("Choose an account",
    form("choose-account", [field("Account ID", { name: "account" })], "Show",
      async ({ account }) => go(`#/transactions/${checkUuid(account, "Account ID")}`)));
  if (!accountId) {
    return [h("h1", {}, "Transactions"), chooser,
      card(null, h("p", {}, "Create an account to see transactions."))];
  }
  const account = own ?? (await getAccount(accountId));
  return [
    h("h1", {}, "Transactions"),
    chooser,
    card(`${account.owner_name} · balance ${money(account.balance)}`,
      h("div", { "data-testid": "transactions" }, pagedTable(
        (limit, offset) => get(
          `/api/v1/accounts/${account.id}/transactions?limit=${limit}&offset=${offset}`),
        PAGE_SIZE, ["Date", "Type", "Amount", "Payment"],
        (t) => [when(t.created_at), badge(t.entry_type), money(t.amount),
          h("a", { href: `#/payments/${t.payment_id}` }, shortId(t.payment_id))],
        "No transactions yet."))),
  ];
}
