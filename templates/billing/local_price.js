// Match the server's half-up paise arithmetic and largest-remainder allocation.
function localQuote(cart, catalog, profile) {
  if (!profile || Date.now() >= profile.until * 1000) throw Error("Reconnect to refresh offline access.");
  if (!["dine","takeaway"].includes(cart.mode)) throw Error("Tables require a live connection.");
  if (cart.phone && !/^\+?[0-9]{10,15}$/.test(cart.phone)) throw Error("Check customer phone.");
  if (!cart.lines.length || cart.lines.length > 100) throw Error("Use 1 to 100 items.");
  const round = (n,d) => (n*2n+d)/(2n*d);
  function cents(v) {
    if (!/^\d{1,20}(\.\d{1,2})?$/.test(v)) throw Error("Check money amounts.");
    const [a,b=""] = String(v).split(".");
    return BigInt(a+b.padEnd(2,"0"));
  }
  function money(n) {
    if (n<0n) return "-"+money(-n);
    return (n/100n)+"."+String(n%100n).padStart(2,"0");
  }
  function reduction(row, base) {
    const amount = cents(row.discount || "0");
    const percent = row.kind === "percent";
    if (amount > (percent ? 10000n : base)) throw Error("Discount exceeds the allowed amount.");
    return percent ? round(base*amount,10000n) : amount;
  }
  let subtotal=0n, balance=0n;
  const rows = cart.lines.map((row,index) => {
    const item=catalog.get(row.id);
    if (!item || !Number.isInteger(row.qty) || row.qty<1 || row.qty>999999) throw Error("Check items and quantities.");
    const price=id => cents(item.options.find(opt => opt.id===id).price);
    let unit=row.variant ? price(row.variant) : cents(item.price);
    for (const id of row.addons) unit+=price(id);
    if (unit>999999999999n) throw Error("Unit price exceeds limit.");
    const full=unit*BigInt(row.qty), net=full-reduction(row,full);
    subtotal+=full;
    balance+=net;
    return {index,full,net,rate:profile.gst ? BigInt(item.gst) : 0n};
  });
  const discount=reduction(cart,balance);
  let remainder=discount;
  for (const row of rows) {
    row.share=balance ? discount*row.net/balance : 0n;
    row.rest=balance ? discount*row.net%balance : 0n;
    remainder-=row.share;
  }
  for (const row of [...rows].sort((a,b)=>a.rest===b.rest ? a.index-b.index : a.rest>b.rest ? -1 : 1)) {
    if (!remainder) break;
    row.share++; remainder--;
  }
  const tax={taxable:0n,service_charge:0n,cgst:0n,sgst:0n,igst:0n};
  const lines=rows.map(({full,net,rate,share})=>{
    const amount=net-share;
    if ((full-amount)*100n>full*BigInt(profile.limit)) throw Error("Manager approval requires online POS.");
    const included=profile.inclusive ? round(amount*rate,100n+rate) : 0n;
    const base=amount-included, fee=round(base*cents(profile.service),10000n);
    const gst=included+round((profile.inclusive ? fee : base+fee)*rate,100n);
    tax.taxable+=base+fee;
    tax.service_charge+=fee;
    if (cart.interstate) tax.igst+=gst;
    else {
      tax.cgst+=round(gst,2n);
      tax.sgst+=gst/2n;
    }
    return money(base+fee+gst);
  });
  const gst=tax.cgst+tax.sgst+tax.igst, gross=tax.taxable+gst, total=round(gross,100n)*100n;
  return {total:money(total),subtotal:money(subtotal),discount:money(subtotal-balance+discount),
    rounding:money(total-gross),gst:money(gst),lines,
    tax:Object.fromEntries(Object.entries(tax).map(([k,v])=>[k,money(v)]))};
}
