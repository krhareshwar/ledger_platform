// Small DOM helpers. Data is only ever inserted as text, never as HTML.
export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return node;
}

export function toast(message, bad = false) {
  const node = h("div", { class: bad ? "toast bad" : "toast", role: "status" }, message);
  document.getElementById("toasts").append(node);
  setTimeout(() => node.remove(), 6000);
}

export function errorText(error) {
  const fields = (error.details ?? [])
    .map((d) => `${d.field.replace("body.", "")}: ${d.message}`)
    .join("; ");
  const reference = error.requestId ? ` (reference ${error.requestId.slice(0, 8)})` : "";
  return `${error.message}${fields ? " " + fields : ""}${reference}`;
}

export const errorBox = (error) =>
  h("p", { class: "error", role: "alert" }, errorText(error));

// Money arrives as a string and is formatted as a string, never as a float.
export function money(value) {
  const [whole, fraction = "00"] = String(value).split(".");
  const sign = whole.startsWith("-") ? "-" : "";
  const digits = whole.replace("-", "").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}₹${digits}.${fraction}`;
}

export const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
export const shortId = (id) => `${id.slice(0, 8)}…`;
export const badge = (text) => h("span", { class: `badge ${text}` }, text);
export const card = (title, ...children) =>
  h("section", { class: "card" }, title && h("h2", {}, title), ...children);

export function details(pairs) {
  return h("dl", {}, pairs.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}

export function table(headings, rows, emptyText) {
  if (!rows.length) return h("p", { class: "muted" }, emptyText);
  return h("div", { class: "table" }, h("table", {},
    h("thead", {}, h("tr", {}, headings.map((t) => h("th", {}, t)))),
    h("tbody", {}, rows.map((cells) =>
      h("tr", {}, cells.map((cell) => h("td", {}, cell)))))));
}

// A table with Previous / Next, loading one page of {items, total} at a time.
export function pagedTable(load, limit, headings, toRow, emptyText) {
  const box = h("div", {}, h("p", { class: "loading" }, "Loading…"));
  async function show(offset) {
    try {
      const page = await load(limit, offset);
      const pager = h("div", { class: "row" },
        h("button", { class: "secondary", disabled: offset === 0,
          onclick: () => show(offset - limit) }, "Previous"),
        h("button", { class: "secondary", disabled: offset + limit >= page.total,
          onclick: () => show(offset + limit) }, "Next"),
        h("span", { class: "muted" }, `${page.total} total`));
      box.replaceChildren(table(headings, page.items.map(toRow), emptyText), pager);
    } catch (error) {
      box.replaceChildren(errorBox(error),
        h("button", { onclick: () => show(offset) }, "Try again"));
    }
  }
  show(0);
  return box;
}

export function field(label, attrs) {
  return h("label", {}, label, h("input", { required: true, ...attrs }));
}

// A form that shows errors and cannot be submitted twice while it is busy.
export function form(testId, fields, buttonText, onSubmit) {
  const message = h("div");
  const button = h("button", { type: "submit" }, buttonText);
  const node = h("form", { "data-testid": testId, novalidate: true },
    fields, button, message);
  node.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    const values = Object.fromEntries(new FormData(node));
    button.disabled = true;
    button.textContent = "Please wait…";
    message.replaceChildren();
    try {
      await onSubmit(values);
    } catch (error) {
      message.replaceChildren(errorBox(error));
    } finally {
      button.disabled = false;
      button.textContent = buttonText;
    }
  });
  return node;
}

// Client-side checks mirror the backend schemas; the backend still has the last word.
export function invalid(message) {
  return Object.assign(new Error(message), { details: [] });
}
export function checkUuid(value, label) {
  const text = value.trim().toLowerCase();
  if (!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(text)) {
    throw invalid(`${label} must be a full ID (36 characters).`);
  }
  return text;
}
export function checkAmount(value) {
  const text = value.trim();
  if (!/^\d{1,16}(\.\d{1,2})?$/.test(text) || !/[1-9]/.test(text)) {
    throw invalid("Enter an amount above zero with at most 2 decimals, like 250.00.");
  }
  return text;
}
