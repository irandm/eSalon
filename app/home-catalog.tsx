"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { z } from "zod";
import { Building2, CalendarDays, ArrowLeft } from "lucide-react";
import { supabase } from "@/lib/supabase";
import { date, number } from "@/lib/format";
import s from "./landing.module.css";

const entry = z.object({
  id: z.string().uuid(),
  kind: z.enum(["venue","event"]),
  title: z.string(),
  address: z.string().nullish(),
  capacity: z.number().int().nonnegative().nullish(),
  starts_at: z.string().nullish(),
  images: z.array(z.string()).nullish()
});
const schema = z.object({items:z.array(entry).max(24)});
type Item = z.infer<typeof entry>;
function publicImage(images?: string[] | null) {
  return (images ?? []).find(value => {
    try { const u = new URL(value); return u.protocol === "https:" && !u.username && !u.password; } catch { return false; }
  });
}
export function HomeCatalog({kind,id,title,description}:{kind:"venue"|"event";id:string;title:string;description:string}) {
  const [state,setState]=useState<{status:"loading"|"ready"|"error";items:Item[]}>({status:"loading",items:[]});
  useEffect(()=>{
    const client=supabase;
    if(!client){setState({status:"error",items:[]});return;}
    const ctl=new AbortController();
    async function load(){
      try{
        const {data,error}=await client!.rpc("public_catalog",{p_kind:kind,p_search:"",p_offset:0}).abortSignal(ctl.signal);
        if(ctl.signal.aborted)return;
        if(error)throw error;
        const items=schema.parse(data).items.filter(item=>item.kind===kind).slice(0,3);
        setState({status:"ready",items});
      }catch{if(!ctl.signal.aborted)setState({status:"error",items:[]});}
    }
    void load();
    return ()=>ctl.abort();
  },[kind]);
  const Icon=kind==="venue"?Building2:CalendarDays;
  const href=kind==="venue"?"/discover/?kind=venue":"/discover/?kind=event";
  return <section className={s.newSection} id={id} aria-labelledby={id+"-title"}>
    <div className={s.newSectionHead}><div><p className={s.newKicker}>فهرست ای‌سالن</p><h2 id={id+"-title"}>{title}</h2><p>{description}</p></div><Link className={s.outline} href={href}>مشاهدهٔ همه <ArrowLeft size={16}/></Link></div>
    {state.status==="loading" ? <p role="status" className={s.catalogState}>در حال دریافت فهرست…</p> : state.status==="error" ? <p role="status" className={s.catalogState}>پیش‌نمایش فهرست در دسترس نیست. <Link href={href}>باز کردن فهرست کامل ↙</Link></p> : state.items.length===0 ? <p role="status" className={s.catalogState}>فعلاً مورد منتشرشده‌ای در این بخش نیست.</p> :
    <ul className={s.newCards}>{state.items.map(item=>{
      const image=publicImage(item.images);
      return <li key={item.id}><Link href={`/listing/?kind=${kind}&id=${item.id}`}><div className={s.newCover}><Icon size={34} aria-hidden="true"/>{image ? <img src={image} alt="" loading="lazy" referrerPolicy="no-referrer" onError={e=>{e.currentTarget.hidden=true;}}/>:null}</div><div className={s.newCardBody}><h3>{item.title}</h3>{item.address&&<p>{item.address}</p>}{item.capacity!=null&&kind==="venue"&&<p>ظرفیت: {number(item.capacity)} نفر</p>}{item.starts_at&&Number.isFinite(Date.parse(item.starts_at))&&kind==="event"&&<p><time dateTime={item.starts_at}>{date(item.starts_at,{month:"long",day:"numeric",hour:"2-digit",minute:"2-digit"})}</time></p>}<strong>دیدن جزئیات ↙</strong></div></Link></li>;
    })}</ul>}
  </section>;
}
