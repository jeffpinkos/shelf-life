const database = () => new Promise((resolve,reject) => {
  const request=indexedDB.open("shelf-life-drafts",1);
  request.onupgradeneeded=()=>request.result.createObjectStore("drafts");
  request.onsuccess=()=>resolve(request.result);
  request.onerror=()=>reject(request.error);
});
async function transaction(mode, operation) {
  const db=await database();
  try {
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction("drafts",mode);
      const request=operation(tx.objectStore("drafts"));
      let value;
      request.onsuccess=()=>{value=request.result;};
      tx.oncomplete=()=>resolve(value);
      tx.onerror=()=>reject(tx.error || request.error);
      tx.onabort=()=>reject(tx.error || new Error("Draft could not be saved."));
    });
  } finally {db.close();}
}
export const getDraft=key=>transaction("readonly",store=>store.get(key));
export const deleteDraft=key=>transaction("readwrite",store=>store.delete(key));

function capture(form) {
  const indexes={};
  const fields=[];
  for(const control of form.elements) {
    if(!control.name || control.name==="allow_duplicates")continue;
    const index=indexes[control.name] || 0; indexes[control.name]=index+1;
    fields.push({name:control.name,index,type:control.type,value:control.value,checked:control.checked,
                 files:control.type==="file"?Array.from(control.files):undefined});
  }
  return {fields,rows:form.querySelectorAll(".haul-item").length,updated_at:new Date().toISOString()};
}
function restore(form,snapshot) {
  form.setDraftRows?.(snapshot.rows || 1);
  for(const field of snapshot.fields || []) {
    const controls=Array.from(form.elements).filter(control=>control.name===field.name);
    const control=controls[field.index];
    if(!control)continue;
    if(control.type==="file") {
      const transfer=new DataTransfer();
      for(const file of field.files || [])transfer.items.add(file);
      control.files=transfer.files;
    } else if(control.type==="checkbox" || control.type==="radio") {
      if(control.value===field.value)control.checked=field.checked;
    } else control.value=field.value;
  }
}
export async function attachDraft(form,key,status) {
  let timer, writing=Promise.resolve(), disposed=false, pending=false;
  try {
    const saved=await getDraft(key);
    if(saved){restore(form,saved);status("Recovered your unfinished draft.");}
  } catch {status("Draft recovery is unavailable in this browser.");}
  async function save() {
    if(disposed)return;
    clearTimeout(timer);
    const snapshot=capture(form);
    pending=true;
    writing=writing.catch(()=>{}).then(()=>transaction("readwrite",store=>store.put(snapshot,key)));
    try {await writing;pending=false;status("Draft saved on this computer.");}
    catch(error){status("Draft could not be saved. Keep this form open.");throw error;}
  }
  const changed=()=>{pending=true;clearTimeout(timer);timer=setTimeout(()=>save().catch(()=>{}),350);};
  form.addEventListener("input",changed);form.addEventListener("change",changed);
  return {
    get pending(){return pending;},
    flush:save,
    async clear() {
      disposed=true;clearTimeout(timer);
      form.removeEventListener("input",changed);form.removeEventListener("change",changed);
      await writing.catch(()=>{});await deleteDraft(key);pending=false;
    },
    async close(){await save();disposed=true;form.removeEventListener("input",changed);form.removeEventListener("change",changed);}
  };
}
