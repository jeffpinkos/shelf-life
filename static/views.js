import {api,downloadBackup} from "./api.js";
import {MEDIA,STATUS,el,link,button,input,select,field,icon,dateLabel,timeLabel,sizeLabel,gallery,photosFor,sessionSummary,notice,pages} from "./ui.js";

const heading=(title,...actions)=>el("header",{class:"page-heading"},el("h1",{},title),el("div",{class:"heading-actions"},actions));
const empty=(title,copy,action=null)=>el("div",{class:"empty-state"},el("h3",{},title),el("p",{},copy),action);
const count=n=>n+(n===1?" item":" items");
const ordered=items=>[...items].sort((a,b)=>a.title.localeCompare(b.title));
const message=(error,retry)=>empty("Couldn’t load these entries.",error.message,button("Try again",retry));
function queueButton(ctx,item) {
  return button(item.next_up?"Remove from Next up":"Add to Next up",async()=>{
    await api("items/"+item.id,{method:"PATCH",data:{next_up:!item.next_up}});
    await ctx.refresh();notice(item.next_up?"Removed from Next up.":"Added to Next up.");
  },"text queue-action",{"aria-pressed":!!item.next_up});
}
function itemRow(ctx,item,{quick=false}={}) {
  const photo=photosFor(ctx.data,"item",item.id)[0];
  return el("li",{class:"item-row"+(quick?" quick-item":"")},
    photo?el("img",{class:"item-thumb",src:"/photos/"+photo.id,alt:"",loading:"lazy"}):icon(item.media_type),
    el("div",{class:"item-row-copy"},link(item.title,"#/item/"+item.id,{class:"item-name"}),
      quick?el("p",{class:"muted last-position"},item.last_position?"Stopped at "+item.last_position:item.creator || MEDIA[item.media_type]):null),
    quick?button("Log session",()=>ctx.openSession(item.id),"secondary"):
      el("span",{class:"item-creator"},item.creator || MEDIA[item.media_type]));
}
function continueSection(ctx,title,ids) {
  if(!ids.length)return null;
  const items=ids.map(id=>ctx.home.items.find(item=>item.id===id)).filter(Boolean);
  return el("section",{class:"continue-section","aria-label":title},
    el("div",{class:"section-heading"},el("h2",{},title),link("See backlog","#/backlog",{class:"quiet-link"})),
    el("ul",{class:"item-list"},items.map(item=>itemRow(ctx,item,{quick:true}))));
}
function haulEntry(ctx,haul) {
  const items=ordered(ctx.home.items.filter(item=>item.haul_id===haul.id));
  const photo=photosFor(ctx.data,"haul",haul.id)[0];
  return el("article",{class:"haul-entry"},
    el("div",{class:"haul-title-row"},el("div",{},
      el("h2",{},link(haul.name,"#/haul/"+haul.id)),
      el("p",{class:"haul-date"},dateLabel(haul.acquired_on)+" · "+count(haul.item_count))),
      photo?el("img",{class:"haul-thumb",src:"/photos/"+photo.id,alt:"Photo of "+haul.name}):null),
    el("ul",{class:"item-list"},items.map(item=>itemRow(ctx,item))),
    haul.item_count>items.length?link("See all "+count(haul.item_count),"#/haul/"+haul.id,{class:"more-link"}):null);
}
export function home(ctx) {
  const data=ctx.home,item=data.items.find(item=>item.id===ctx.pickId);
  const recent=el("section",{class:"recent-hauls","aria-label":"Recent hauls"},
    data.hauls.length?data.hauls.map(haul=>haulEntry(ctx,haul)):
      empty("Your next haul starts here.","Add books, records, films, or games as a batch. Everything joins your collection."));
  const pick=el("aside",{class:"backlog-panel","aria-label":"From your backlog"},
    el("h2",{class:"panel-heading"},"From your backlog"),
    item?[
      el("h3",{class:"pick-title"},item.title),item.creator?el("p",{class:"pick-creator"},item.creator):null,
      el("p",{class:"pick-meta"},MEDIA[item.media_type]+" · "+STATUS[item.status]),
      item.notes?el("p",{class:"pick-note"},item.notes):null,
      el("div",{class:"pick-actions"},link("Open item","#/item/"+item.id,{class:"button primary"}),
        button("Another pick",()=>ctx.newPick()))
    ]:empty("Nothing waiting yet.","Unfinished things you own will appear here."),
    el("section",{class:"recent-activity"},el("h2",{class:"panel-heading"},"Recently active"),
      data.sessions.length?data.sessions.slice(0,3).map(session=>{
        const record=data.items.find(item=>item.id===session.item_id);
        return el("article",{class:"mini-session"},
          link(record?.title || "Item","#/item/"+session.item_id,{class:"mini-title"}),
          el("p",{},sessionSummary(session)),el("small",{class:"muted"},dateLabel(session.occurred_on)));
      }):el("p",{class:"muted"},"Your first session will appear here.")));
  return el("div",{},heading("Recent hauls",button("+ Add a haul",()=>ctx.openHaul(),"primary")),
    ctx.hasHaulDraft?el("div",{class:"draft-banner"},el("span",{},"You have an unfinished haul."),
      button("Resume draft",()=>ctx.openHaul(),"text")):null,
    el("div",{class:"home-columns"},recent,pick),
    continueSection(ctx,"Continue",data.in_progress_ids));
}
function cover(ctx,item) {
  const photo=photosFor(ctx.data,"item",item.id)[0];
  return photo?el("img",{src:"/photos/"+photo.id,alt:"Photo of "+item.title,loading:"lazy"}):
    el("div",{class:"cover-fallback media-"+item.media_type,"aria-hidden":"true"},
      icon(item.media_type),el("span",{class:"cover-title"},item.title),
      el("span",{class:"cover-creator"},item.creator || MEDIA[item.media_type]));
}
function itemGrid(ctx,items) {
  return el("div",{class:"collection-grid"},items.map(item=>el("article",{class:"collection-tile"},
    link(cover(ctx,item),"#/item/"+item.id,{class:"cover-link",tabindex:"-1","aria-hidden":"true"}),
    el("div",{class:"tile-copy"},link(item.title,"#/item/"+item.id,{class:"tile-title"}),
      el("p",{class:"muted"},item.creator || MEDIA[item.media_type]),
      el("p",{class:"tile-meta"},MEDIA[item.media_type]+" · "+STATUS[item.status]),
      item.last_position?el("p",{class:"tile-position"},"Stopped at "+item.last_position):null,
      ["not_started","in_progress"].includes(item.status)?queueButton(ctx,item):null))));
}
function itemTable(ctx,items) {
  return el("div",{class:"table-scroll"},el("table",{class:"collection-table"},
    el("thead",{},el("tr",{},["Item","Media","Status","Condition","Last session"].map(label=>el("th",{scope:"col"},label)))),
    el("tbody",{},items.map(item=>el("tr",{},
      el("td",{},el("div",{class:"table-title"},icon(item.media_type),el("div",{},
        link(item.title,"#/item/"+item.id,{class:"table-item-name"}),
        item.creator?el("span",{class:"table-creator"},item.creator):null))),
      el("td",{},MEDIA[item.media_type]),el("td",{},STATUS[item.status]),
      el("td",{},item.condition || "—"),el("td",{},item.last_session?dateLabel(item.last_session):"—"))))));
}
export function collection(ctx,initial,backlog=false) {
  const filters=ctx.filters[backlog?"backlog":"collection"];
  const result=el("div",{class:"browse-results"});
  const summary=el("p",{class:"result-summary","aria-live":"polite"});
  let sequence=0,timer;
  async function load(page=1) {
    filters.page=page;ctx.savePreferences();
    const request=++sequence;result.setAttribute("aria-busy","true");
    try {
      const data=await ctx.collectionData(backlog);
      if(request!==sequence)return;
      ctx.ingest(data);paint(data);
    }catch(error){if(request===sequence)result.replaceChildren(message(error,()=>load(page)));}
    finally{if(request===sequence)result.removeAttribute("aria-busy");}
  }
  function paint(data) {
    summary.textContent=count(data.total)+(backlog?" unfinished":" in your collection");
    result.replaceChildren(data.items.length?
      (filters.view==="list"?itemTable(ctx,data.items):itemGrid(ctx,data.items)):
      empty(backlog?"Nothing waiting here.":"No matching items.","Try another search or filter."),
      pages(data,page=>load(page)));
  }
  const search=input("search",filters.q || "",{type:"search",placeholder:"Search titles, creators, or notes","aria-label":"Search collection",
    onInput:event=>{filters.q=event.target.value;clearTimeout(timer);timer=setTimeout(()=>load(),220);}});
  const media=select("media",{"":"All media",...MEDIA},filters.media_type || "",{"aria-label":"Filter by media",
    onChange:event=>{filters.media_type=event.target.value;load();}});
  const status=select("status",{"":"All statuses",...(backlog?{not_started:"Not started",in_progress:"In progress"}:STATUS)},filters.status || "",{
    "aria-label":"Filter by status",onChange:event=>{filters.status=event.target.value;load();}});
  const sort=select("sort",{...(backlog?{priority:"In progress & Next up"}:{}),title:"Title",creator:"Creator",
    newest:"Recently added",acquired:"Recently acquired",oldest:"Longest owned",active:"Recently active"},filters.sort,{
      "aria-label":"Sort collection",onChange:event=>{filters.sort=event.target.value;load();}});
  const grid=button("Covers",()=>setView("grid"),"view-button",{"aria-pressed":filters.view!=="list"});
  const list=button("List",()=>setView("list"),"view-button",{"aria-pressed":filters.view==="list"});
  function setView(view){filters.view=view;ctx.savePreferences();grid.setAttribute("aria-pressed",view==="grid");list.setAttribute("aria-pressed",view==="list");load(filters.page || 1);}
  const queue=backlog && ctx.home.next_up_ids.length?
    el("section",{class:"next-section","aria-label":"Next up"},el("h2",{},"Next up"),
      el("p",{class:"muted"},"A few things you’ve chosen from your own shelves."),
      el("div",{class:"next-up-list"},ctx.home.next_up_ids.map(id=>{
        const item=ctx.home.items.find(item=>item.id===id);
        return item?el("div",{class:"next-up-row"},link(item.title,"#/item/"+id),queueButton(ctx,item)):null;
      }))):
    backlog?el("section",{class:"next-section"},el("h2",{},"Next up"),
      el("p",{class:"muted"},"Choose a few owned items below. Add to Next up whenever something catches your eye.")):null;
  paint(initial);
  return el("div",{},heading(backlog?"Backlog":"Collection",
    backlog?button("Pick something",async()=>{const pick=await api("pick");if(pick.id)ctx.go("item/"+pick.id);else notice("There are no unfinished items.");}):
      button("+ Add an item",()=>ctx.openItem(),"primary")),
    backlog?continueSection(ctx,"In progress",ctx.home.in_progress_ids):null,queue,
    backlog?el("h2",{class:"browse-heading"},"Browse unfinished"):null,
    el("div",{class:"filters"},search,media,status),
    el("div",{class:"browse-toolbar"},field("Order",sort),
      el("div",{class:"view-switch",role:"group","aria-label":"Collection view"},grid,list)),
    summary,result);
}
function sessionEntry(ctx,session,showTitle=false) {
  const item=ctx.data.items.find(item=>item.id===session.item_id);
  return el("article",{class:"session-entry"},
    el("div",{class:"session-top"},el("div",{},
      showTitle?el("h3",{},link(item?.title || "Item","#/item/"+session.item_id)):null,
      el("p",{class:"session-date"},dateLabel(session.occurred_on))),
      el("div",{class:"quiet-actions"},button("Edit",()=>ctx.openSession(session.item_id,session),"text"),
        button("Move to Trash",()=>ctx.remove("sessions",session.id),"text danger"))),
    el("p",{class:"session-summary"},sessionSummary(session)),
    session.notes?el("p",{class:"prose"},session.notes):null);
}
export function activity(ctx,initial) {
  const filters=ctx.filters.activity;
  const result=el("div",{class:"session-list"});
  const summary=el("p",{class:"result-summary","aria-live":"polite"});
  let timer,sequence=0;
  function paint(data) {
    summary.textContent=data.total+(data.total===1?" session":" sessions");
    result.replaceChildren(...(data.sessions.length?data.sessions.map(session=>sessionEntry(ctx,session,true)):
      [empty("A little time with something good.","Log reading, viewing, listening, or play from any item. Change the filters to browse your diary.")]),
      pages(data,page=>load(page)));
  }
  async function load(page=1) {
    filters.page=page;ctx.savePreferences();const request=++sequence;
    try{const data=await ctx.activityData();if(request!==sequence)return;ctx.ingest(data);paint(data);}
    catch(error){result.replaceChildren(message(error,()=>load(page)));}
  }
  paint(initial);
  return el("div",{},heading("Activity",button("+ Log a session",()=>ctx.openSession(),"primary")),
    el("div",{class:"filters activity-filters"},
      input("diary_search",filters.q || "",{type:"search","aria-label":"Search diary",placeholder:"Search impressions, stopping points, or titles",
        onInput:event=>{filters.q=event.target.value;clearTimeout(timer);timer=setTimeout(()=>load(),220);}}),
      select("media",{"":"All media",...MEDIA},filters.media_type || "",{"aria-label":"Filter diary by media",
        onChange:event=>{filters.media_type=event.target.value;load();}}),
      input("month",filters.month || "",{type:"month","aria-label":"Browse diary by month",
        onChange:event=>{filters.month=event.target.value;load();}})),
    (filters.q || filters.media_type || filters.month)?button("Clear diary filters",()=>{
      Object.assign(filters,{q:"",media_type:"",month:"",page:1});ctx.savePreferences();ctx.render();
    },"text"):null,
    summary,result);
}
export function itemDetail(ctx,data) {
  const item=data.item,haul=data.hauls[0],history=el("div",{},data.sessions.map(session=>sessionEntry(ctx,session)));
  const controls=el("div",{class:"history-pages"},pages(data.history,page=>loadHistory(page)));
  async function loadHistory(page) {
    const result=await api("activity?"+new URLSearchParams({item_id:item.id,page,limit:25}));
    ctx.ingest(result);history.replaceChildren(...result.sessions.map(session=>sessionEntry(ctx,session)));
    controls.replaceChildren(pages(result,next=>loadHistory(next)));
  }
  const status=select("item_status",STATUS,item.status,{"aria-label":"Item status",onChange:async event=>{
    const control=event.target;control.disabled=true;
    try{await api("items/"+item.id,{method:"PATCH",data:{status:control.value}});await ctx.refresh();notice("Status updated.");}
    catch(error){control.value=item.status;notice(error.message,true);}
    finally{control.disabled=false;}
  }});
  return el("div",{},link("Collection","#/collection",{class:"back-link"}),
    heading(item.title,button("+ Log a session",()=>ctx.openSession(item.id),"primary"),button("Edit item",()=>ctx.openItem(item))),
    el("div",{class:"detail-meta"},el("span",{},MEDIA[item.media_type]),
      item.creator?el("span",{},item.creator):null,item.condition?el("span",{},"Condition: "+item.condition):null),
    el("div",{class:"item-toolbar"},el("label",{},"Status ",status),
      el("span",{class:"muted"},item.acquired_on?"Owned since "+dateLabel(item.acquired_on):"Acquisition date not recorded"),
      haul?link(haul.name,"#/haul/"+haul.id):null),
    ["not_started","in_progress"].includes(item.status)?queueButton(ctx,item):null,
    gallery(ctx.data,"item",item.id),
    el("section",{class:"detail-section"},el("h2",{},"Personal notes"),
      item.notes?el("p",{class:"prose item-notes"},item.notes):
        el("p",{class:"muted"},"Your notes and overall reaction can go here."),
      !item.notes?button("Write a note",()=>ctx.openItem(item),"text"):null),
    el("section",{class:"detail-section"},
      el("div",{class:"section-heading"},el("h2",{},"Session diary"),button("+ Log a session",()=>ctx.openSession(item.id),"text")),
      el("p",{class:"muted"},data.summary.sessions+" sessions"+
        (data.summary.minutes?" · "+Number(data.summary.minutes.toFixed(2))+" minutes logged":"")+
        (item.last_position?" · Last stopped at "+item.last_position:"")),
      data.sessions.length?history:empty("No sessions yet.","Record where you stopped and what stayed with you."),controls),
    el("div",{class:"delete-area"},button("Move item to Trash",()=>ctx.remove("items",item.id,"collection"),"text danger"),
      el("p",{class:"hint"},"Its sessions and photos will be kept for recovery.")));
}
export function haulDetail(ctx,data) {
  const haul=data.haul;
  return el("div",{},link("Home","#/",{class:"back-link"}),
    heading(haul.name,button("+ Add an item",()=>ctx.openItem(null,haul.id),"primary"),button("Edit haul",()=>ctx.openHaul(haul))),
    el("p",{class:"haul-date"},dateLabel(haul.acquired_on)+" · "+count(haul.item_count)),
    gallery(ctx.data,"haul",haul.id),haul.notes?el("p",{class:"prose haul-notes"},haul.notes):null,
    el("ul",{class:"item-list haul-detail-items"},data.items.map(item=>itemRow(ctx,item))),
    !data.items.length?empty("This haul has no items.","Add something to the haul whenever you like."):null,
    el("div",{class:"delete-area"},button("Move haul to Trash",()=>ctx.remove("hauls",haul.id,""),"text danger"),
      el("p",{class:"hint"},"Its items and sessions will remain in your collection.")));
}
export function trash(ctx,data) {
  const result=el("div",{class:"trash-list"});
  function paint(page) {
    result.replaceChildren(...(page.entries.length?page.entries.map(entry=>el("article",{class:"trash-row"},
      el("div",{},el("h2",{},entry.title),el("p",{class:"muted"},
        ({items:"Item",hauls:"Haul grouping",sessions:"Session",photos:"Photo"})[entry.kind]+" · Removed "+timeLabel(entry.deleted_at)),
        entry.child_count?el("p",{class:"hint"},entry.child_count+" sessions will return with this item."):null),
      button("Restore",async()=>{await api(entry.kind+"/"+entry.id+"/restore",{method:"POST",data:{}});await ctx.refresh();notice("Restored to your collection.");}))):
      [empty("Nothing in Trash.","Removed items, hauls, sessions, and photos can be recovered here.")]),
      pages(page,async number=>{paint(await api("trash?page="+number));}));
  }
  paint(data);
  return el("div",{},heading("Trash"),el("p",{class:"page-intro"},"Restore something you removed. Nothing here is automatically erased."),result);
}
export function backups(ctx,data) {
  const current=data.copies.find(copy=>copy.id===data.collection_id);
  const history=data.history;
  const last=history[0];
  const error=el("p",{class:"form-error",role:"alert",hidden:true});
  const preview=el("div",{class:"restore-preview"});
  const file=input("backup","",{type:"file",accept:".zip,application/zip",required:true});
  const name=input("copy_name","",{maxlength:100,placeholder:"Recovered collection"});
  file.addEventListener("change",()=>preview.replaceChildren());
  const form=el("form",{class:"restore-form"},
    field("Backup ZIP",file,"Preview it first. Recovery creates a separate collection."),
    field("Name for the recovered copy",name),
    el("button",{type:"submit",class:"button secondary"},"Preview backup"),error,preview);
  form.addEventListener("submit",async event=>{
    event.preventDefault();if(!form.reportValidity())return;
    const selected=file.files[0];
    if(selected.size>128*1024*1024){error.textContent="Choose a ZIP no larger than 128 MB.";error.hidden=false;return;}
    const submit=form.querySelector('[type=submit]');submit.disabled=true;error.hidden=true;
    try {
      const info=await api("restore-preview",{method:"POST",body:selected});
      preview.replaceChildren(el("h3",{},"Ready to recover"),
        el("p",{},info.counts.items!==undefined?count(info.counts.items)+", "+info.counts.sessions+" sessions, "+info.photos+" photos.":"An older PostgreSQL backup. Counts will be checked during recovery."),
        el("p",{class:"hint"},"Your open collection will be kept."),
        button("Restore a separate copy",async event=>{
          const button=event.currentTarget;button.disabled=true;
          try{await api("restore-copy?"+new URLSearchParams({name:name.value}),{method:"POST",body:selected});await ctx.refresh();notice("Recovered a separate collection.");}
          catch(problem){error.textContent=problem.message;error.hidden=false;button.disabled=false;}
        },"primary"));
    }catch(problem){error.textContent=problem.message;error.hidden=false;}
    finally{submit.disabled=false;}
  });
  const copies=el("section",{class:"detail-section"},el("h2",{},"Recovered copies"),
    data.copies.length?data.copies.map(copy=>el("article",{class:"copy-row"},
      el("div",{},el("h3",{},copy.name),el("p",{class:"muted"},timeLabel(copy.created_at)+" · "+count(copy.counts.items))),
      data.collection_id===copy.id?el("span",{class:"current-copy"},"Open now"):
        button("Open this copy",()=>activate(copy.id,copy.name)))):
      el("p",{class:"muted"},"Recovered collections will appear here."),
    data.collection_id!=="original"?button("Return to original collection",()=>activate("original","your original collection")):null);
  async function activate(id,label) {
    if(!window.confirm("Open "+label+"? The collection you’re leaving will be kept."))return;
    await api("collections/"+id+"/activate",{method:"POST",data:{}});
    ctx.pickId=null;await ctx.refresh();ctx.go("");notice("Collection opened.");
  }
  return el("div",{},heading("Backups"),
    el("p",{class:"page-intro"},"Keep a copy of your collection, notes, and photos together."),
    el("section",{class:"backup-overview"},el("div",{},
      el("h2",{},current?.name || "Original collection"),
      el("p",{},last?"Last backup created "+timeLabel(last.created_at):"No backup has been created for this collection yet."),
      el("p",{class:"hint"},"Includes entries in Trash. Keep downloaded backups somewhere you can find them.")),
      button("Download backup",async()=>{await downloadBackup();await ctx.refresh();notice("Backup created. Check your browser’s downloads.");},"primary")),
    history.length?el("details",{class:"backup-history"},el("summary",{},"Recent backups"),
      history.map(entry=>el("p",{},timeLabel(entry.created_at)+" · "+sizeLabel(entry.size_bytes)))):null,
    el("section",{class:"detail-section"},el("h2",{},"Recover a separate collection"),form),copies);
}
export function notFound(){return el("div",{},heading("Entry not found"),empty("This entry is no longer here.",
  "Look in Trash to recover a removed entry, or return to your collection.",
  link("Open collection","#/collection",{class:"button primary"})));}
