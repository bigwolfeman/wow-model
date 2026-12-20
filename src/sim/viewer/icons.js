"use strict";
/* Optional spell and class icons. The images are Blizzard's and never part of the repository: they live in
 * the local, gitignored icons/ folder (filled by tools/import_icons.py). /api/icons lists the names present
 * (asked once per page); a name without an image keeps the plain-text display. */
const Icons = (() => {
  let listed = null;              // Promise<Set<string>>: icon names present in icons/
  const url = {}, pending = {};   // name -> image URL once loaded; name -> Promise<URL | null>
  const imgs = {};                // name -> loaded HTMLImageElement, for canvas drawing
  const list = () => (listed = listed || fetch("/api/icons")
    .then((r) => (r.ok ? r.json() : []))
    .then((a) => new Set(Array.isArray(a) ? a : []), () => new Set()));
  const probe = (u) => new Promise((ok) => {
    const im = new Image();
    im.onload = () => ok(im);
    im.onerror = () => ok(null);
    im.src = u;
  });
  const resolve = (n) => (pending[n] = pending[n] || (async () => {
    for (const ext of ["jpg", "png", "webp"]) {   // the list has names only: find the file type once
      const u = `/icons/${encodeURIComponent(n)}.${ext}`;
      const im = await probe(u);
      if (im) { imgs[n] = im; return (url[n] = u); }
    }
    return null;
  })());
  /* Load the images for these names; resolves to true when at least one of them has an image. */
  async function want(names) {
    const have = await list();
    const got = await Promise.all([...new Set(names)].filter((n) => n && have.has(n)).map(resolve));
    return got.some(Boolean);
  }
  /* <img> markup for a loaded image, or "" so the caller's text stands alone. */
  const img = (name) => (name && url[name] ? `<img class="icon" src="${url[name]}" alt="" onerror="this.remove()">` : "");
  /* the loaded image for canvas drawing, or null (draw the text fallback) */
  const image = (name) => (name && imgs[name]) || null;
  /* Replays recorded before the header carried icon names: look them up in the ruleset data by
   * class + key and fill them into the header's units, spells and auras. */
  async function fillFromRuleset(h) {
    if (h.units.some((u) => "icon" in u)) return;
    const base = `/data/rules/${encodeURIComponent(h.ruleset || "wotlk335")}/`;
    const get = (f) => fetch(base + f).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
    const icon = {};
    for (const cf of (await get("ruleset.json")).classes) {
      const cd = await get(cf);
      icon[cd.key] = cd.icon;
      for (const s of cd.spells || []) icon[`s:${cd.key}:${s.key}`] = s.icon;
      for (const a of cd.auras || []) icon[`a:${cd.key}:${a.key}`] = a.icon;
    }
    for (const u of h.units) u.icon = icon[u.class_key] || "";
    for (const s of h.spells) s.icon = icon[`s:${s.class}:${s.key}`] || "";
    for (const a of h.auras) a.icon = icon[`a:${a.class}:${a.key}`] || "";
  }
  return { want, img, image, fillFromRuleset, any: () => Object.values(url).some(Boolean) };
})();
