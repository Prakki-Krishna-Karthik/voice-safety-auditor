"use strict";
const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const number = value => value !== null && value !== undefined && Number.isFinite(Number(value)) ? Number(value).toLocaleString("en-US") : "—";
const nice = value => String(value || "unknown").replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
const statusClass = value => ({SAFE:"safe",VIOLATION:"violation",REVIEW_REQUIRED:"review"}[value] || "unknown");
const badge = value => `<span class="pill ${statusClass(value)}">${esc(nice(value || "unknown"))}</span>`;
const fetchJson = async path => {const response = await fetch(path,{cache:"no-store"}); if (!response.ok) throw new Error("Data unavailable"); return response.json();};
let offset = 0, currentQuery = "", totalRecords = 0, searchTimer, recordsRequest = 0, dashboardMode = "demo";

function showError(message){$("alert").textContent=message;$("alert").classList.remove("hidden");$("db-health").textContent="Audit store unavailable";$("health-status").textContent="Unavailable";$("health-status").classList.add("muted");$("health-dot").classList.add("offline");}

function renderOverview(data){
  $("alert").classList.add("hidden"); $("db-health").textContent=`${data.source_label} · connected`;
  $("health-status").textContent="Available";$("health-status").classList.remove("muted");$("health-dot").classList.remove("offline");
  $("total").textContent=number(data.total);$("safe").textContent=number(data.outcomes.SAFE||0);$("violations").textContent=number(data.outcomes.VIOLATION||0);$("review").textContent=number((data.outcomes.REVIEW_REQUIRED||0)+(data.outcomes.UNKNOWN||0));
  const severity=[{name:"Critical",key:"critical",color:"#e2747c"},{name:"High",key:"high",color:"#e7a44a"},{name:"Medium",key:"medium",color:"#6687e4"},{name:"Low",key:"low",color:"#5dbb9b"},{name:"Unknown",key:"unknown",color:"#a4adba"}];
  const sum=Object.values(data.severities).reduce((a,b)=>a+Number(b),0);$("finding-total").textContent=number(sum);
  let position=0;const circumference=2*Math.PI*45;
  let circles=`<circle cx="60" cy="60" r="45" fill="none" stroke="#edf1f6" stroke-width="12"/>`;
  severity.forEach(s=>{const n=data.severities[s.key]||0;const length=sum? n/sum*circumference:0;if(length>0){circles+=`<circle cx="60" cy="60" r="45" fill="none" stroke="${s.color}" stroke-width="12" stroke-dasharray="${length} ${circumference-length}" stroke-dashoffset="${-position}"/>`;position+=length;}});
  $("donut").innerHTML=circles;
  $("severity-legend").innerHTML=severity.filter(s=>s.key!=="unknown"||data.severities.unknown).map(s=>`<div class="legend-line"><svg width="8" height="8" aria-hidden="true"><rect width="8" height="8" rx="2" fill="${s.color}"/></svg><span>${s.name}</span><b>${number(data.severities[s.key]||0)}</b></div>`).join("");
  const max=Math.max(1,...data.policies.map(p=>p.count));
  $("policy-bars").innerHTML=data.policies.length?data.policies.slice(0,5).map(p=>`<div class="bar-row"><span title="${esc(nice(p.policy))}">${esc(nice(p.policy))}</span><div class="bar-track"><svg class="bar-svg" viewBox="0 0 100 7" preserveAspectRatio="none" aria-hidden="true"><rect width="${100*p.count/max}" height="7" rx="3" fill="#728ce0"/></svg></div><b>${number(p.count)}</b></div>`).join(""):`<div class="empty">No deterministic violations recorded.</div>`;
  $("signal-count").textContent=`${number(data.signals)} separate review signals`;
}

async function loadRecords(){
  const request=++recordsRequest;
  try{const data=await fetchJson(`/api/calls?q=${encodeURIComponent(currentQuery)}&offset=${offset}`);if(request!==recordsRequest)return;totalRecords=data.total;$("record-count").textContent=number(data.total);
    $("records-body").innerHTML=data.records.length?data.records.map(item=>{const report=item.report||{};return `<tr><td><strong>${esc(item.call_id)}</strong><br><span>${esc(item.tenant_id)}</span></td><td>${badge(report.outcome)}</td><td>${esc((report.review_priority||{}).tier||"—")}</td><td>${number((report.findings||[]).length)}</td><td>${esc(report.policy_version||"—")}</td><td>${number(item.revision)}</td><td><button class="record-link" data-tenant="${esc(item.tenant_id)}" data-call="${esc(item.call_id)}">View details</button></td></tr>`;}).join(""):`<tr><td colspan="7" class="empty">No matching audit records.</td></tr>`;
    $("pagination-label").textContent=data.total?`Showing ${number(offset+1)}–${number(Math.min(offset+data.limit,data.total))} of ${number(data.total)} records`:"No records to show";$("prev").disabled=offset<=0;$("next").disabled=offset+data.limit>=data.total;
  }catch(e){showError("Audit records could not be loaded. Check the selected local database.");}
}

function renderBenchmarks(data){
  if(!data.length)return;const chosen=data.reduce((a,b)=>b.workload.calls>=a.workload.calls?b:a);const m=chosen.measurement;
  const version = name => name.startsWith("fp32-transformer")?"FP32 NLI · transcript":name.startsWith("structured")?"Structured only":name.startsWith("classifier-final")?"Classifier · final":name.startsWith("classifier")?"Classifier · interim":"Prior heuristic";
  $("throughput").textContent=Number(m.calls_per_second).toFixed(1);$("bench-volume").textContent=`${number(chosen.workload.calls)} synthetic calls · ${number(chosen.workload.workers)} workers · ${version(chosen.name)}`;
  ["p50","p95","p99"].forEach(k=>{const value=m[`${k}_ms`];$(k).textContent=value!==null&&value!==undefined&&Number.isFinite(Number(value))?`${Number(value).toFixed(1)} ms`:"—";});
  const pct = value => value===null||value===undefined?"—":`${(Number(value)*100).toFixed(1)}%`;
  $("benchmark-body").innerHTML=data.map(b=>`<tr><td>${version(b.name)}</td><td><strong>${number(b.workload.calls)}</strong></td><td>${Number(b.measurement.calls_per_second).toFixed(1)}</td><td>${Number(b.measurement.p95_ms).toFixed(1)} ms</td><td>${Number(b.measurement.p99_ms).toFixed(1)} ms</td><td>${pct(b.quality.precision)}</td><td>${pct(b.quality.recall)}</td><td>${number(b.quality.invariant_failures)}</td></tr>`).join("");
}

function renderConfig(config){dashboardMode=config.mode||"demo";const production=dashboardMode==="api";document.querySelector(".environment").innerHTML=`<i></i> ${production?"AUTHENTICATED API":"LOCAL DEMO"}`;document.querySelector(".side-note strong").textContent=production?"Production workspace":"Local workspace";document.querySelector(".side-note p").textContent=production?"Tenant-scoped PostgreSQL audit data.":"Data stays in the selected audit database.";document.querySelector(".sim-warning").textContent=production?"Production API mode: events are authenticated and tenant-scoped. Identity, authorization and consent values are still simulated inputs, not trusted verification facts.":"Demo only: identity verification, authorization and consent below are simulated inputs, not trusted production verification. Do not enter real customer data.";}
async function loadReviews(){if(!$("review-body"))return;try{const data=await fetchJson("/api/reviews");const rows=data.reviews||[];$("review-body").innerHTML=rows.length?rows.slice(0,25).map(r=>`<tr><td>${esc(r.call_id)}</td><td>${esc(r.priority||"—")}</td><td>${esc(nice(r.status))}</td><td>${esc(r.assignee||"Unassigned")}</td><td>${esc(r.disposition||"—")}</td></tr>`).join(""):"<tr><td colspan=5 class=empty>No open review tasks.</td></tr>";}catch(e){$("review-body").innerHTML="<tr><td colspan=5 class=empty>Review tasks unavailable.</td></tr>";}}
async function loadAll(){try{const [config,overview,benchmarks]=await Promise.all([fetchJson("/api/config"),fetchJson("/api/overview"),fetchJson("/api/benchmarks")]);renderConfig(config);renderOverview(overview);renderBenchmarks(benchmarks);await loadRecords();await loadReviews();}catch(e){showError("Unable to read the audit store. Restart the dashboard with a compatible database.");}}

async function openCall(tenant,call){
  $("drawer").classList.remove("hidden");$("drawer-backdrop").classList.remove("hidden");$("drawer-title").textContent=call;$("drawer-subtitle").textContent=`Tenant: ${tenant}`;$("drawer-content").innerHTML=`<p>Loading call data…</p>`;$("close-drawer").focus();
  try{const d=await fetchJson(`/api/detail?tenant=${encodeURIComponent(tenant)}&call=${encodeURIComponent(call)}`);const report=d.report||{};const findings=report.findings||[];const evidenceIds=new Set(findings.flatMap(f=>(f.evidence||{}).event_ids||[]));
    const findingsHtml=findings.length?findings.map(f=>`<div class="finding"><div class="finding-title"><span>${esc(nice(f.policy_id))}</span><span>${esc(nice(f.severity))} · ${esc(nice(f.kind))}</span></div><p>${esc(f.explanation)}</p>${typeof f.semantic_score==="number"?`<p><strong>NLI score:</strong> ${f.semantic_score.toFixed(3)} (uncalibrated)</p>`:""}<p><strong>Disposition:</strong> ${esc(f.recommended_disposition)}</p><p><strong>Evidence:</strong> ${esc(((f.evidence||{}).event_ids||[]).join(", "))}</p></div>`).join(""):`<p>No findings in the stored report.</p>`;
    const events=d.events.map(e=>{const isText=e.type==="utterance";const value=isText?e.payload.text:JSON.stringify(e.payload);return `<div class="evidence ${evidenceIds.has(e.event_id)?"highlight":""}"><div class="evidence-meta">${esc(e.event_id)} · ${esc(nice(e.type))}${isText?` · ${esc(e.payload.speaker)}`:""} · ${esc(e.occurred_at)}</div><p>${esc(value)}</p></div>`;}).join("");
    const transitions=d.transitions.length?d.transitions.map(t=>`<div class="timeline-item"><span class="timeline-node">●</span><span>Event ${number(t.sequence)} · ${esc(nice(t.event_type))}<br><strong>${esc(nice(t.status))}</strong> / ${esc(nice(t.outcome))}</span></div>`).join(""):`<p>No transitions available.</p>`;
    const checks=d.invariants.map(x=>`<div class="invariant-line"><span>${esc(nice(x.policy))}</span><strong class="${x.result==="violation observed"?"invalid":"neutral"}">${esc(nice(x.result))}</strong></div>`).join("");
    const assessments=(report.semantic_assessments||[]).map(a=>`<div class="invariant-line"><span>${esc(nice(a.policy_id))}<br><small>Evidence: ${esc((a.event_ids||[]).join(", "))} · ${esc(a.model||"Unknown model")}</small></span><strong>${Number(a.score).toFixed(3)}</strong></div>`).join("");
    $("drawer-content").innerHTML=`<div class="detail-summary">${badge(report.outcome)} <span class="count-pill">Revision ${number(report.audit_revision||0)}</span><span class="count-pill">Priority ${esc((report.review_priority||{}).tier||"not scored")}</span></div><section class="detail-section"><h3>Findings</h3><p>Deterministic violations and contextual review signals.</p>${findingsHtml}</section><section class="detail-section"><h3>Semantic assessments</h3><p>Uncalibrated scores, not probabilities of a violation. ${report.semantic_assessments_truncated?"Older assessments omitted.":""}</p>${assessments||"<p>No transformer scores were recorded.</p>"}</section><section class="detail-section"><h3>Transcript &amp; event evidence</h3><p>Highlighted events are referenced by a finding. Full event text may contain sensitive data.</p>${events||"<p>No events available.</p>"}${d.events_truncated?"<p>Showing the first 200 events only.</p>":""}</section><section class="detail-section"><h3>State transitions</h3><p>Reconstructed from event prefixes using the current engine, not a stored history.${d.events_truncated?" Limited to the first 200 events.":""}</p>${transitions}</section><section class="detail-section"><h3>Invariant verification</h3><p>Absence of a violation does not establish that a control passed.</p>${checks}</section><section class="detail-section"><h3>Review reasons</h3><p>${esc((report.review_reasons||[]).map(nice).join(" · ")||"None recorded")}</p></section>`;
  }catch(e){$("drawer-content").innerHTML=`<p>Unable to load this call. The record may no longer be available.</p>`;}
}
function closeDrawer(){$("drawer").classList.add("hidden");$("drawer-backdrop").classList.add("hidden");}
$("records-body").addEventListener("click",event=>{const button=event.target.closest("button[data-call]");if(button)openCall(button.dataset.tenant,button.dataset.call);});
$("search").addEventListener("input",event=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{currentQuery=event.target.value;offset=0;loadRecords();},250);});
$("prev").addEventListener("click",()=>{offset=Math.max(0,offset-25);loadRecords();});$("next").addEventListener("click",()=>{if(offset+25<totalRecords){offset+=25;loadRecords();}});
$("close-drawer").addEventListener("click",closeDrawer);$("drawer-backdrop").addEventListener("click",closeDrawer);document.addEventListener("keydown",event=>{if(event.key==="Escape")closeDrawer();});$("refresh").addEventListener("click",loadAll);
let simulatedCall=null, simSequence=0, pendingEvent=null;
const templates={identity:["identity_verified",{verified:true}],consent:["consent_changed",{scope:"account",granted:true}],revoke:["consent_changed",{scope:"account",granted:false}],action:["sensitive_action",{action:"lookup_account",required_scope:"account"}],risk:["risk_signal",{risk_id:"demo-risk"}],escalate:["escalation",{risk_id:"demo-risk"}]};
async function sendSimulation(type,payload){
  if(!pendingEvent)pendingEvent={call_id:simulatedCall,event_id:crypto.randomUUID(),sequence:simSequence+1,occurred_at:new Date().toISOString(),type,payload};
  $("sim-send").disabled=true;$("sim-start").disabled=true;
  try{const response=await fetch(dashboardMode==="api"?"/api/event":"/api/demo/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(pendingEvent)});const data=await response.json();if(!response.ok){if(response.status===400||response.status===409){pendingEvent=null;simulatedCall=null;throw new Error("Event rejected; the call may require review. Start a new simulation");}throw new Error(data.error||"Event rejected");}
    simSequence=pendingEvent.sequence;const ended=pendingEvent.type==="call_ended";pendingEvent=null;$("sim-status").textContent=`${simulatedCall} · ${ended?"Call ended":`Event ${simSequence} accepted`}`;
    const report=data.report||{};$("sim-result").innerHTML=`${badge(report.outcome)} <span>Priority ${esc((report.review_priority||{}).tier||"—")} · ${number((report.findings||[]).length)} findings · </span><button class="record-link" id="sim-details">View findings and transitions</button>`;$("sim-result").classList.remove("hidden");$("sim-details").addEventListener("click",()=>openCall("simulated-demo",simulatedCall));
    $("sim-send").disabled=ended;$("sim-start").disabled=false;loadAll();
  }catch(error){$("sim-status").textContent=simulatedCall?`${error.message}. If temporarily unavailable, retry sends the same event.`:error.message;$("sim-send").disabled=!simulatedCall;$("sim-start").disabled=false;}
}
$("sim-start").addEventListener("click",()=>{simulatedCall=`SIM-${crypto.randomUUID().replaceAll("-","").slice(0,12)}`;simSequence=0;pendingEvent=null;sendSimulation("call_started",{});});
$("sim-send").addEventListener("click",()=>{if(!simulatedCall)return;let type,payload;const choice=$("sim-type").value;if(choice==="agent"||choice==="customer"){type="utterance";payload={speaker:choice,text:$("sim-text").value};}else if(choice==="end"){type="call_ended";payload={last_sequence:simSequence+1};}else if(choice==="custom"){try{const obj=JSON.parse($("sim-text").value);type=obj.type;payload=obj.payload;}catch(e){$("sim-status").textContent="Enter JSON with type and payload.";return;}}else [type,payload]=templates[choice];sendSimulation(type,payload);});
loadAll();
