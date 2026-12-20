/** The app's looks (`looks.css`): chosen in the status menu, kept per browser, set as `data-look` on <html>. */
export const LOOKS = [
  { id: "classic", name: "Classic", hint: "The look the engine has always had" },
  { id: "lantern", name: "Lantern", hint: "Dark and warm, for the table at night" },
  { id: "parchment", name: "Parchment", hint: "Ink on paper, like the drawn maps" },
  { id: "slate", name: "Slate", hint: "Dark and plain, with gold" },
  { id: "daylight", name: "Daylight", hint: "Light and plain, for reading and prep" },
] as const;
export type LookId = (typeof LOOKS)[number]["id"];

const KEY = "lwe-look";

export function currentLook(): LookId {
  let v: string | null = null;
  try { v = localStorage.getItem(KEY); } catch { /* private mode */ }
  return LOOKS.some((l) => l.id === v) ? (v as LookId) : "classic";
}

export function applyLook(id: LookId = currentLook()) {
  if (id === "classic") delete document.documentElement.dataset.look;
  else document.documentElement.dataset.look = id;
}

export function setLook(id: LookId) {
  try { localStorage.setItem(KEY, id); } catch { /* private mode: this visit only */ }
  applyLook(id);
}

/** A link into the tabletop that carries this look (`?look=`; its own pages keep it), so both apps look the same. */
export function withLook(url: string): string {
  return `${url}${url.includes("?") ? "&" : "?"}look=${currentLook()}`;
}
