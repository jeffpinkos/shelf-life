async function responseError(response) {
  let problem;
  try {problem=await response.json();}catch{problem={error:"The local app could not complete that request."};}
  const error=new Error(problem.error || "The request did not complete.");
  Object.assign(error,problem);error.status=response.status;throw error;
}
export async function api(path,{method="GET",data,body,signal}={}) {
  const headers={"X-Shelf-Life":"1"};
  if(data!==undefined)headers["Content-Type"]="application/json";
  if(body)headers["Content-Type"]="application/zip";
  const response=await fetch("/api/"+path,{method,headers,signal,
    body:body || (data===undefined?undefined:JSON.stringify(data))});
  if(!response.ok)return responseError(response);
  return response.json();
}
export async function downloadBackup() {
  const response=await fetch("/api/backup");
  if(!response.ok)return responseError(response);
  const url=URL.createObjectURL(await response.blob());
  const anchor=document.createElement("a");
  anchor.href=url;anchor.download="shelf-life-backup-"+new Date().toISOString().slice(0,10)+".zip";
  document.body.append(anchor);anchor.click();anchor.remove();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
