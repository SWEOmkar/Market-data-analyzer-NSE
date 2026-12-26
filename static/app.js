let tf="Day",data=null;
const f=n=>Number(n).toLocaleString("en-IN",{maximumFractionDigits:2});
const cls=s=>s>=15?"up":s<=-15?"down":"";
const names=["NIFTY","BANKNIFTY","SENSEX"];
const bands=["1 SD points","1 SD low","1 SD high","2 SD low","2 SD high","3 SD low","3 SD high"];
sd.insertAdjacentHTML("beforeend",[["p","Price"],["v","Volatility %"]].map(([k,t])=>`<tr><td>${t}</td>${names.map(n=>`<td><input id="${k}${n}" inputmode="decimal" aria-label="${n} ${t}" oninput="ranges()"></td>`).join("")}</tr>`).join("")
 +bands.map((t,i)=>`<tr><td>${t}</td>${names.map(n=>`<td id="b${i}${n}">-</td>`).join("")}</tr>`).join(""));
function ranges(){
 names.forEach(n=>{
  const d=(data&&data.indices[n])||{},P=document.getElementById("p"+n),V=document.getElementById("v"+n);
  P.placeholder=d.spot||"";V.placeholder=d.vol||"";
  const p=Number(P.value||d.spot),v=Number(V.value||d.vol),m=p*v/100/Math.sqrt(252);
  [m,p-m,p+m,p-2*m,p+2*m,p-3*m,p+3*m].forEach((x,i)=>document.getElementById("b"+i+n).textContent=m>0?f(Math.round(x)):"-");
 });
}
function draw(){
 if(!data)return;
 ranges();
 tabs.innerHTML=data.timeframes.map(t=>`<button aria-pressed="${t==tf}" onclick="tf='${t}';draw()">${t}</button>`).join("");
 const scores=[];
 out.innerHTML=Object.entries(data.indices).map(([n,d])=>{
  if(!d.frames)return `<section><h2>${n}</h2><p>${d.error}</p></section>`;
  const a=d.frames[tf];
  if(a&&!d.error)scores.push(a.score);
  return `<section><h2>${n} ${f(d.spot)}</h2><small>Expiry ${d.expiry}, updated ${d.updated} IST</small>
  ${d.error?`<p class="down">Showing old data. ${d.error}</p>`:""}
  <h2 class="${a?cls(a.score):""}">${a?`${a.label} (${a.score})`:"Collecting history for "+tf}</h2>
  <dl>${[["Total call OI",f(d.call_oi)],["Total put OI",f(d.put_oi)],["PCR, all strikes",d.pcr],
  ["Resistance",f(d.resistance)],["Support",f(d.support)],["Max pain",f(d.max_pain)],
  ...(a?[["PCR near ATM",a.pcr],["Call OI change",f(a.d_call)],["Put OI change",f(a.d_put)],["Price move",a.move+"%"]]:[])]
  .map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl></section>`}).join("");
 const s=scores.length?Math.round(scores.reduce((x,y)=>x+y)/scores.length):null;
 head.textContent=s===null?"Waiting for data":`${s>=40?"Strong bullish":s>=15?"Bullish":s>-15?"Neutral":s>-40?"Bearish":"Strong bearish"} (${s}) from ${scores.length} of 3`;
 head.className=s===null?"":cls(s);
 beam.style.transform=`rotate(${-(s||0)*0.08}deg)`;
}
async function load(){
 try{data=await (await fetch("/api/tilt")).json();draw()}
 catch(e){head.textContent="Server not reachable. Restart market_tilt.py"}
}
load();setInterval(load,5000);
