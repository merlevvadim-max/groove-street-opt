import express from "express";
import dotenv from "dotenv";
import path from "node:path";
import { fileURLToPath } from "node:url";
import fs from "node:fs/promises";

dotenv.config();
const app = express();
const root = path.dirname(fileURLToPath(import.meta.url));
const API = "https://api.moysklad.ru/api/remap/1.2";
app.use(express.static(path.join(root, "public")));

async function localCatalog() {
  const raw = await fs.readFile(path.join(root, "public", "catalog.json"), "utf8");
  return JSON.parse(raw);
}
async function moyskladCatalog() {
  const token = process.env.MOYSKLAD_TOKEN;
  if (!token || token.includes("PASTE_")) throw new Error("No API token");
  const rows = [];
  for (let offset=0; offset<10000; offset+=1000) {
    const url = `${API}/entity/assortment?limit=1000&offset=${offset}&filter=archived=false`;
    const resp = await fetch(url,{headers:{Authorization:`Bearer ${token}`,Accept:"application/json;charset=utf-8"}});
    if (!resp.ok) throw new Error(`MoySklad HTTP ${resp.status}`);
    const data = await resp.json();
    rows.push(...(data.rows||[]));
    if ((data.rows||[]).length<1000 || rows.length >= (data.meta?.size ?? Infinity)) break;
  }
  return rows.filter(p=>p.name && p.archived!==true && ["product","variant","bundle"].includes(p.meta?.type)).map(p=>({
    id:p.id, name:p.name, category:p.productFolder?.name || p.pathName?.split("/").filter(Boolean).at(-1) || "Без категории",
    article:p.article||"", code:p.code||"", barcode:"", description:p.description||"",
    price30k:null,price10k:null,price5k:null,unit:p.uom?.name||""
  }));
}
app.get("/api/health",(_req,res)=>res.json({ok:true,source:process.env.MOYSKLAD_TOKEN?"moysklad":"excel-fallback"}));
app.get("/api/products",async(req,res)=>{
  try {
    let rows;
    try { rows=process.env.MOYSKLAD_TOKEN ? await moyskladCatalog() : await localCatalog(); }
    catch(e) { console.error("Live catalog fallback:",e.message); rows=await localCatalog(); }
    const q=String(req.query.q||"").trim().toLocaleLowerCase("ru");
    const cat=String(req.query.category||"").trim();
    const filtered=rows.filter(p=>(!q || [p.name,p.article,p.code,p.barcode,p.category].join(" ").toLocaleLowerCase("ru").includes(q)) && (!cat || p.category===cat));
    res.json({rows:filtered,categories:[...new Set(rows.map(p=>p.category).filter(Boolean))].sort((a,b)=>a.localeCompare(b,"ru")),count:filtered.length});
  } catch(e) { res.status(500).json({error:"Не удалось загрузить каталог"}); }
});
app.get("*",(_req,res)=>res.sendFile(path.join(root,"public","index.html")));
if (process.env.VERCEL !== "1") {
  const port=process.env.PORT||3000;
  app.listen(port,()=>console.log(`GROOVE STREET OPT catalog on ${port}`));
}
export default app;
