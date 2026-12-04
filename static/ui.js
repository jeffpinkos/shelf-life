export const MEDIA = {book: "Book", comic: "Comic", film: "Film", tv: "TV", music: "Music", video_game: "Video game", tabletop_game: "Tabletop game"};
export const STATUS = {not_started: "Not started", in_progress: "In progress", completed: "Finished", abandoned: "Abandoned"};
export const UNITS = {pages: "pages", episodes: "episodes", tracks: "tracks", chapters: "chapters", levels: "levels", sessions: "sessions", percent: "%", other: "other units"};
export const today = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "value") continue;
    if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "class") node.className = value;
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false) node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  if (attrs && "value" in attrs) node.value = attrs.value ?? "";
  return node;
}
export const link = (label, href, attrs = {}) => el("a", {href, ...attrs}, label);
export function button(label, action, kind = "secondary", attrs = {}) {
  return el("button", {type: "button", class: "button " + kind, ...attrs, onClick: event => {
    try { Promise.resolve(action(event)).catch(error => notice(error.message, true)); }
    catch (error) { notice(error.message, true); }
  }}, label);
}
export function notice(message,error=false,action=null) {
  const node=document.querySelector("#notice");
  node.replaceChildren(el("span",{},message));
  if(action)node.append(button(action.label,async()=>{await action.run();node.hidden=true;},"notice-action"));
  node.className="notice"+(error?" error-notice":"");node.hidden=false;
  clearTimeout(notice.timer);
  notice.timer=setTimeout(()=>{node.hidden=true;},action?20000:error?9000:4500);
}
export const timeLabel=value=>new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"short"}).format(new Date(value));
export const sizeLabel=value=>value<1048576?(value/1024).toFixed(0)+" KB":(value/1048576).toFixed(1)+" MB";
export function pages(data,onPage) {
  if(data.pages<=1)return null;
  return el("nav",{class:"pagination","aria-label":"Result pages"},
    button("Previous",()=>onPage(data.page-1),"secondary",{disabled:data.page<=1}),
    el("span",{},"Page "+data.page+" of "+data.pages),
    button("Next",()=>onPage(data.page+1),"secondary",{disabled:data.page>=data.pages}));
}
export const dateLabel = value => value ? new Intl.DateTimeFormat(undefined, {year: "numeric", month: "long", day: "numeric"}).format(new Date(value + "T12:00:00")) : "Date not recorded";
export function field(label, control, hint) {
  const id = control.id || "field-" + crypto.randomUUID();
  control.id = id;
  const children = [el("label", {for: id}, label), control];
  if (hint) {
    const hintId = id + "-hint";
    children.push(el("small", {id: hintId, class: "hint"}, hint));
    control.setAttribute("aria-describedby", hintId);
  }
  return el("div", {class: "field"}, children);
}
export const input = (name, value = "", attrs = {}) => el("input", {name, value, type: "text", ...attrs});
export const textarea = (name, value = "", attrs = {}) => el("textarea", {name, rows: 3, maxlength: 20000, ...attrs}, value);
export function select(name, choices, value, attrs = {}) {
  return el("select", {name, value, ...attrs}, Object.entries(choices).map(([key, label]) => el("option", {value: key}, label)));
}
export function icon(type = "book") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [key, value] of Object.entries({viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.65", "stroke-linecap": "round", "stroke-linejoin": "round", class: "media-icon", "aria-hidden": "true"})) svg.setAttribute(key, value);
  const paths = {
    book: ["M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1Z", "M12 5v15"],
    comic: ["M4 3h16v18H4z", "M8 7h8M8 11h8M8 15h5"],
    film: ["M3 4h18v16H3z", "M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"],
    tv: ["M3 6h18v14H3z", "m8 2 4 4 4-4"],
    music: ["M9 17V5l11-2v12", "M9 5v4l11-2", "M9 17c0 2-5 3-5 0s5-3 5 0ZM20 15c0 2-5 3-5 0s5-3 5 0Z"],
    video_game: ["M7 7h10c3 0 5 12 3 13-2 1-4-4-5-4H9c-1 0-3 5-5 4-2-1 0-13 3-13Z", "M6 11h5M8.5 8.5v5M16 11h.01M18 13h.01"],
    tabletop_game: ["m12 2 10 6v9l-10 5-10-5V8Z", "m2 8 10 5 10-5M12 13v9M7 5l10 5"]
  };
  for (const d of paths[type] || paths.book) {const path = document.createElementNS(ns, "path"); path.setAttribute("d", d); svg.append(path);}
  return svg;
}
export const photosFor = (data, kind, id) => data.photos.filter(photo => photo.owner_type === kind && photo.owner_id === id);
export function gallery(data, kind, id) {
  const photos = photosFor(data, kind, id);
  if (!photos.length) return null;
  return el("div", {class: "photo-gallery"}, photos.map(photo => link(el("img", {src: "/photos/" + photo.id, alt: "Saved " + kind + " photo", loading: "lazy"}), "/photos/" + photo.id, {target: "_blank", rel: "noopener"})));
}
export const sessionsFor = (data, id) => data.sessions.filter(session => session.item_id === id);
export function sessionSummary(session) {
  const parts = [];
  if (session.amount !== null) parts.push(session.amount + " " + UNITS[session.unit]);
  if (session.minutes !== null) parts.push(session.minutes + " min");
  if (session.position) parts.push("Stopped at " + session.position);
  return parts.join(" · ") || "Session recorded";
}
