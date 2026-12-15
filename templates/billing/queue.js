"use strict";
const el = id => document.getElementById(id);
const shell = !!el("locked-shell");
const liveProfile = JSON.parse(el("device").textContent);
const liveItems = JSON.parse(el("catalog").textContent);
const textBytes = s => new TextEncoder().encode(s);
const dialog = el("offlineDialog");
let vault, profile, syncing=false, installPrompt, workerReady;
const statusText = s => el("syncStatus").textContent=s;

function storage() {
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open("cafe-cash-v1",1);
    request.onupgradeneeded=()=>request.result.createObjectStore("records");
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(request.error);
  });
}
function transact(db,method,...args) {
  return new Promise((resolve,reject)=>{
    const tx=db.transaction("records",["get","getAllKeys"].includes(method)?"readonly":"readwrite");
    const request=tx.objectStore("records")[method](...args);
    tx.oncomplete=()=>resolve(request.result);
    tx.onabort=()=>reject(tx.error);
  });
}
async function openVault(user, pass) {
  const db=await storage();
  const namespace=await crypto.subtle.digest("SHA-256",textBytes(JSON.stringify([location.pathname,user])));
  const prefix=Array.from(new Uint8Array(namespace)).join("-")+":";
  const handle=await crypto.subtle.importKey("raw",textBytes(pass),"PBKDF2",false,["deriveKey"]);
  const key=await crypto.subtle.deriveKey({name:"PBKDF2",hash:"SHA-256",salt:namespace,iterations:600000},
    handle,{name:"AES-GCM",length:256},false,["encrypt","decrypt"]);
  return {
    async read(id) {
      const record=await transact(db,"get",prefix+id);
      if (!record) return null;
      const bytes=await crypto.subtle.decrypt({name:"AES-GCM",iv:record.iv,additionalData:textBytes(id)},key,record.data);
      return JSON.parse(new TextDecoder().decode(bytes));
    },
    async save(id,value,replace=false) {
      const iv=crypto.getRandomValues(new Uint8Array(12));
      const data=await crypto.subtle.encrypt({name:"AES-GCM",iv,additionalData:textBytes(id)},key,textBytes(JSON.stringify(value)));
      await transact(db,replace?"put":"add",{iv,data},prefix+id);
    },
    async ids() {
      return (await transact(db,"getAllKeys")).filter(k=>k.startsWith(prefix) && k!==prefix+"profile")
        .map(k=>k.slice(prefix.length));
    },
    remove:id=>transact(db,"delete",prefix+id)
  };
}
// A rejected payment stays paused until the cashier explicitly retries or resolves it.
const conflicts=new Map();
async function pendingSales() {
  const rows=[];
  for (const id of await vault.ids()) {
    const sale=await vault.read(id);
    if (sale) {
      if (sale.conflict) conflicts.set(id,sale.conflict);
      rows.push(sale);
    }
  }
  return rows.sort((a,b)=>a.created.localeCompare(b.created));
}
async function displayQueue() {
  const rows=await pendingSales();
  el("offlineBtn").textContent=(navigator.onLine?"Queue":"Offline")+" · "+rows.length;
  el("queueList").replaceChildren();
  for (const sale of rows) {
    const box=document.createElement("details"), title=document.createElement("summary");
    title.textContent=sale.id.slice(0,8)+" · ₹"+sale.quote.total+" · "+(conflicts.get(sale.id)||"Pending");
    box.append(title);
    const details=document.createElement("pre");
    details.style.whiteSpace="pre-wrap";
    details.textContent=new Date(sale.created).toLocaleString()+"\n"+sale.id+"\n"+sale.items.join("\n")+
      "\nCash ₹"+sale.cash+" · Change "+sale.change;
    box.append(details);
    if (conflicts.has(sale.id)) {
      const retry=document.createElement("button");
      retry.textContent="Retry this sale";
      retry.onclick=async()=>{
        if (syncing) return;
        conflicts.delete(sale.id);
        delete sale.conflict;
        await vault.save(sale.id,sale,true);
        syncSales();
      };
      box.append(retry);
      const remove=document.createElement("button");
      remove.textContent="Mark manually reconciled";
      remove.onclick=async()=>{
        if (syncing || !confirm("Check bill history first. Remove this local sale only after manual reconciliation?")) return;
        await vault.remove(sale.id);
        await displayQueue();
      };
      box.append(remove);
    }
    el("queueList").append(box);
  }
  return rows;
}
async function syncSales() {
  if (!vault || syncing) return;
  syncing=true;
  try {
    const rows=await displayQueue();
    if (!rows.length || !navigator.onLine) return;
    if (rows.every(row=>conflicts.has(row.id))) { el("offlineBtn").textContent="Review · "+rows.length; return; }
    const session=await fetch("session/",{cache:"no-store",signal:AbortSignal.timeout(15000)});
    if (!session.ok) throw Error("Sign in again with the original account, then unlock the queue.");
    const identity=await session.json();
    if (identity.member!==profile.member) throw Error("Sign in with the original cafe account.");
    const receipts=[];
    for (const sale of rows) {
      if (conflicts.has(sale.id)) continue;
      const response=await fetch("sync/",{method:"POST",signal:AbortSignal.timeout(30000),headers:{"Content-Type":"application/json","X-CSRFToken":identity.csrf},
        body:JSON.stringify(sale)});
      if (response.status===403 || response.status===404) throw Error("Check login, subscription and permissions.");
      if (response.status>=500) throw Error("Server unavailable. Retrying automatically.");
      const result=await response.json();
      if (!response.ok) {
        const reason=result.error || "Review required";
        conflicts.set(sale.id,reason);
        await vault.save(sale.id,{...sale,conflict:reason},true);
        continue;
      }
      if (!result.number || !result.url) throw Error("Missing acknowledgement.");
      await vault.remove(sale.id);
      conflicts.delete(sale.id);
      const a=document.createElement("a");
      a.href=result.url;
      a.textContent=sale.id.slice(0,8)+" → "+result.number;
      receipts.push(a);
    }
    const left=await displayQueue();
    statusText(left.length?"Review pending orders below.":"Synced. Open a receipt below.");
    for (const link of receipts) el("syncStatus").append(document.createElement("br"),link);
    if (left.length) el("offlineBtn").textContent="Review · "+left.length;
  } catch(error) {
    statusText(error.message+" Unsynced sales stay on this device.");
    el("offlineBtn").textContent="Sync pending";
  } finally { syncing=false; }
}
async function queueCash(payload) {
  await vault.save(payload.id,payload);
  statusText("Saved locally · "+payload.id.slice(0,8)+" · Change "+payload.change+". Final invoice after sync.");
  if (!dialog.open) dialog.showModal();
  syncSales();
}
async function unlock(event) {
  event.preventDefault();
  el("unlock").disabled=true;
  try {
    if (!shell && !liveProfile) throw Error("Active subscription and cafe settings required.");
    const user=shell?el("offlineUser").value:liveProfile.user;
    const candidate=await openVault(user,el("secret").value);
    const saved=await candidate.read("profile");
    if (shell && !saved) throw Error("No prepared menu for this username.");
    if (saved && liveProfile && saved.device.member!==liveProfile.member)
      throw Error("This username has a different local account.");
    if (!shell) {
      await Promise.race([workerReady,new Promise((_,reject)=>
        setTimeout(()=>reject(Error("Worker not ready. Reconnect and reload POS.")),15000))]);
      await candidate.save("profile",{device:liveProfile,items:liveItems},!!saved);
    }
    profile=shell?saved.device:liveProfile;
    vault=candidate;
    if (shell) startPos(saved.items);
    el("unlockForm").hidden=true;
    el("offlineClose").hidden=false;
    el("syncNow").hidden=false;
    el("lockQueue").hidden=false;
    el("cashier").textContent=user;
    el("offlineInfo").textContent="Offline cash · "+user+" · "+location.pathname.split("/")[2]+
      " · valid until "+new Date(profile.until*1000).toLocaleString()+". Reconnect before closing your shift.";
    statusText("Ready. Keep this tab open for automatic sync.");
    navigator.storage?.persist?.().catch(()=>{});
    dialog.close();
    syncSales();
    dispatchEvent(new Event("vaultready"));
  } catch(error) {
    statusText(error.name==="OperationError"?"Incorrect device passphrase.":error.message);
  } finally { el("unlock").disabled=false; el("secret").value=""; }
}
function boot() {
  if (!shell) startPos(liveItems);
  if (!navigator.serviceWorker || !crypto.subtle || !window.indexedDB) {
    el("offlineBtn").onclick=()=>alert("Offline mode requires HTTPS or localhost and browser storage.");
    return;
  }
  workerReady=navigator.serviceWorker.register("sw.js",{scope:"./"}).then(()=>navigator.serviceWorker.ready);
  workerReady.catch(()=>statusText("Offline setup failed. Reconnect and reload."));
  el("offlineBtn").onclick=()=>dialog.showModal();
  el("unlockForm").onsubmit=unlock;
  el("syncNow").onclick=syncSales;
  el("lockQueue").onclick=()=>{
    if (confirm("Lock offline storage and reload? Unsaved cart edits will be lost.")) location.replace(location.pathname);
  };
  if (shell) {
    el("offlineInfo").textContent="Offline · Enter your cafe username and device passphrase.";
    el("offlineClose").hidden=true;
    dialog.oncancel=event=>{if (!vault) event.preventDefault();};
    dialog.showModal();
  }
  addEventListener("online",()=>{
    syncSales();
    // The browser may report connectivity before the first request can reach the server.
    setTimeout(syncSales,2500);
  });
  addEventListener("offline",syncSales);
  setInterval(syncSales,30000);
  addEventListener("beforeinstallprompt",event=>{
    event.preventDefault();
    installPrompt=event;
    el("installApp").hidden=false;
  });
  el("installApp").onclick=async()=>{
    await installPrompt.prompt();
    el("installApp").hidden=true;
  };
}
