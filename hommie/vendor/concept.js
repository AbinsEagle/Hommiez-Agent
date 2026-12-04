/* Concept viewer for Hommie's Canvas (needs three.min.js, OrbitControls.js and m3.css loaded first).
   Concept.mount({title, note, concepts:[{id, name, idea, params:[{k,label,min,max,step,v}], build:(THREE,P)=>Object3D, dims:(P)=>[[label,value]]}]})
   Units are millimetres. Z is up. The page gets: concept tabs, view buttons, live dimension lines, sliders, a dimension table, a scale figure, Approve. */
(function(){
const $=(t,c,h)=>{const e=document.createElement(t);if(c)e.className=c;if(h!=null)e.innerHTML=h;return e};
const CSS=`html,body{height:100%;margin:0;overflow:hidden}#app{height:100%;display:grid;grid-template-columns:minmax(0,1fr) 320px;grid-template-rows:auto minmax(0,1fr);gap:0;background:var(--bg)}
#top{grid-column:1/-1;padding:4px 16px 0}#top h1{margin:8px 0 0;font:500 20px/28px var(--font)}#top p{margin:0 0 4px;color:var(--onv)}
#stage{position:relative;margin:12px 0 16px 16px;border-radius:24px;background:var(--s0);overflow:hidden}#stage canvas{display:block;width:100%;height:100%}
#lines{position:absolute;inset:0;pointer-events:none;width:100%;height:100%}
#bar{position:absolute;left:12px;top:12px;display:flex;gap:8px;flex-wrap:wrap}
#side{margin:12px 16px 16px;overflow:auto;display:grid;gap:12px;align-content:start}
#idea{font-size:14px;color:var(--on)}
@media (max-width:760px){#app{grid-template-columns:1fr;grid-template-rows:auto 56% auto}#stage{margin:8px}#side{margin:0 8px 8px}}`;
function mount(cfg){
 const st=$("style",null,CSS);document.head.appendChild(st);
 document.title=cfg.title||"Concepts";
 const app=$("div");app.id="app";document.body.appendChild(app);
 const top=$("div");top.id="top";top.append($("h1",null,cfg.title||"Concepts"));if(cfg.note)top.append($("p",null,cfg.note));
 const tabs=$("div","tabs");tabs.setAttribute("role","tablist");top.append(tabs);app.append(top);
 const stage=$("div");stage.id="stage";const bar=$("div");bar.id="bar";stage.append(bar);
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.id="lines";stage.append(svg);app.append(stage);
 const side=$("div");side.id="side";app.append(side);
 const r=new THREE.WebGLRenderer({antialias:true,alpha:true});r.setPixelRatio(Math.min(2,devicePixelRatio||1));stage.insertBefore(r.domElement,bar);
 const sc=new THREE.Scene();const cam=new THREE.PerspectiveCamera(32,1,10,20000);cam.up.set(0,0,1);
 const oc=new THREE.OrbitControls(cam,r.domElement);oc.enableDamping=true;
 sc.add(new THREE.HemisphereLight(0xffffff,0x333333,1.0));const dl=new THREE.DirectionalLight(0xffffff,.8);dl.position.set(500,-700,900);sc.add(dl);
 const cs=getComputedStyle(document.documentElement),tok=k=>cs.getPropertyValue(k).trim(),dark=matchMedia("(prefers-color-scheme: dark)").matches;
 const grid=new THREE.GridHelper(2400,48,dark?0x555555:0xc9bdb3,dark?0x2c2c2e:0xe6ddd6);grid.rotation.x=Math.PI/2;sc.add(grid);
 let cur=0,P={},obj=null,box=new THREE.Box3(),fig=null,showFig=true,view="iso";
 const human=()=>{const g=new THREE.Group(),m=new THREE.MeshStandardMaterial({color:0x7a8590,roughness:.9,transparent:true,opacity:.55});
  const b=new THREE.Mesh(new THREE.CylinderGeometry(150,120,1450,20),m);b.rotation.x=Math.PI/2;b.position.z=725;g.add(b);
  const h=new THREE.Mesh(new THREE.SphereGeometry(105,20,16),m);h.position.z=1650;g.add(h);return g};
 function C(){return cfg.concepts[cur]}
 function rebuild(){if(obj){sc.remove(obj);obj.traverse(o=>{if(o.geometry)o.geometry.dispose()})}
  obj=C().build(THREE,P);sc.add(obj);box.setFromObject(obj);table();fit(false);}
 function fit(move){const s=box.getSize(new THREE.Vector3()),c=box.getCenter(new THREE.Vector3()),d=Math.max(s.x,s.y,s.z,400)*3.4;
  oc.target.set(c.x,c.y,c.z);if(fig){fig.position.set(box.max.x+450,0,0);fig.visible=showFig}
  if(!move)return;const v={iso:[1,-1.1,.8],front:[0,-1,0],side:[1,0,0],top:[0,0,1.001]}[view];
  const n=new THREE.Vector3(...v).normalize();cam.position.copy(c).addScaledVector(n,d*(view==="iso"?1:2.4));cam.fov=view==="iso"?32:12;cam.updateProjectionMatrix();oc.update()}
 function resize(){const w=stage.clientWidth,h=stage.clientHeight;r.setSize(w,h,false);cam.aspect=w/h;cam.updateProjectionMatrix()}
 // dimension lines, drawn from the model's own bounding box so they follow every slider
 function proj(v){const p=v.clone().project(cam);return[(p.x+1)/2*stage.clientWidth,(1-p.y)/2*stage.clientHeight]}
 function lines(){const mn=box.min,mx=box.max,o=12,out=[];
  const P_=tok("--p")||"#FFB784",B_=tok("--s0")||"#0F0F10";
  const seg=(a,b,t)=>{const[ax,ay]=proj(a),[bx,by]=proj(b);out.push(`<line x1="${ax}" y1="${ay}" x2="${bx}" y2="${by}" stroke="${P_}" stroke-width="1.5"/><circle cx="${ax}" cy="${ay}" r="2.5" fill="${P_}"/><circle cx="${bx}" cy="${by}" r="2.5" fill="${P_}"/><text x="${(ax+bx)/2+6}" y="${(ay+by)/2-6}" fill="${P_}" font-size="12" font-weight="500" font-family="Google Sans,Roboto,system-ui" style="paint-order:stroke;stroke:${B_};stroke-width:4px">${t}</text>`)};
  const V=THREE.Vector3;seg(new V(mn.x,mn.y-o,mn.z),new V(mx.x,mn.y-o,mn.z),Math.round(mx.x-mn.x)+" mm");
  seg(new V(mx.x+o,mn.y,mn.z),new V(mx.x+o,mx.y,mn.z),Math.round(mx.y-mn.y)+" mm");
  seg(new V(mn.x-o,mn.y-o,mn.z),new V(mn.x-o,mn.y-o,mx.z),Math.round(mx.z-mn.z)+" mm");svg.innerHTML=out.join("")}
 function loop(){requestAnimationFrame(loop);oc.update();r.render(sc,cam);lines()}
 // side panel
 const idea=$("div","card");idea.id="idea";const spec=$("div","card");const adj=$("div","card");const ok=$("button","btn filled state");
 ok.innerHTML='<svg viewBox="0 0 24 24"><path d="M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z"/></svg>Approve this concept';
 side.append(idea,spec,adj,ok);
 function table(){const rows=(C().dims?C().dims(P):[]).map(([k,v])=>`<tr><td class="muted">${k}</td><td>${v}</td></tr>`).join("");spec.innerHTML=`<h3>Dimensions</h3><table class="kv">${rows}</table>`}
 function sliders(){adj.innerHTML="<h3>Adjust</h3>";(C().params||[]).forEach(p=>{const w=$("div","sl"),l=$("label",null,`<span>${p.label}</span><b></b>`),i=$("input");i.type="range";i.min=p.min;i.max=p.max;i.step=p.step||1;i.value=P[p.k];
   const set=()=>{P[p.k]=+i.value;l.lastChild.textContent=P[p.k]+" mm";i.style.setProperty("--f",(i.value-p.min)/(p.max-p.min)*100+"%")};set();
   i.oninput=()=>{set();rebuild()};w.append(l,i);adj.append(w)})}
 function pick(n){cur=n;P={};(C().params||[]).forEach(p=>P[p.k]=p.v);
  [...tabs.children].forEach((b,i)=>b.setAttribute("aria-selected",i===n));idea.innerHTML=`<h3>The idea</h3>${C().idea||""}`;sliders();rebuild();fit(true)}
 cfg.concepts.forEach((c,i)=>{const b=$("button","state",c.name);b.setAttribute("role","tab");b.onclick=()=>pick(i);tabs.append(b)});
 // view controls
 const seg=$("div","seg");[["iso","3D"],["front","Front"],["side","Side"],["top","Top"]].forEach(([k,t])=>{const b=$("button","state",t);b.setAttribute("aria-pressed",k===view);b.onclick=()=>{view=k;[...seg.children].forEach(x=>x.setAttribute("aria-pressed",x===b));fit(true)};seg.append(b)});
 const chip=$("button","chip","Scale figure");chip.setAttribute("aria-pressed",true);chip.onclick=()=>{showFig=!showFig;chip.setAttribute("aria-pressed",showFig);if(fig)fig.visible=showFig};
 bar.append(seg,chip);fig=human();sc.add(fig);
 ok.onclick=()=>{ok.disabled=true;parent.postMessage({hommie:"approve",title:cfg.title,concept:C().name,params:P,dims:C().dims?C().dims(P):[]},"*");ok.innerHTML="Sent to Hommie"};
 addEventListener("resize",()=>{resize();fit(false)});new ResizeObserver(resize).observe(stage);resize();pick(0);loop()}
window.Concept={mount:cfg=>document.body?mount(cfg):addEventListener("DOMContentLoaded",()=>mount(cfg))};
})();
