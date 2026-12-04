import {api} from "./api.js";
import {getDraft} from "./drafts.js";
import {el,link,notice} from "./ui.js";
import {home,collection,activity,itemDetail,haulDetail,trash,backups,notFound} from "./views.js";
import {openHaul,openItem,openSession,hasUnsavedDraft} from "./forms.js";
const root=document.querySelector("#app");
const initial={
  collection:{q:"",media_type:"",status:"",sort:"title",view:"grid",page:1},
  backlog:{q:"",media_type:"",status:"",sort:"priority",view:"grid",page:1},
  activity:{q:"",media_type:"",month:"",page:1}
};
let stored={};try{stored=JSON.parse(localStorage.getItem("shelf-life-preferences") || "{}");}catch{}
const ctx={
  data:{hauls:[],items:[],sessions:[],photos:[]},home:null,pickId:null,collectionId:"original",generation:0,
  filters:Object.fromEntries(Object.entries(initial).map(([key,value])=>[key,{...value,...stored[key]}])),
  savePreferences(){try{localStorage.setItem("shelf-life-preferences",JSON.stringify(ctx.filters));}catch{}},
  ingest(bundle={}) {
    function unique(rows){return Array.from(new Map(rows.map(row=>[row.id,row])).values());}
    ctx.data={
      hauls:unique([...(ctx.home?.hauls || []),...(bundle.hauls || [])]),
      items:unique([...(ctx.home?.items || []),...(bundle.items || [])]),
      sessions:bundle.sessions || ctx.home?.sessions || [],
      photos:unique([...(ctx.home?.photos || []),...(bundle.photos || [])])
    };
  },
  openHaul:haul=>openHaul(ctx,haul),
  openItem:(item,haulId)=>openItem(ctx,item,haulId),
  async openSession(itemId=null,session=null) {
    if(itemId && !ctx.data.items.some(item=>item.id===itemId)){
      const detail=await api("items/"+itemId);ctx.ingest(detail);
    }
    return openSession(ctx,itemId,session);
  },
  go(route){const hash="#/"+route;if(location.hash===hash)ctx.render();else location.hash=hash;},
  async newPick(){ctx.pickId=(await api("pick"+(ctx.pickId?"?exclude="+encodeURIComponent(ctx.pickId):""))).id;await ctx.refresh();},
  async refresh() {
    const data=await api("home"+(ctx.pickId?"?pick="+encodeURIComponent(ctx.pickId):""));
    ctx.home=data;ctx.collectionId=data.collection_id;ctx.pickId=data.pick_id;ctx.ingest();
    try{ctx.hasHaulDraft=!!await getDraft(ctx.collectionId+":haul:new");}catch{ctx.hasHaulDraft=false;}
    await ctx.render();
  },
  collectionData(backlog) {
    const filters=ctx.filters[backlog?"backlog":"collection"];
    return api("collection?"+new URLSearchParams({...filters,backlog:backlog?"1":"",limit:24}));
  },
  activityData(){return api("activity?"+new URLSearchParams({...ctx.filters.activity,limit:25}));},
  async remove(table,id,destination) {
    await api(table+"/"+id,{method:"DELETE"});
    if(destination!==undefined)ctx.go(destination);
    await ctx.refresh();
    const label={items:"Item",sessions:"Session",hauls:"Haul grouping"}[table];
    notice(label+" moved to Trash.",false,{label:"Undo",run:async()=>{
      await api(table+"/"+id+"/restore",{method:"POST",data:{}});
      await ctx.refresh();
    }});
  },
  async render() {
    const generation=++ctx.generation;
    const [page="",id]=location.hash.replace(/^#\/?/,"").split("/");
    root.setAttribute("aria-busy","true");
    try {
      let content,bundle;
      if(!page){ctx.ingest();content=home(ctx);}
      else if(page==="collection" || page==="backlog"){bundle=await ctx.collectionData(page==="backlog");ctx.ingest(bundle);content=collection(ctx,bundle,page==="backlog");}
      else if(page==="activity"){bundle=await ctx.activityData();ctx.ingest(bundle);content=activity(ctx,bundle);}
      else if(page==="item" && id){bundle=await api("items/"+id);ctx.ingest(bundle);content=itemDetail(ctx,bundle);}
      else if(page==="haul" && id){bundle=await api("hauls/"+id);ctx.ingest(bundle);content=haulDetail(ctx,bundle);}
      else if(page==="trash"){bundle=await api("trash");content=trash(ctx,bundle);}
      else if(page==="backups"){bundle=await api("backup-status");content=backups(ctx,bundle);}
      else content=notFound();
      if(generation!==ctx.generation)return;
      shell(page,content);
    } catch(error) {
      if(generation!==ctx.generation)return;
      shell(page,error.status===404?notFound():el("div",{},
        el("h1",{},"Couldn’t open this page"),el("p",{class:"page-intro"},error.message),
        el("button",{class:"button primary",onClick:()=>ctx.refresh()},"Try again")));
    } finally {if(generation===ctx.generation)root.removeAttribute("aria-busy");}
  }
};
function shell(page,content) {
  const active=page==="item"?"collection":page==="haul"?"":page;
  const nav=(path,label)=>link(label,"#/"+path,{class:"nav-link"+(active===path?" active":""),
    ...(active===path?{"aria-current":"page"}:{})});
  root.replaceChildren(
    el("aside",{class:"sidebar"},
      link([el("span",{class:"brand-word"},"Shelf"),el("span",{class:"brand-word"},"Life")],"#/",{class:"brand","aria-label":"Shelf Life home"}),
      el("nav",{"aria-label":"Main navigation"},[["","Home"],["collection","Collection"],["backlog","Backlog"],["activity","Activity"]].map(([path,label])=>nav(path,label))),
      el("nav",{class:"utility-nav","aria-label":"Collection tools"},nav("backups","Backups"),nav("trash","Trash"))),
    el("main",{id:"main-content",tabindex:"-1"},content));
  document.title=(content.querySelector("h1")?.textContent || "Shelf Life")+" · Shelf Life";
}
window.addEventListener("hashchange",async()=>{await ctx.render();window.scrollTo(0,0);document.querySelector("main")?.focus({preventScroll:true});});
window.addEventListener("beforeunload",event=>{if(hasUnsavedDraft()){event.preventDefault();event.returnValue="";}});
window.addEventListener("focus",()=>{if(ctx.home && !document.querySelector("#editor").open)ctx.refresh().catch(error=>notice(error.message,true));});
ctx.refresh().catch(error=>{
  root.replaceChildren(el("main",{class:"loading"},el("h1",{},"Couldn’t open your collection"),
    el("p",{},error.message),link("Try again","/",{class:"button primary"})));
});
