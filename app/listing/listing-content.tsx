"use client";

import {
  ArrowLeft,
  Building2,
  CalendarDays,
  Link2,
  MapPin,
  Ticket,
  UsersRound,
} from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { z } from "zod";
import { date, number } from "@/lib/format";
import { supabase } from "@/lib/supabase";
import { VenueSchedule } from "./venue-schedule";
import { VenueLayout } from "./venue-layout";
import styles from "./listing.module.css";

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const listingKind = z.enum(["venue", "event"]);
const ticketKind = z.enum(["free", "paid", "vip"]);
const nullableText = z.string().nullish();
const count = z.number().int().nonnegative();
const listingSchema = z.object({
  id: z.string().regex(uuid),
  kind: listingKind,
  title: z.string().min(1),
  description: nullableText,
  address: nullableText,
  capacity: count.nullish(),
  images: z.array(z.string()).nullish(),
  facilities: z.array(z.string()).nullish(),
  price: count.nullish(),
  starts_at: nullableText,
  ends_at: nullableText,
  venue_name: nullableText,
  ticket_types: z
    .array(
      z.object({
        name: z.string(),
        kind: ticketKind,
        price: count,
        capacity: count,
      }),
    )
    .nullish(),
});

type Kind = z.infer<typeof listingKind>;
type Listing = z.infer<typeof listingSchema>;
type State =
  | { status: "loading" | "missing" | "error" }
  | { status: "ready"; listing: Listing };

const ticketLabels: Record<z.infer<typeof ticketKind>, string> = {
  free: "رایگان",
  paid: "پولی",
  vip: "ویژه",
};

const dateOptions: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
};

function formatTime(value: string | null | undefined) {
  return value && Number.isFinite(Date.parse(value))
    ? date(value, dateOptions)
    : null;
}

function safeImages(values: string[] | null | undefined) {
  return [
    ...new Set(
      values?.flatMap((value) => {
        try {
          const url = new URL(value);
          return url.protocol === "https:" && !url.username && !url.password
            ? [url.href]
            : [];
        } catch {
          return [];
        }
      }) ?? [],
    ),
  ];
}

export function ListingLoading() {
  return (
    <div className={styles.state} role="status">
      <span className={styles.loader} aria-hidden="true" />
      <p>در حال دریافت جزئیات…</p>
    </div>
  );
}

function ListingMissing() {
  return (
    <section className={styles.state}>
      <h1>صفحه در دسترس نیست</h1>
      <p>
        پیوند را بررسی کنید یا از پنل مشتری سالن‌ها و رویدادهای موجود را ببینید.
      </p>
      <Link className={styles.secondary} href="/customer/">
        رفتن به پنل مشتری
      </Link>
    </section>
  );
}

function ListingDetails({ listing }: { listing: Listing }) {
  const [shareStatus, setShareStatus] = useState("");
  useEffect(() => {
    const previous = document.title;
    document.title = `${listing.title} | ای‌سالن`;
    return () => {
      document.title = previous;
    };
  }, [listing.title]);

  async function copyListingLink() {
    try {
      const url = new URL("/listing/", window.location.origin);
      url.search = new URLSearchParams({
        kind: listing.kind,
        id: listing.id,
      }).toString();
      await navigator.clipboard.writeText(url.href);
      setShareStatus("لینک صفحه کپی شد.");
    } catch {
      setShareStatus(
        "برای اشتراک‌گذاری، نشانی این صفحه را از نوار مرورگر کپی کنید.",
      );
    }
  }

  const isEvent = listing.kind === "event";
  const images = safeImages(listing.images);
  const facilities = [
    ...new Set(
      listing.facilities?.map((item) => item.trim()).filter(Boolean) ?? [],
    ),
  ];
  const description = listing.description?.trim();
  const start = formatTime(listing.starts_at);
  const end = formatTime(listing.ends_at);
  const location = isEvent
    ? listing.venue_name?.trim()
    : listing.address?.trim();
  const canBook =
    !isEvent ||
    (!!listing.starts_at && Date.parse(listing.starts_at) > Date.now());
  const availableTickets = (listing.ticket_types ?? []).length > 0;
  const showCta = canBook && (!isEvent || availableTickets);
  const Icon = isEvent ? CalendarDays : Building2;

  return (
    <>
      <section className={styles.hero} aria-labelledby="listing-title">
        <div className={styles.heroText}>
          <p className={styles.kicker}>
            <Icon size={17} aria-hidden="true" />{" "}
            {isEvent ? "رویداد" : "سالن قابل رزرو"}
          </p>
          <h1 id="listing-title">{listing.title}</h1>
          {location && (
            <p className={styles.location}>
              <MapPin size={18} aria-hidden="true" /> {location}
            </p>
          )}
          {isEvent && listing.address?.trim() && (
            <p className={styles.address}>{listing.address}</p>
          )}
          {description && <p className={styles.description}>{description}</p>}
          {showCta ? (
            <Link
              className={styles.primary}
              href={`/customer/?${listing.kind}=${listing.id}`}
            >
              {isEvent ? "مشاهده و انتخاب بلیت" : "انتخاب زمان و رزرو"}{" "}
              <ArrowLeft size={18} aria-hidden="true" />
            </Link>
          ) : (
            isEvent && (
              <p className={styles.notice}>
                {!canBook
                  ? "مهلت تهیهٔ بلیت این رویداد به پایان رسیده است."
                  : "هنوز نوع بلیتی برای این رویداد اعلام نشده است."}
              </p>
            )
          )}
          <div className={styles.share}>
            <button
              type="button"
              className={styles.secondary}
              onClick={() => void copyListingLink()}
            >
              <Link2 size={17} aria-hidden="true" /> کپی لینک صفحه
            </button>
            <span role="status">{shareStatus}</span>
          </div>
        </div>
        <div className={styles.cover}>
          <Icon size={74} strokeWidth={1.1} aria-hidden="true" />
          {images[0] && (
            <img
              src={images[0]}
              alt={`تصویر ${listing.title}`}
              referrerPolicy="no-referrer"
              onError={(event) => {
                event.currentTarget.hidden = true;
              }}
            />
          )}
        </div>
      </section>

      <dl className={styles.facts} aria-label="اطلاعات اصلی">
        {listing.capacity != null && (
          <div>
            <dt>
              <UsersRound size={18} aria-hidden="true" /> ظرفیت
            </dt>
            <dd>{number(listing.capacity)} نفر</dd>
          </div>
        )}
        {!isEvent && listing.price != null && (
          <div>
            <dt>
              <Ticket size={18} aria-hidden="true" /> قیمت پایه
            </dt>
            <dd>{number(listing.price)} تومان</dd>
          </div>
        )}
        {isEvent && start && (
          <div>
            <dt>
              <CalendarDays size={18} aria-hidden="true" /> شروع رویداد
            </dt>
            <dd>
              <time dateTime={listing.starts_at ?? undefined}>{start}</time>
            </dd>
          </div>
        )}
        {isEvent && end && (
          <div>
            <dt>
              <CalendarDays size={18} aria-hidden="true" /> پایان رویداد
            </dt>
            <dd>
              <time dateTime={listing.ends_at ?? undefined}>{end}</time>
            </dd>
          </div>
        )}
      </dl>

      {facilities.length > 0 && (
        <section className={styles.section} aria-labelledby="facilities-title">
          <h2 id="facilities-title">امکانات سالن</h2>
          <ul className={styles.facilities}>
            {facilities.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      )}

      {isEvent && availableTickets && (
        <section
          className={styles.section}
          aria-labelledby="ticket-types-title"
        >
          <h2 id="ticket-types-title">انواع بلیت</h2>
          <ul className={styles.tickets}>
            {listing.ticket_types?.map((ticket, index) => (
              <li key={`${ticket.name}-${index}`}>
                <span>{ticketLabels[ticket.kind]}</span>
                <strong>{ticket.name}</strong>
                <p>
                  {ticket.price === 0
                    ? "رایگان"
                    : `${number(ticket.price)} تومان`}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {!isEvent && (
        <>
          <VenueLayout
            capacity={listing.capacity}
            venueName={listing.title}
          />
          <VenueSchedule venueId={listing.id} />
        </>
      )}

      {images.length > 1 && (
        <section className={styles.section} aria-labelledby="gallery-title">
          <h2 id="gallery-title">تصاویر بیشتر</h2>
          <div className={styles.gallery}>
            {images.slice(1).map((image, index) => (
              <img
                key={image}
                src={image}
                alt={`تصویر ${number(index + 2)} از ${listing.title}`}
                loading="lazy"
                referrerPolicy="no-referrer"
              />
            ))}
          </div>
        </section>
      )}
    </>
  );
}

function ListingRequest({ kind, id }: { kind: Kind; id: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const client = supabase;
    if (!client) {
      setState({ status: "error" });
      return;
    }

    async function load() {
      try {
        const { data, error } = await client!
          .rpc("public_listing", { p_kind: kind, p_id: id })
          .abortSignal(controller.signal);
        if (controller.signal.aborted) return;
        if (error) throw error;
        if (data === null) {
          setState({ status: "missing" });
          return;
        }
        const listing = listingSchema.parse(data);
        if (
          listing.kind !== kind ||
          listing.id.toLowerCase() !== id.toLowerCase()
        ) {
          throw new Error("Unexpected listing identity");
        }
        setState({ status: "ready", listing });
      } catch {
        if (!controller.signal.aborted) setState({ status: "error" });
      }
    }

    void load();
    return () => controller.abort();
  }, [kind, id, attempt]);

  if (state.status === "ready")
    return <ListingDetails listing={state.listing} />;
  if (state.status === "missing") return <ListingMissing />;
  if (state.status === "error") {
    return (
      <section className={styles.state}>
        <h1>دریافت جزئیات ممکن نشد</h1>
        <p role="alert">در دریافت اطلاعات از ای‌سالن مشکلی پیش آمد.</p>
        <button
          className={styles.secondary}
          type="button"
          onClick={() => {
            setState({ status: "loading" });
            setAttempt((value) => value + 1);
          }}
        >
          تلاش دوباره
        </button>
      </section>
    );
  }
  return <ListingLoading />;
}

export function ListingContent() {
  const search = useSearchParams();
  const kind = listingKind.safeParse(search.get("kind"));
  const id = search.get("id");
  if (
    search.getAll("kind").length !== 1 ||
    search.getAll("id").length !== 1 ||
    !kind.success ||
    !id ||
    !uuid.test(id)
  )
    return <ListingMissing />;
  return <ListingRequest key={`${kind.data}:${id}`} kind={kind.data} id={id} />;
}
