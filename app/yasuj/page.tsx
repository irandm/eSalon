import type {Metadata} from "next";
import Link from "next/link";
import {Building2} from "lucide-react";
import {YasujDirectory} from "./directory";
import s from "../landing.module.css";
export const metadata:Metadata={title:"راهنمای سالن‌های یاسوج | ایسالن",description:"فهرست منابع عمومی سالن‌ها و فضاهای رویداد یاسوج؛ بدون رزرو مستقیم."};
export default function YasujVenues(){return <main className={s.page} dir="rtl"><header className={s.header}><Link className={s.brand} href="/"><span className={s.brandIcon}><Building2 size={22}/></span>ایسالن</Link><nav><Link href="/discover/?kind=venue">فهرست رزرو</Link><Link href="/discover/?kind=event">رویدادها</Link></nav><Link className={s.login} href="/login/">ورود</Link></header><YasujDirectory/><footer className={s.footer}><Link href="/">بازگشت به صفحه اصلی ↙</Link></footer></main>}
