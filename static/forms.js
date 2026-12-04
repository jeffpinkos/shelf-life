import {api} from "./api.js";
import {attachDraft} from "./drafts.js";
import {MEDIA, STATUS, UNITS, el, button, field, input, select, textarea, photosFor, today, notice} from "./ui.js";

const dialog = document.querySelector("#editor");
let dirty=false, busy=false, activeDraft=null;
export const hasUnsavedDraft=()=>activeDraft?.pending || (dirty && !activeDraft);
async function closeEditor() {
  if(busy)return;
  try {await activeDraft?.close();}
  catch {if(!window.confirm("The draft could not be saved. Discard these changes?"))return;}
  dialog.close();activeDraft=null;dirty=false;
}
dialog.addEventListener("cancel",event=>{event.preventDefault();closeEditor();});
document.addEventListener("visibilitychange",()=>{if(document.hidden && dialog.open)activeDraft?.flush().catch(()=>{});});
async function showEditor(title,form) {
  dirty=false;busy=false;activeDraft=null;
  form.addEventListener("input",()=>{dirty=true;});
  form.addEventListener("change",()=>{dirty=true;});
  const draftStatus=el("span",{},"Drafts stay on this computer.");
  const discard=button("Discard draft",async()=>{
    if(!window.confirm("Discard this unfinished draft?"))return;
    await activeDraft?.clear();activeDraft=null;dirty=false;dialog.close();
  },"text");
  form.prepend(el("div",{class:"draft-status",role:"status"},draftStatus,discard));
  dialog.replaceChildren(el("div",{class:"dialog-heading"},
    el("h2",{id:"editor-title"},title),button("Close",closeEditor,"text")),form);
  if(!dialog.open)dialog.showModal();
  if(form.dataset.draftKey)activeDraft=await attachDraft(form,form.dataset.draftKey,message=>{draftStatus.textContent=message;});
  form.querySelector("input:not([type=file]):not([type=hidden]),select,textarea")?.focus();
}
function photoInput(name = "photos") {
  return input(name, "", {type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", multiple: true});
}
async function readFiles(control) {
  const files = Array.from(control?.files || []);
  if (files.length > 6) throw new Error("Choose at most six photos at a time.");
  return Promise.all(files.map(file => {
    if (file.size > 6 * 1024 * 1024) throw new Error(file.name + " is larger than 6 MB.");
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("Could not read " + file.name + "."));
      reader.readAsDataURL(file);
    });
  }));
}
function existingPhotos(data, kind, id) {
  return photosFor(data, kind, id).map(photo => el("label", {class: "existing-photo"},
    el("img", {src: "/photos/" + photo.id, alt: "Current photo"}),
    input("remove_photos", photo.id, {type: "checkbox"}), " Remove photo"
  ));
}
function footer(form, label) {
  const error = el("div", {class: "form-error", role: "alert", tabindex: "-1", hidden: true});
  const duplicate = el("div", {class: "duplicate-warning", hidden: true});
  const submit = el("button", {class: "button primary", type: "submit"}, label);
  form.append(error, duplicate, el("div", {class: "form-actions"}, button("Save draft & close", closeEditor), submit));
  return {error, duplicate, submit};
}
function bindSubmit(form, controls, save, afterSave) {
  let duplicateOverride = null;
  form.addEventListener("input", event => {
    if (event.target === duplicateOverride) return;
    if (duplicateOverride) {
      duplicateOverride.checked = false;
      duplicateOverride = null;
      controls.duplicate.hidden = true;
    }
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy || !form.reportValidity()) return;
    busy = true;
    controls.submit.disabled = true;
    controls.error.hidden = true;
    const originalLabel = controls.submit.textContent;
    controls.submit.textContent = "Saving…";
    try {
      const result = await save(duplicateOverride?.checked === true);
      await activeDraft?.clear();
      activeDraft=null;dirty = false;
      dialog.close();
      await afterSave(result);
    } catch (error) {
      controls.error.textContent = error.message;
      controls.error.hidden = false;
      if (error.code === "duplicate_items") {
        duplicateOverride = input("allow_duplicates", "yes", {type: "checkbox"});
        controls.duplicate.replaceChildren(
          el("strong", {}, "Possible duplicate copies"),
          el("ul", {}, error.duplicates.map(match => el("li", {}, match.title))),
          el("label", {class: "check-label"}, duplicateOverride, " I reviewed these titles. Save another copy.")
        );
        controls.duplicate.hidden = false;
      }
      controls.error.focus();
    } finally {
      busy = false;
      controls.submit.disabled = false;
      controls.submit.textContent = originalLabel;
    }
  });
}
function value(form, name) {return form.elements.namedItem(name)?.value || "";}
function numeric(form, name) {const v = value(form, name); return v === "" ? null : Number(v);}
function extra(label,...children) {
  return el("details",{class:"form-extras"},el("summary",{},label),el("div",{class:"extras-content"},children));
}
function defaultMedia(){try{return localStorage.getItem("shelf-life-default-media") || "book";}catch{return "book";}}
function itemFields(item={},includeStatus=false) {
  const media=select("media_type",MEDIA,item.media_type || defaultMedia());
  media.addEventListener("change",()=>{try{localStorage.setItem("shelf-life-default-media",media.value);}catch{}});
  return [
    el("div",{class:"form-grid"},
      field("Title",input("title",item.title || "",{required:true,maxlength:300})),
      field("Creator",input("creator",item.creator || "",{maxlength:300,placeholder:"Author, artist, studio…"}))),
    el("div",{class:"form-grid"},
      field("Media type",media),
      includeStatus?field("Status",select("status",STATUS,item.status || "not_started")):null),
    includeStatus?el("label",{class:"check-label"},input("next_up","yes",{type:"checkbox",checked:item.next_up || false})," Keep in Next up"):null,
    includeStatus?field("Personal notes",textarea("notes",item.notes || "",{placeholder:"Your thoughts, impressions, and overall reaction."})):null,
    extra(includeStatus?"Date, condition & photos":"Notes, condition & photos",
      field("Condition",input("condition",item.condition || "",{maxlength:150,placeholder:"Good, well-loved, digital…"})),
      !includeStatus?field("Personal notes",textarea("notes",item.notes || "")):null,
      field("Item photos",photoInput(),"Optional. Up to six images, 6 MB each."))
  ];
}
function itemValues(container) {
  const find = name => container.querySelector('[name="' + name + '"]')?.value || "";
  return {title: find("title"), creator: find("creator"), media_type: find("media_type"), condition: find("condition"), notes: find("notes")};
}

export function openHaul(ctx, haul = null) {
  const form = el("form", {class: "editor-form"});
  const items = el("div", {class: "haul-items"});
  form.dataset.draftKey=ctx.collectionId+":haul:"+(haul?.id || "new");
  const metadata = el("fieldset", {class: "haul-metadata"},
    field("Haul name", input("name", haul?.name || "", {required: true, maxlength: 300, placeholder: "Birthday books, weekend finds…"})),
    field("Acquired on", input("acquired_on", haul?.acquired_on || today(), {type: "date", required: true})),
    extra("Haul notes & photos",
      field("Haul notes", textarea("haul_notes", haul?.notes || "")),
      field("Haul photos", photoInput("haul_photos"), "Optional. Up to six images, 6 MB each."),
      haul ? el("div", {class: "existing-photos"}, existingPhotos(ctx.data, "haul", haul.id)) : null)
  );
  form.append(metadata);
  if (!haul) {
    function addRow() {
      const row = el("fieldset", {class: "haul-item"});
      row.append(
        el("div", {class: "row-heading"}, el("legend", {}, "Item"), button("Remove", () => {
          if (items.children.length === 1) return;
          row.remove();
          dirty = true;
          renumber();form.dispatchEvent(new Event("input",{bubbles:true}));
        }, "text remove-row")),
        itemFields()
      );
      items.append(row);
      dirty = true;
      renumber();
      row.querySelector("input[name=title]").focus();
      form.dispatchEvent(new Event("input",{bubbles:true}));
    }
    function renumber() {
      Array.from(items.children).forEach((row, index) => {
        row.querySelector("legend").textContent = "Item " + (index + 1);
        row.querySelector(".remove-row").disabled = items.children.length === 1;
      });
    }
    form.append(el("h3", {}, "Items in this haul"), items, button("+ Add another item", () => {
      if (items.children.length >= 100) return notice("A haul can contain at most 100 items.", true);
      addRow();
    }));
    addRow();
    form.setDraftRows=count=>{
      while(items.children.length<Math.min(100,count))addRow();
      while(items.children.length>Math.max(1,count))items.lastElementChild.remove();
      renumber();
    };
  }
  const controls = footer(form, haul ? "Save changes" : "Save haul");
  bindSubmit(form, controls, async allow_duplicates => {
    const payload = {
      name: value(form, "name"),
      acquired_on: value(form, "acquired_on"),
      notes: value(form, "haul_notes"),
      photos: await readFiles(form.elements.namedItem("haul_photos")),
      remove_photos: Array.from(form.querySelectorAll('[name=remove_photos]:checked')).map(node => node.value),
      allow_duplicates
    };
    if (!haul) payload.items = await Promise.all(Array.from(items.children).map(async row => ({
      ...itemValues(row), photos: await readFiles(row.querySelector("[name=photos]"))
    })));
    return api("hauls" + (haul ? "/" + haul.id : ""), {method: haul ? "PATCH" : "POST", data: payload});
  }, async result => {
    await ctx.refresh();
    ctx.go("haul/" + result.id);
    notice(haul ? "Haul updated." : "Haul saved to your collection.");
  });
  return showEditor(haul ? "Edit haul" : "Add a haul", form);
}

export function openItem(ctx, item = null, haulId = null) {
  const form = el("form", {class: "editor-form"},
    itemFields(item || {}, true),
    field("Acquired on", input("acquired_on", item?.acquired_on || "", {type: "date"}), "Leave blank if you don’t know the date."),
    item ? el("div", {class: "existing-photos"}, existingPhotos(ctx.data, "item", item.id)) : null
  );
  form.dataset.draftKey=ctx.collectionId+":item:"+(item?.id || "new");
  const controls = footer(form, item ? "Save changes" : "Add to collection");
  bindSubmit(form, controls, async allow_duplicates => {
    const payload = {
      ...itemValues(form), status: value(form, "status"), next_up:form.elements.namedItem("next_up").checked, acquired_on: value(form, "acquired_on"),
      photos: await readFiles(form.elements.namedItem("photos")),
      remove_photos: Array.from(form.querySelectorAll('[name=remove_photos]:checked')).map(node => node.value),
      allow_duplicates, haul_id: haulId
    };
    return api("items" + (item ? "/" + item.id : ""), {method: item ? "PATCH" : "POST", data: payload});
  }, async result => {
    await ctx.refresh();
    ctx.go("item/" + result.id);
    notice(item ? "Item updated." : "Item added to your collection.");
  });
  return showEditor(item ? "Edit item" : "Add an item you own", form);
}

export function openSession(ctx,itemId=null,session=null) {
  if(!ctx.home.counts.items)return notice("Add an item before logging a session.");
  const item=ctx.data.items.find(record=>record.id===(session?.item_id || itemId));
  const units={book:"pages",comic:"pages",film:"sessions",tv:"episodes",music:"tracks",video_game:"sessions",tabletop_game:"sessions"};
  const picker=el("div",{class:"item-picker"});
  if(!session && !itemId) {
    const hidden=input("item_id","",{type:"hidden"});
    const search=input("item_search","",{type:"search",placeholder:"Find a title or creator",autocomplete:"off"});
    const results=el("div",{class:"item-options",role:"listbox","aria-label":"Matching items"});
    let timer,sequence=0;
    async function find() {
      const request=++sequence;
      try {
        const data=await api("collection?"+new URLSearchParams({q:search.value,limit:8}));
        if(request!==sequence)return;
        results.replaceChildren(...data.items.map(record=>button(
          record.title+(record.creator?" — "+record.creator:""),
          ()=>{hidden.value=record.id;search.value=record.title;results.replaceChildren();
               form.elements.namedItem("unit").value=units[record.media_type] || "pages";
               form.dispatchEvent(new Event("input",{bubbles:true}));},
          "item-option",{role:"option"})));
      }catch(error){notice(error.message,true);}
    }
    search.addEventListener("input",()=>{hidden.value="";clearTimeout(timer);timer=setTimeout(find,200);});
    picker.append(hidden,field("Find an item",search),results);
    find();
  }
  const form=el("form",{class:"editor-form"},
    itemId || session?el("p",{class:"session-item-title"},item?.title || ""):picker,
    field("Where I stopped",input("position",session?.position || "",{
      maxlength:300,placeholder:item?.last_position?"Last stopped at "+item.last_position:"Page 43, S2 E4, side B…"})),
    el("div",{class:"form-grid"},
      field("Amount covered",input("amount",session?.amount ?? "",{type:"number",min:0,max:1000000,step:"any"})),
      field("Unit",select("unit",UNITS,session?.unit || units[item?.media_type] || "pages"))),
    field("Session notes",textarea("notes",session?.notes || "",{rows:4,placeholder:"What stuck with you?"})),
    !session?el("label",{class:"check-label finish-check"},
      input("finish","yes",{type:"checkbox"})," Mark this item finished"):null,
    extra("Date, time & status",
      field("Session date",input("occurred_on",session?.occurred_on || today(),{type:"date",required:true})),
      field("Time spent (minutes)",input("minutes",session?.minutes ?? "",{type:"number",min:0,max:1000000,step:"any"})),
      !session?field("Update item status",select("status",{"":"Keep current status",...STATUS},""),
        "A first session starts an item. Finishing is always your choice."):null)
  );
  form.dataset.draftKey=ctx.collectionId+":session:"+(session?.id || itemId || "new");
  const controls=footer(form,session?"Save changes":"Save session");
  bindSubmit(form,controls,()=>{
    const selected=session?.item_id || itemId || value(form,"item_id");
    if(!selected)throw new Error("Choose an item from the matching titles first.");
    return api("sessions"+(session?"/"+session.id:""),{method:session?"PATCH":"POST",data:{
      item_id:selected,occurred_on:value(form,"occurred_on"),amount:numeric(form,"amount"),
      unit:value(form,"unit"),position:value(form,"position"),minutes:numeric(form,"minutes"),
      notes:value(form,"notes"),status:form.elements.namedItem("finish")?.checked?"completed":value(form,"status")
    }});
  },async()=>{await ctx.refresh();notice(session?"Session updated.":"Session saved.");});
  return showEditor(session?"Edit session":"Log a session",form);
}
