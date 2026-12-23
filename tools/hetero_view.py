"""Standalone numerical viewer for the two rendered linear RGB arrays."""
import argparse
import base64
import json
from pathlib import Path
import numpy as np
from reference import read_pfm

parser = argparse.ArgumentParser()
parser.add_argument("--gpu", action="store_true")
gpu = parser.parse_args().gpu
root = Path("out/hetero")
data = {}
for label, name in [("雲", "cloud"), ("霧", "dense")]:
    img, a, b = [read_pfm(root/f"{name}-{s}.pfm") for s in (256, 6123, 7432)]
    if gpu:
        img = read_pfm(root/f"dxr-{name}-517-1.pfm")
    data[label] = [base64.b64encode(x.astype("<f4").tobytes()).decode() for x in (img, (a+b)/2)]
html = """<!doctype html><html lang=ja><meta charset=utf-8>
<title>不均質媒質の比較</title>
<style>body{background:#111921;color:#eef3f7;font:16px system-ui;max-width:1090px;margin:3em auto;padding:0 2%}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:1em}canvas{width:100%;image-rendering:pixelated}
p{color:#bccbd6}input{accent-color:#5ed9c0;vertical-align:middle}b{color:#5ed9c0}</style>
<h1>不均質媒質の比較</h1>
<p>左から CPU 256 spp、Mitsuba 3 の 1024 spp × 2 回平均、線形 RGB の絶対差。共通の表示ガンマ 2.2。差には両者の標本雑音が含まれます。</p>
<label>差の倍率 <input type=range min=1 max=20 value=4 id=gain> <b id=factor></b></label>
<main></main><script>
const data=DATASET, main=document.querySelector("main");
const gain=document.querySelector("#gain");
for(const [key,pair] of Object.entries(data)){
 const [a,b]=pair.map(s=>new Float32Array(Uint8Array.from(atob(s),c=>c.charCodeAt(0)).buffer));
 let heading=document.createElement("h2");heading.textContent=key;main.append(heading);
 let section=document.createElement("section");main.append(section);
 for(const [i,name] of ["CPU","Mitsuba 3","絶対差"].entries()){
  let cell=document.createElement("div"),c=document.createElement("canvas");
  c.width=c.height=64;cell.append(c,name);section.append(cell);
  function draw(){
   const ctx=c.getContext("2d"), pixels=ctx.createImageData(64,64);
   for(let j=0;j<a.length;j++){
    let v=i===0?a[j]:i===1?b[j]:Math.abs(a[j]-b[j])*gain.value;
    pixels.data[4*Math.floor(j/3)+j%3]=255*Math.pow(Math.max(0,v),1/2.2);
    pixels.data[4*Math.floor(j/3)+3]=255;
   }
   ctx.putImageData(pixels,0,0);document.querySelector("#factor").textContent=gain.value+"倍";
  }
  draw();if(i===2)gain.addEventListener("input",draw);
 }
}
</script></html>"""
if gpu:
    html = html.replace("CPU", "DXR")
(root/("gpu-comparison.html" if gpu else "comparison.html")).write_text(html.replace("DATASET", json.dumps(data)), encoding="utf8")
