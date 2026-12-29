// Start-up, navigation and the login screen.
import * as auth from "./auth.js";
import { send } from "./api.js";
import { accountPage, accountsPage, dashboardPage, transactionsPage }
  from "./accounts.js";
import { paymentPage, paymentsPage } from "./payments.js";
import { adminPage } from "./admin.js";
import { card, errorBox, field, form, h, invalid, toast } from "./ui.js";

const root = document.getElementById("app");
let renderCount = 0;
let notice = "";

async function healthPage() {
  let health;
  try {
    health = (await send("GET", "/health/ready")).data;
  } catch (error) {
    return [h("h1", {}, "Health"), card(null, errorBox(error),
      h("button", { onclick: render }, "Check again"))];
  }
  return [h("h1", {}, "Health"), card(null,
    h("p", {}, `API: ${health.status}`),
    h("p", {}, `Database: ${health.database}`),
    h("p", {}, `Rate limiter: ${health.rate_limiter}`),
    h("button", { onclick: render }, "Check again"))];
}

// /health queries the database, so reuse the answer instead of asking on every page.
let connection = { checkedAt: 0, request: null };
function connectionLabel() {
  const label = h("span", { "data-testid": "connection" }, "Backend: checking…");
  if (Date.now() - connection.checkedAt > 30_000) {
    connection = { checkedAt: Date.now(), request: send("GET", "/health").then(
      () => "Backend: online",
      () => {
        connection.checkedAt = 0; // ask again next time
        return "Backend: unavailable";
      }) };
  }
  connection.request.then((text) => (label.textContent = text));
  return label;
}

function loginScreen(registering = false) {
  const action = registering ? "Create account" : "Log in";
  root.replaceChildren(h("main", { class: "auth" },
    h("h1", {}, registering ? "Register" : "Ledger login"),
    notice && h("p", { class: "error", "data-testid": "notice" }, notice),
    card(null, form("auth", [
      field("Email", { name: "email", type: "email", autocomplete: "username" }),
      field(registering ? "Password (at least 12 characters)" : "Password", {
        name: "password", type: "password", maxlength: 128,
        autocomplete: registering ? "new-password" : "current-password" }),
    ], action, async ({ email, password }) => {
      if (!/^\S+@\S+\.\S+$/.test(email.trim())) throw invalid("Enter a valid email.");
      if (!password) throw invalid("Enter your password.");
      if (registering && password.length < 12) {
        throw invalid("The password needs at least 12 characters.");
      }
      await auth[registering ? "register" : "login"](email.trim(), password);
      notice = "";
      history.replaceState(null, "", "#/dashboard");
      render();
    }), h("div", { class: "row" },
      h("button", { class: "secondary", onclick: () => loginScreen(!registering) },
        registering ? "I already have a login" : "Register a new user"))),
    h("p", { class: "muted" }, connectionLabel())));
}

function shell(page, content) {
  const user = auth.currentUser();
  const links = ["dashboard", "accounts", "payments", "transactions",
    user.role === "admin" && "admin", "health"].filter(Boolean);
  return h("div", { class: "shell" },
    h("nav", { class: "sidebar" },
      h("p", { class: "brand" }, "Ledger"),
      links.map((name) => h("a", { href: `#/${name}`,
        class: name === page ? "active" : "" },
        name[0].toUpperCase() + name.slice(1))),
      h("div", { class: "bottom" },
        connectionLabel(),
        h("button", { class: "secondary", onclick: async (event) => {
          event.target.disabled = true;
          try {
            await auth.refreshSession();
            toast("Session refreshed");
          } catch (error) {
            toast(error.message, true);
          }
          event.target.disabled = false;
        } }, "Refresh session"),
        h("button", { class: "secondary", onclick: async () => {
          const revoked = await auth.logout();
          notice = revoked ? "" :
            "Logged out here, but the server could not be reached to end the session.";
          history.replaceState(null, "", "#/");
          loginScreen();
        } }, "Log out"))),
    h("main", {}, content));
}

async function render() {
  const ticket = ++renderCount; // ignore results from a page the user has left
  if (!auth.hasSession()) return loginScreen();
  const [page = "dashboard", id] = location.hash.replace(/^#\/?/, "").split("/");
  const context = { id, rerender: render, go: (hash) => (location.hash = hash) };
  const pages = {
    dashboard: dashboardPage,
    accounts: id ? accountPage : accountsPage,
    payments: id ? paymentPage : paymentsPage,
    transactions: transactionsPage,
    admin: adminPage,
    health: healthPage,
  };
  const name = Object.hasOwn(pages, page) ? page : "dashboard";
  let content;
  try {
    if (!auth.currentUser()) await auth.loadUser();
    root.replaceChildren(shell(name, h("p", { class: "loading" }, "Loading…")));
    content = await pages[name](context);
  } catch (error) {
    content = [errorBox(error), h("button", { onclick: render }, "Try again")];
  }
  if (ticket !== renderCount || !auth.hasSession()) return;
  if (!auth.currentUser()) {
    // The profile could not be loaded (for example, the backend is down).
    root.replaceChildren(h("main", { class: "auth" }, content));
    return;
  }
  root.replaceChildren(shell(name, content.filter(Boolean).flat()));
}

auth.setExpiredHandler(() => {
  notice = "Your session has expired. Log in again.";
  renderCount++;
  loginScreen();
});
window.addEventListener("hashchange", render);
render();
