"use client";

import { useState } from "react";
import { Check, MailPlus, Shield, Trash2, UserRound, X } from "lucide-react";
import { dataError } from "@/lib/errors";
import { addOrganizationMember, changeMemberRole, removeOrganizationMember } from "@/lib/repository";
import { number } from "@/lib/format";
import type { Role, TeamMember } from "@/lib/types";

type Props = { organizationId: string; members: TeamMember[]; role: Role; onRefresh: () => Promise<void> };
const editableRoles: Array<{ value: Exclude<Role, "super_admin">; label: string }> = [
  { value: "venue_owner", label: "مالک سالن" },
  { value: "event_manager", label: "مدیر رویداد" },
  { value: "checkin_operator", label: "اپراتور ورود" },
  { value: "customer", label: "مشتری" },
];
function roleLabel(role: Role) { return editableRoles.find((item) => item.value === role)?.label ?? "مدیر کل"; }

export function TeamModule({ organizationId, members, role, onRefresh }: Props) {
  const canManage = role === "venue_owner" || role === "super_admin";
  const [email, setEmail] = useState("");
  const [newRole, setNewRole] = useState<Exclude<Role, "super_admin">>("customer");
  const [draftRoles, setDraftRoles] = useState<Record<string, Exclude<Role, "super_admin">>>({});
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function addMember() {
    setBusy("add"); setError(""); setSuccess("");
    try { await addOrganizationMember(organizationId, email, newRole); setEmail(""); setSuccess("عضو با موفقیت به سازمان اضافه شد."); await onRefresh(); }
    catch (e) { setError(dataError(e)); }
    finally { setBusy(undefined); }
  }
  async function saveRole(member: TeamMember) {
    const next = draftRoles[member.user_id] ?? member.role;
    if (next === member.role) return;
    setBusy(member.user_id); setError(""); setSuccess("");
    try { await changeMemberRole(organizationId, member.user_id, next); setSuccess("نقش عضو به‌روزرسانی شد."); await onRefresh(); }
    catch (e) { setError(dataError(e)); }
    finally { setBusy(undefined); }
  }
  async function removeMember(member: TeamMember) {
    if (!window.confirm(`عضو «${member.full_name || member.email}» از سازمان حذف شود؟`)) return;
    setBusy(member.user_id); setError(""); setSuccess("");
    try { await removeOrganizationMember(organizationId, member.user_id); setSuccess("عضو از سازمان حذف شد."); await onRefresh(); }
    catch (e) { setError(dataError(e)); }
    finally { setBusy(undefined); }
  }

  return <div className="feature-stack team-stack">
    {(error || success) && <div className={error ? "inline-error" : "inline-success"} role={error ? "alert" : "status"}><span>{error || success}</span><button type="button" onClick={() => { setError(""); setSuccess(""); }} aria-label="بستن پیام"><X size={16} /></button></div>}
    <section className="panel team-panel">
      <div className="panel-heading feature-heading"><div><h2>اعضای سازمان و نقش‌ها</h2><p>دسترسی هر عضو به سالن، رویداد، بلیت و حضور و غیاب از اینجا کنترل می‌شود.</p></div><span className="soft-count"><Shield size={14} /> {number(members.length)} عضو</span></div>
      {canManage && <div className="team-invite-row"><div><b>افزودن عضو موجود</b><small>کاربر باید قبلاً با همین ایمیل در ای‌سالن ثبت‌نام کرده باشد.</small></div><input type="email" dir="ltr" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" /><select value={newRole} onChange={(e) => setNewRole(e.target.value as Exclude<Role, "super_admin">)}>{editableRoles.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select><button type="button" className="primary" onClick={() => void addMember()} disabled={busy === "add" || !email.trim()}>{busy === "add" ? "در حال افزودن…" : <><MailPlus size={16} /> افزودن عضو</>}</button></div>}
      <div className="team-list">{members.map((member) => { const selected = draftRoles[member.user_id] ?? member.role; return <article className="team-row" key={member.user_id}><span className="team-avatar"><UserRound size={17} /></span><div className="team-identity"><b>{member.full_name || "کاربر بدون نام"}</b><small dir="ltr">{member.email || "ایمیل ثبت نشده"}</small></div><span className="team-current-role">{roleLabel(member.role)}</span>{canManage && <><select value={selected} onChange={(e) => setDraftRoles({ ...draftRoles, [member.user_id]: e.target.value as Exclude<Role, "super_admin"> })} disabled={busy === member.user_id}>{editableRoles.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select><button type="button" className="secondary compact" onClick={() => void saveRole(member)} disabled={busy === member.user_id || selected === member.role}><Check size={14} /> ذخیره</button><button type="button" className="icon-button danger-button" aria-label="حذف عضو" onClick={() => void removeMember(member)} disabled={busy === member.user_id}><Trash2 size={15} /></button></>}</article>; })}{!members.length && <div className="feature-empty"><UserRound size={30} /><p>هنوز عضوی برای این سازمان ثبت نشده است.</p></div>}</div>
    </section>
  </div>;
}
