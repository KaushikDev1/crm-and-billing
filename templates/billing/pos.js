"use strict";
const $ = id => document.getElementById(id);

const catalog = new Map(items.map(item => [item.id, item]));
const csrf = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
let lines = [], reference = {}, category = "", version = 0, timer, pending;
const fields = ["mode", "table", "name", "phone", "kind", "discount"];

function node(tag, text, className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  return el;
}
function button(label, action, style) {
  const el = node("button", label, style);
  el.type = "button";
  el.onclick = action;
  return el;
}
function drawMenu() {
  const search = $("search").value.trim().toLowerCase();
  $("items").replaceChildren();
  for (const item of items) {
    if (category && item.category !== category) continue;
    if (!(item.name + " " + item.code).toLowerCase().includes(search)) continue;
    const tile = button("", () => {
      if (item.options.length) return edit(item);
      const same = lines.find(row => row.id === item.id && !row.note && !Number(row.discount));
      if (same) same.qty++;
      else lines.push(newLine(item));
      drawCart();
    });
    if (item.photo && !shell) {
      const photo = new Image();
      photo.loading = "lazy";
      photo.alt = "";
      photo.src = "photo/" + item.id + "/";
      tile.append(photo);
    }
    tile.append(node("small", item.code + " · " + item.diet), node("span", item.name),
      node("strong", "₹" + item.price + (item.options.length ? " · Options" : "")));
    $("items").append(tile);
  }
  if (!$("items").childElementCount) $("items").textContent = "No available items found.";
}
for (const name of ["", ...new Set(items.map(item => item.category))]) {
  const tab = button(name || "All items", () => {
    category = name;
    for (const child of $("categories").children) child.classList.toggle("active", child === tab);
    drawMenu();
  }, name ? "" : "active");
  $("categories").append(tab);
}
$("search").oninput = drawMenu;
function newLine(item) {
  return {id:item.id, qty:1, note:"", variant:null, addons:[], discount:"", kind:"fixed"};
}
function edit(item, index) {
  const row = lines[index] || newLine(item);
  $("itemname").textContent = item.name;
  $("description").textContent = item.description;
  $("choices").replaceChildren();
  const sizes = node("select", "");
  sizes.setAttribute("aria-label", "Variant");
  sizes.add(new Option("Base · ₹" + item.price, ""));
  for (const opt of item.options) {
    if (opt.kind === "variant") {
      sizes.add(new Option(opt.name + " · ₹" + opt.price, opt.id, false, opt.id === row.variant));
    } else {
      const check = node("input", "");
      check.type = "checkbox";
      check.value = opt.id;
      check.checked = row.addons.includes(opt.id);
      const label = node("label", opt.name + " +₹" + opt.price);
      label.prepend(check);
      $("choices").append(label);
    }
  }
  if (sizes.length > 1) $("choices").prepend(sizes);
  $("note").value = row.note;
  $("unit").value = row.kind;
  $("reduction").value = row.discount;
  $("lineform").onsubmit = event => {
    event.preventDefault();
    Object.assign(row, {
      variant:Number(sizes.value) || null,
      addons:Array.from($("choices").querySelectorAll("input:checked"), el => Number(el.value)),
      note:$("note").value, kind:$("unit").value, discount:$("reduction").value
    });
    if (index === undefined) lines.push(row);
    $("editor").close();
    drawCart();
  };
  $("editor").showModal();
}
function label(row) {
  const item = catalog.get(row.id);
  if (!item) return "Unavailable item #" + row.id;
  return [item.name, ...item.options.filter(o => row.variant === o.id || row.addons.includes(o.id))
    .map(o => o.name)].join(" · ");
}
function drawCart() {
  $("lines").replaceChildren();
  $("title").textContent = reference.hold_id ? "Held #" + reference.hold_id : "Current order";
  if (!lines.length) $("lines").append(node("p", "Choose an item to start."));
  lines.forEach((row, index) => {
    const item = catalog.get(row.id);
    const line = node("div", "", "line");
    const top = node("div", "", "bar");
    const price = node("strong", "");
    price.id = "price" + index;
    top.append(item ? button(label(row) + " ✎", () => edit(item, index), "edit") :
      node("span", label(row)), price);
    line.append(top);
    const details = [row.note];
    if (Number(row.discount)) details.push("Discount " + row.discount + (row.kind === "fixed" ? " ₹" : "%"));
    line.append(node("small", details.filter(Boolean).join(" · ")));
    const controls = node("div", "", "bar");
    controls.append(button("−", () => { if (row.qty > 1) row.qty--; drawCart(); }),
      node("strong", row.qty), button("+", () => { row.qty++; drawCart(); }),
      button("Remove", () => { lines.splice(index, 1); drawCart(); }, "remove"));
    line.append(controls);
    $("lines").append(line);
  });
  update();
}
function cart() {
  return {...Object.fromEntries(fields.map(key => [key, $(key).value])),
    interstate:$("interstate").checked, lines};
}
async function send(action, params) {
  function local() {
    if (!vault) throw Error("Unlock Offline setup first. A prepared device is required.");
    if (!["quote","review"].includes(action) || reference.hold_id)
      throw Error("Held orders need online POS.");
    return {...localQuote(cart(),catalog,profile), local:true};
  }
  if (shell || !navigator.onLine) return local();
  let response;
  try {
    response = await fetch(location.pathname, {
    method:"POST", headers:{"X-CSRFToken":csrf},
    body:new URLSearchParams({action, ...params})
    });
  } catch (error) {
    if (error instanceof TypeError) return local();
    throw error;
  }
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error("Order or session unavailable. Refresh and try again.");
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  return data;
}
function showTotals(data) {
  $("totals").replaceChildren();
  for (const [name, value] of Object.entries({
    Subtotal:data.subtotal, Discounts:data.discount, Service:data.tax.service_charge,
    Taxable:data.tax.taxable, CGST:data.tax.cgst, SGST:data.tax.sgst,
    IGST:data.tax.igst, "Total GST":data.gst, "Round-off":data.rounding, Total:data.total
  })) {
    const div = node("div", name === "Discounts" ? "Discounts (deducted)" : name, name === "Total" ? "amount grand" : "amount");
    div.append(node("strong", "₹" + value));
    $("totals").append(div);
  }
  data.lines.forEach((price, i) => $("price"+i).textContent = "₹"+price);
  $("jump").textContent = "Cart · ₹" + data.total;
}
function update() {
  const current = ++version;
  clearTimeout(timer);
  pending = null;
  $("table").hidden = $("mode").value !== "table";
  $("notice").textContent = "";
  $("totals").replaceChildren();
  $("jump").textContent = "Cart";
  $("hold").disabled = $("review").disabled = true;
  $("lines").querySelectorAll("[id^=price]").forEach(el => el.textContent = "");
  if (!lines.length) return;
  timer = setTimeout(async () => {
    try {
      const data = await send("quote", {cart:JSON.stringify(cart())});
      if (version !== current) return;
      showTotals(data);
      pending = data;
      $("hold").disabled = $("review").disabled = false;
      if (data.local) {
        $("hold").disabled=true;
        $("notice").textContent="Offline cash · Final invoice after sync.";
      }
      if (data.approval) $("notice").textContent = "Manager PIN required to hold or review.";
    } catch (error) {
      if (version === current) $("notice").textContent = error.message;
    }
  }, 140);
}
for (const key of [...fields, "interstate"]) $(key).oninput = update;
let operation;
function begin(action) {
  if (!pending || $(action).disabled) return;
  operation = action;
  if (pending.approval) $("approval").showModal();
  else finish();
}
async function finish(credentials = {}) {
  const action = operation;
  $("approval").close();
  $("authorize").reset();
  $("order").inert = true;
  $("hold").disabled = $("review").disabled = true;
  document.querySelector("header").inert = $("items").inert = true;
  try {
    const data = await send(action, {...reference, cart:JSON.stringify(cart()), checkout_id:checkoutId, ...credentials});
    if (action === "hold") {
      const managed = $("mode").value === "table" && $("table").tagName === "SELECT";
      return location.assign(managed ? $("floor").href : location.pathname);
    }
    showTotals(data);
    $("receipt").replaceChildren();
    lines.forEach((row, i) => $("receipt").append(node("p", row.qty + " × " + label(row) + " · ₹" + data.lines[i])));
    const breakdown = $("totals").cloneNode(true);
    breakdown.removeAttribute("id");
    $("receipt").append(breakdown);
    startPayment(data);
    $("summary").showModal();
  } catch (error) {
    $("notice").textContent = error.message;
  } finally {
    $("order").inert = document.querySelector("header").inert = $("items").inert = false;
    $("hold").disabled = $("review").disabled = false;
  }
}
$("hold").onclick = () => begin("hold");
$("review").onclick = () => begin("review");
$("authorize").onsubmit = event => {
  event.preventDefault();
  finish({manager:$("manager").value, pin:$("pin").value});
};
$("approval").onclose = () => $("authorize").reset();
$("fresh").onclick = () => {
  if ((!lines.length && !$("name").value && !$("phone").value) || confirm("Clear this cart? Held orders stay saved.")) location.assign(location.pathname);
};
$("holds").onclick = () => $("saved").showModal();
$("saved").onclick = async event => {
  const {id, rev, delete:remove} = event.target.dataset;
  if (!id && !remove) return;
  if (remove && !confirm("Discard this saved order?")) return;
  if (id && (lines.length || $("name").value || $("phone").value) && !confirm("Replace the current cart with this hold?")) return;
  const ref = {hold_id:id || remove, revision:rev};
  try {
    const data = await send(remove ? "discard" : "resume", ref);
    if (remove) {
      event.target.parentElement.remove();
      $("holds").textContent = "Held (" + $("saved").querySelectorAll("[data-id]").length + ")";
      if (reference.hold_id === remove) reference = {};
    } else {
      reference = ref;
      lines = data.cart.lines;
      for (const key of fields) $(key).value = data.cart[key];
      $("interstate").checked = data.cart.interstate;
      $("order").querySelector("details").open = !!(data.cart.name || data.cart.phone);
    }
    $("saved").close();
    drawCart();
  } catch (error) { alert(error.message); }
};
document.querySelectorAll("[data-close]").forEach(el => el.onclick = () => el.closest("dialog").close());
document.addEventListener("keydown", event => {
  if (document.querySelector("dialog[open]") || $("order").inert) return;
  if (["F2", "F4"].includes(event.key)) {
    event.preventDefault();
    $(event.key === "F2" ? "fresh" : "review").click();
  }
});
function networkChanged() {
  $("holds").disabled=shell || !navigator.onLine;
  if ($("summary").open && !review.local && !navigator.onLine && !processing) {
    $("summary").close();
    $("notice").textContent="Connection lost. Review again for offline cash billing.";
  }
  if (lines.length && !$("summary").open) update();
}
addEventListener("vaultready", networkChanged);
addEventListener("offline", networkChanged);
addEventListener("online", networkChanged);
networkChanged();
drawMenu();
drawCart();

// Keep the same key on network retries, including a second review of this order.
let checkoutId = crypto.randomUUID();
let review, processing = false;
function startPayment(data) {
  review = data;
  const cashOnly = data.local || $("payment").dataset.cashOnly === "yes";
  $("pay").textContent=data.local ? "Save offline cash sale" : "Confirm payment";
  $("payment").querySelector("p").textContent=data.local ?
    "Cash only. No final invoice until the server confirms sync." :
    cashOnly ? "Cash payments only." : "Enter one amount or split across modes. UPI and card verification is simulated.";
  for (const field of ["upi","card","upi-ref","card-ref"]) {
    $(field).disabled=!!cashOnly;
    ($(field).closest("label") || $(field)).hidden=!!cashOnly;
  }
  $("payment").reset();
  $("cash").value = data.total;
  $("payment-error").textContent = "";
  $("summary").scrollTop = 0;
  paymentChanged();
}
function paise(value) {
  if (!/^[0-9]{1,20}(?:\.[0-9]{1,2})?$/.test(value)) throw Error("Enter valid rupee amounts.");
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole + fraction.padEnd(2,"0"));
}
function rupees(value) {
  return "₹" + value / 100n + "." + String(value % 100n).padStart(2,"0");
}
function tender() {
  const payments = [];
  let cash = 0n, digital = 0n;
  const due = paise(review.total);
  for (const mode of ["cash", "upi", "card"]) {
    const amount = $(mode).value.trim();
    if (!amount) continue;
    const value = paise(amount);
    if (value === 0n && (due || mode !== "cash")) continue;
    if (mode === "cash") {
      cash = value;
      payments.push({mode, amount});
    } else {
      digital += value;
      const reference = $(mode+"-ref").value.trim();
      if (!reference) throw Error("Enter the " + mode.toUpperCase() + " reference.");
      payments.push({mode, amount, reference});
    }
  }
  if (digital > due || (digital === due && cash)) throw Error("Reduce the payment amounts.");
  if (cash + digital < due) throw Error("Remaining " + rupees(due-cash-digital));
  if (!payments.length) throw Error("Enter 0 cash for a zero total.");
  $("balance").textContent = "Change due " + rupees(cash + digital - due);
  return payments;
}
function paymentChanged() {
  $("payment-error").textContent = "";
  try {
    tender();
    $("pay").disabled = processing;
  } catch (error) {
    $("balance").textContent = error.message;
    $("pay").disabled = true;
  }
}
$("payment").oninput = paymentChanged;
$("summary").oncancel = event => { if (processing) event.preventDefault(); };
$("payment").onsubmit = async event => {
  event.preventDefault();
  if (processing) return;
  processing = true;
  $("payment").inert = true;
  try {
    if (review.local) {
      const payments=tender();
      const draft=cart();
      const quote=localQuote(draft,catalog,profile);
      if (payments.length!==1 || payments[0].mode!=="cash" || quote.total!==review.total)
        throw Error("Review your cash order again.");
      await queueCash({id:checkoutId,created:new Date().toISOString(),ticket:profile.ticket,
        cart:draft,quote,cash:payments[0].amount,change:rupees(paise(payments[0].amount)-paise(quote.total)),
        items:lines.map(row=>row.qty+" × "+label(row))});
      $("summary").close();
      processing=false;
      $("payment").inert=false;
      checkoutId=crypto.randomUUID();
      lines=[];
      reference={};
      for (const key of ["name","phone","discount","table"]) $(key).value="";
      $("interstate").checked=false;
      $("mode").value="dine";
      drawCart();
      return;
    }
    const response = await fetch("pay/", {
      method:"POST", headers:{"X-CSRFToken":csrf},
      body:new URLSearchParams({token:review.token, payments:JSON.stringify(tender())})
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    location.replace(result.url);
  } catch (error) {
    $("payment-error").textContent = error.message;
    processing = false;
    $("payment").inert = false;
  }
};

const route = new URLSearchParams(location.search);
if (!shell && route.has("resume")) {
  const saved = Array.from($("saved").querySelectorAll("[data-id]"))
    .find(button => button.dataset.id === route.get("resume"));
  if (saved) saved.click();
  else $("notice").textContent = "Order no longer available. Refresh Tables.";
} else if (!shell && route.has("table")) {
  $("mode").value = "table";
  const option = Array.from($("table").options || [])
    .find(row => row.value === route.get("table") && !row.disabled && row.value);
  $("table").value = option ? option.value : "";
  update();
  if (!option) $("notice").textContent = "Table unavailable. Refresh Tables.";
}
