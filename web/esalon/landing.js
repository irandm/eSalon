'use strict';
const labels={halls:'سالن',spaces:'فضا'};
const catalog=document.querySelector('#catalog'), result=document.querySelector('#results'), form=document.querySelector('#search'), q=document.querySelector('#query'), tabs=[...document.querySelectorAll('[data-filter]')], modal=document.querySelector('#detail');
let items=[], selection='all', activeQuery='', opener=null;
const norm=s=>String(s??'').toLocaleLowerCase('fa').replace(/[يى]/g,'ی').replace(/ك/g,'ک').replace(/[\u200c\u200f]/g,' ').replace(/\s+/g,' ').trim();
const tag=(name,value,cls)=>{const el=document.createElement(name);if(cls)el.className=cls;el.textContent=value;return el};
function details(it,btn){
  opener=btn;document.querySelector('#detail-title').textContent=it.title;document.querySelector('#detail-type').textContent=labels[it.category]+(it.sample?' · نمونه':'');document.querySelector('#detail-description').textContent=it.description;
  const pic=document.querySelector('#detail-image');pic.src=it.image;pic.alt=it.alt;
  document.querySelector('#detail-points').replaceChildren(...it.points.map(x=>tag('li',x)));modal.showModal();
}
function render(){
  const terms=norm(activeQuery).split(' ').filter(Boolean);
  const visible=items.filter(it=>(selection==='all'||it.category===selection)&&terms.every(w=>norm([it.title,it.description,...it.points,labels[it.category]].join(' ')).includes(w)));
  result.textContent=visible.length.toLocaleString('fa-IR')+' گزینه';
  catalog.replaceChildren(...visible.map(it=>{
    const button=tag('button','','card');button.type='button';button.setAttribute('aria-haspopup','dialog');button.addEventListener('click',()=>details(it,button));
    const pic=document.createElement('img');pic.src=it.image;pic.alt=it.alt;pic.loading='lazy';pic.width=320;pic.height=175;
    const body=document.createElement('div');body.append(tag('span',labels[it.category]+(it.sample?' · نمونه':''),'tag'), tag('h3',it.title), tag('p',it.description), tag('strong','جزئیات ↙'));button.append(pic,body);return button;
  }));
  if(!visible.length){const empty=tag('div','','empty');empty.append(tag('p','گزینه‌ای با این جست‌وجو پیدا نشد.'));const reset=tag('button','پاک کردن فیلترها','button');reset.type='button';reset.onclick=()=>setFilter('all',true);empty.append(reset);catalog.append(empty)}
}
function setFilter(kind,reset=false){selection=kind;if(reset){activeQuery='';q.value=''}tabs.forEach(t=>t.setAttribute('aria-pressed',String(t.dataset.filter===kind)));render()}
tabs.forEach(t=>t.addEventListener('click',()=>setFilter(t.dataset.filter)));
document.querySelectorAll('[data-nav]').forEach(x=>x.addEventListener('click',()=>setFilter(x.dataset.nav,true)));
form.addEventListener('submit',e=>{e.preventDefault();activeQuery=q.value.trim();setFilter('all');location.hash='discover';document.querySelector('#discovery').scrollIntoView({block:'start'});});
modal.addEventListener('close',()=>opener?.focus());
fetch('/esalon/catalog.json').then(r=>{if(!r.ok)throw Error('catalog');return r.json()}).then(data=>{items=data.filter(it=>labels[it.category]);document.querySelector('#catalog-note').hidden=!items.some(x=>x.sample);render()}).catch(()=>{catalog.replaceChildren(tag('p','فهرست الان در دسترس نیست. لطفاً صفحه را دوباره باز کنید.','empty'));result.textContent='فهرست در دسترس نیست.'});

