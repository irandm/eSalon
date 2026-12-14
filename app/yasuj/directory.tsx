"use client";
import {useState} from "react";
import Link from "next/link";
import Image from "next/image";
import {Building2,MapPin,ArrowUpLeft} from "lucide-react";
import {localVenues,featuredVenueIds,statusLabel,type LocalVenue} from "@/lib/yasuj-directory";
import d from "./yasuj.module.css";
function normalize(value:string){return value.toLowerCase().replace(/ي/g,"ی").replace(/ك/g,"ک").replace(/\u200c/g," ").replace(/\s+/g," ").trim();}
function VenueCard({v}:{v:LocalVenue}){return <li><article className={d.card}>
<div className={d.image}>{v.illustration?<Image src={v.illustration} alt="تصویر مفهومی دسته سالن؛ نه عکس واقعی این مجموعه" fill sizes="(max-width: 600px) 100vw, 33vw"/>:<div className={d.placeholder}><Building2 size={38} aria-hidden="true"/><strong>{v.category}</strong></div>}<span>{v.illustration?"تصویر مفهومی، نه عکس سالن":"عکس تأییدشده موجود نیست"}</span></div>
<div className={d.body}><b className={d.tag}>{v.category}</b><h3>{v.title}</h3><p className={d.address}><MapPin size={16} aria-hidden="true"/>{v.address}</p><p className={d.status}>{statusLabel[v.status]}</p><p>ظرفیت و قیمت: نیازمند استعلام</p><div className={d.links}><a href={v.source} target="_blank" rel="noopener noreferrer">منبع <ArrowUpLeft size={14}/></a>{v.map&&<a href={v.map} target="_blank" rel="noopener noreferrer">نقشه</a>}{v.gallery&&<a href={v.gallery} target="_blank" rel="noopener noreferrer">تصاویر در منبع</a>}</div></div></article></li>}
export function YasujDirectory({featured=false}:{featured?:boolean}){
const [query,setQuery]=useState("");const [category,setCategory]=useState("همه");
const categories=["همه",...Array.from(new Set(localVenues.map(v=>v.category)))];
const items=featured?featuredVenueIds.map(id=>localVenues.find(v=>v.id===id)).filter((v):v is LocalVenue=>!!v):localVenues.filter(v=>(category==="همه"||v.category===category)&&normalize([v.title,v.category,v.address].join(" ")).includes(normalize(query)));
return <section className={d.wrap} id="yasuj-directory" aria-labelledby="yasuj-directory-title"><p className={d.kicker}>راهنمای محلی / یاسوج و اطراف</p><h2 className={d.title} id="yasuj-directory-title">فضاهای واقعی یاسوج.</h2><p className={d.lead}>{localVenues.length.toLocaleString("fa-IR")} مکان معرفی‌شده از منابع عمومی؛ معرفی این فضاها به معنی همکاری یا رزرو فعال نیست.</p><p className={d.notice}>قیمت، ظرفیت، فعالیت فعلی و امکان اجاره باید از مجموعه استعلام شود. آخرین بررسی منابع: ۲۴ آذر ۱۴۰۵. تصاویر مفهومی به‌وضوح مشخص شده‌اند.</p>
{!featured&&<div className={d.filters}><label>جست‌وجوی نام یا محله<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="مثلاً بلوط یا بنسنجان"/></label><div className={d.chips} aria-label="دسته‌بندی">{categories.map(c=><button type="button" key={c} aria-pressed={category===c} onClick={()=>setCategory(c)}>{c} <small>{(c==="همه"?localVenues.length:localVenues.filter(v=>v.category===c).length).toLocaleString("fa-IR")}</small></button>)}</div><p role="status">{items.length.toLocaleString("fa-IR")} نتیجه</p></div>}
{items.length?<ul className={d.grid}>{items.map(v=><VenueCard key={v.id} v={v}/>)}</ul>:<p className={d.notice}>نتیجه‌ای پیدا نشد.</p>}{featured&&<Link className={d.all} href="/yasuj/">مشاهده همه فضاهای یاسوج ↙</Link>}</section>
}
