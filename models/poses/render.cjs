// Draws the chat page's pose pictures (models/poses/README.md) with headless Chromium, in the
// Playwright image the gateway builds (binarystar/playwright), with no network: render.html and
// VNCCS's renderer are served from disk through page.route.
//
//   node render.cjs <VNCCS web folder> <pose libraries folder> <poses.json> <out folder>
//
// For each pose in poses.json it reads <pose libraries folder>/<repo>/<file> and writes
// <out>/<id>.png (1024x1024, what the pose transfer gets) and <out>/<id>.webp (192x192, for the
// picker) and <out>/json/<id>.json (the pose file, for the chat page's pose editor to start from),
// then <out>/index.json: the poses drawn, with their names, groups and NSFW marks, for the chat page,
// and <out>/studio/body.bin.gz: the body as solved for those pictures, for the pose editor.
const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const { chromium } = require(process.env.PLAYWRIGHT || "/opt/playwright/node_modules/playwright");

const [webDir, libDir, listFile, outDir] = process.argv.slice(2);
const ORIGIN = "http://render.localhost";
const TYPES = { ".js": "text/javascript", ".mjs": "text/javascript", ".html": "text/html",
                ".png": "image/png", ".json": "application/json", ".css": "text/css" };
const THUMB = 192;

(async () => {
  const list = JSON.parse(fs.readFileSync(listFile, "utf8"));
  const browser = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                                 "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1024, height: 1024 } });
  page.on("pageerror", e => console.error("render: page error:", e.message));
  await page.route(`${ORIGIN}/**`, route => {
    const rel = decodeURIComponent(new URL(route.request().url()).pathname);
    const file = rel === "/render.html" ? path.join(__dirname, "render.html")
      : rel.startsWith("/vnccs/") ? path.join(webDir, path.normalize(rel.slice(7)).replace(/^(\.\.[/\\])+/, ""))
      : null;
    if (!file || !fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({ status: 404, body: "" });
    route.fulfill({ status: 200, body: fs.readFileSync(file),
                    headers: { "content-type": TYPES[path.extname(file)] || "application/octet-stream" } });
  });
  await page.goto(`${ORIGIN}/render.html`);
  await page.waitForFunction(() => window.rendererLoaded === true, null, { timeout: 60000 });
  fs.mkdirSync(path.join(outDir, "json"), { recursive: true });

  const index = [];
  for (const p of list.poses) {
    if (!/^[a-z0-9][a-z0-9-]*$/.test(p.id)) { console.error(`render: bad id ${p.id}`); continue; }
    try {
      const pose = JSON.parse(fs.readFileSync(path.join(libDir, p.repo, p.file), "utf8"));
      const png = await page.evaluate(f => window.renderPose(f, "dummy"), pose);
      if (typeof png !== "string" || !png.startsWith("data:image/png;base64,")) throw new Error("no picture");
      const webp = await page.evaluate(([d, s]) => window.thumbnail(d, s), [png, THUMB]);
      fs.writeFileSync(path.join(outDir, `${p.id}.png`), Buffer.from(png.split(",")[1], "base64"));
      fs.writeFileSync(path.join(outDir, `${p.id}.webp`), Buffer.from(webp.split(",")[1], "base64"));
      fs.writeFileSync(path.join(outDir, "json", `${p.id}.json`), JSON.stringify(pose));   // for the pose editor
      index.push({ id: p.id, name: p.name, group: p.group, ...(p.nsfw ? { nsfw: true } : {}) });
    } catch (e) {
      console.error(`render: ${p.id}: ${e.message}`);
    }
  }
  // The solved body for the chat page's pose editor (render.html, bakeBody).
  let baked = false;
  try {
    const b64 = await page.evaluate(() => window.bakeBody());
    fs.mkdirSync(path.join(outDir, "studio"), { recursive: true });
    fs.writeFileSync(path.join(outDir, "studio", "body.bin.gz"), zlib.gzipSync(Buffer.from(b64, "base64"), { level: 9 }));
    baked = true;
  } catch (e) {
    console.error(`render: the editor's body: ${e.message}`);
  }
  await browser.close();
  fs.writeFileSync(path.join(outDir, "index.json"), JSON.stringify({ groups: list.groups, poses: index }) + "\n");
  console.log(`render: ${index.length} of ${list.poses.length} poses drawn`);
  process.exit(index.length && baked ? 0 : 1);
})();
