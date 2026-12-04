"use client";

import {
  ArrowLeft,
  ArrowRight,
  Building2,
  CalendarDays,
  MapPin,
  Search,
  UsersRound,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { z } from "zod";
import { date, number } from "@/lib/format";
import { supabase } from "@/lib/supabase";
import styles from "./discover.module.css";

const pageSize = 24;
const maxPage = 1_000_000;
const maxCapacity = 100_000;
const maxPrice = 1_000_000_000_000;
const maxSearchLength = 120;
const kind = z.enum(["venue", "event"]);
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const catalog = z.object({
  items: z
    .array(
      z.object({
        id: z.string().regex(uuid),
        kind,
        title: z.string(),
        address: z.string().nullish(),
        capacity: z.number().int().nonnegative().nullish(),
        price: z.number().int().nonnegative().nullish(),
        images: z.array(z.string()).nullish(),
        starts_at: z.string().nullish(),
      }),
    )
    .max(pageSize),
  has_more: z.boolean(),
});

type Kind = z.infer<typeof kind>;
type Catalog = z.infer<typeof catalog>;
type Item = Catalog["items"][number];
type Filters = {
  kind: Kind;
  search: string;
  capacity: number | null;
  price: number | null;
  day: string | null;
  page: number;
};
type State =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; data: Catalog };

function wholeNumber(value: string | null, maximum: number) {
  const normalized = (value ?? "")
    .trim()
    .replace(/[۰-۹]/g, (digit) => String(digit.charCodeAt(0) - 1776))
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 1632))
    .replace(/[,٬]/g, "");
  if (!/^\d+$/.test(normalized)) return null;
  const parsed = Number(normalized);
  return Number.isSafeInteger(parsed) && parsed <= maximum ? parsed : null;
}

function calendarDay(value: string | null) {
  if (!value || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) &&
    new Date(timestamp).toISOString().slice(0, 10) === value
    ? value
    : null;
}

function discoverUrl(filters: Filters) {
  const query = new URLSearchParams({ kind: filters.kind });
  if (filters.search) query.set("q", filters.search);
  if (filters.capacity != null) query.set("capacity", String(filters.capacity));
  if (filters.price != null) query.set("price", String(filters.price));
  if (filters.kind === "event" && filters.day) query.set("day", filters.day);
  if (filters.page > 1) query.set("page", String(filters.page));
  return `/discover/?${query}`;
}

function firstSafeImage(images: string[] | null | undefined) {
  for (const value of images ?? []) {
    try {
      const url = new URL(value);
      if (url.protocol === "https:" && !url.username && !url.password)
        return url.href;
    } catch {
      // Some listings have no usable image. The category illustration remains visible.
    }
  }
  return null;
}

function CatalogCard({ item }: { item: Item }) {
  const isEvent = item.kind === "event";
  const photo = firstSafeImage(item.images);
  const Icon = isEvent ? CalendarDays : Building2;
  const startsAt = item.starts_at;
  const startDate =
    startsAt && Number.isFinite(Date.parse(startsAt))
      ? date(startsAt, {
          month: "long",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        })
      : null;
  const priceLabel =
    item.price == null
      ? "قیمت اعلام نشده"
      : isEvent && item.price === 0
        ? "بلیت رایگان"
        : `${isEvent ? "از " : ""}${number(item.price)} تومان`;

  return (
    <li>
      <Link
        className={styles.card}
        href={`/listing/?kind=${item.kind}&id=${item.id}`}
      >
        <div className={styles.cover}>
          <Icon size={40} strokeWidth={1.2} aria-hidden="true" />
          {photo && (
            <img
              src={photo}
              alt=""
              loading="lazy"
              referrerPolicy="no-referrer"
              onError={(event) => {
                event.currentTarget.hidden = true;
              }}
            />
          )}
        </div>
        <div className={styles.cardBody}>
          <h3>{item.title}</h3>
          {item.address?.trim() && (
            <p className={styles.fact}>
              <MapPin size={16} aria-hidden="true" /> {item.address}
            </p>
          )}
          {startDate && (
            <p className={styles.fact}>
              <CalendarDays size={16} aria-hidden="true" />{" "}
              <time dateTime={startsAt ?? undefined}>{startDate}</time>
            </p>
          )}
          {item.capacity != null && (
            <p className={styles.fact}>
              <UsersRound size={16} aria-hidden="true" /> ظرفیت{" "}
              {number(item.capacity)} نفر
            </p>
          )}
          <div className={styles.cardFoot}>
            <span>{priceLabel}</span>
            <span>
              جزئیات <ArrowLeft size={17} aria-hidden="true" />
            </span>
          </div>
        </div>
      </Link>
    </li>
  );
}

function SearchForm({ filters }: { filters: Filters }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const hasFilters =
    filters.search ||
    filters.capacity != null ||
    filters.price != null ||
    filters.day;

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const search = String(values.get("search") ?? "")
      .trim()
      .slice(0, maxSearchLength);
    const capacity = String(values.get("capacity") ?? "").trim();
    const price = String(values.get("price") ?? "").trim();
    const day = calendarDay(String(values.get("day") ?? ""));
    const parsedCapacity = wholeNumber(capacity, maxCapacity);
    const parsedPrice = wholeNumber(price, maxPrice);
    if (capacity && parsedCapacity == null) {
      setError(`ظرفیت را با عددی بین صفر و ${number(maxCapacity)} وارد کنید.`);
      return;
    }
    if (price && parsedPrice == null) {
      setError(
        `قیمت را با عددی بین صفر و ${number(maxPrice)} تومان وارد کنید.`,
      );
      return;
    }
    setError("");
    router.push(
      discoverUrl({
        kind: filters.kind,
        search,
        capacity: parsedCapacity,
        price: parsedPrice,
        day,
        page: 1,
      }),
      { scroll: false },
    );
  }

  return (
    <form
      className={styles.filters}
      data-event={filters.kind === "event" || undefined}
      role="search"
      onSubmit={search}
    >
      <label className={styles.searchField}>
        <span>نام، نشانی یا شهر</span>
        <input
          type="search"
          name="search"
          defaultValue={filters.search}
          placeholder="مثلاً تهران یا سالن همایش"
          maxLength={maxSearchLength}
        />
      </label>
      <label>
        <span>حداقل ظرفیت</span>
        <input
          type="text"
          inputMode="numeric"
          name="capacity"
          defaultValue={filters.capacity ?? ""}
          placeholder="نفر"
          maxLength={15}
        />
      </label>
      <label>
        <span>حداکثر قیمت</span>
        <input
          type="text"
          inputMode="numeric"
          name="price"
          defaultValue={filters.price ?? ""}
          placeholder="تومان"
          maxLength={25}
        />
      </label>
      {filters.kind === "event" && (
        <label>
          <span>روز برگزاری (میلادی)</span>
          <input
            type="date"
            name="day"
            defaultValue={filters.day ?? ""}
            max="9999-12-31"
          />
        </label>
      )}
      <button className={styles.primary} type="submit">
        <Search size={17} aria-hidden="true" /> جستجو
      </button>
      {error && (
        <p className={styles.formError} role="alert">
          {error}
        </p>
      )}
      {hasFilters && (
        <Link
          className={styles.clear}
          scroll={false}
          href={discoverUrl({
            ...filters,
            search: "",
            capacity: null,
            price: null,
            day: null,
            page: 1,
          })}
        >
          پاک کردن فیلترها
        </Link>
      )}
    </form>
  );
}

export function CatalogLoading() {
  return (
    <div className={styles.state} role="status">
      <p>در حال دریافت فهرست…</p>
    </div>
  );
}

function CatalogResults({ filters }: { filters: Filters }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const { kind, search, capacity, price, day, page } = filters;

  useEffect(() => {
    const client = supabase;
    if (!client) {
      setState({ status: "error" });
      return;
    }
    const controller = new AbortController();

    async function load() {
      try {
        const { data, error } = await client!
          .rpc("public_catalog", {
            p_kind: kind,
            p_search: search,
            ...(capacity == null ? {} : { p_min_capacity: capacity }),
            ...(price == null ? {} : { p_max_price: price }),
            ...(day == null ? {} : { p_day: day }),
            p_offset: (page - 1) * pageSize,
          })
          .abortSignal(controller.signal);
        if (controller.signal.aborted) return;
        if (error) throw error;
        const result = catalog.parse(data);
        if (result.items.some((item) => item.kind !== kind))
          throw new Error("Unexpected catalog kind");
        setState({ status: "ready", data: result });
      } catch {
        if (!controller.signal.aborted) setState({ status: "error" });
      }
    }

    void load();
    return () => controller.abort();
  }, [kind, search, capacity, price, day, page, attempt]);

  if (state.status === "loading") return <CatalogLoading />;
  if (state.status === "error") {
    return (
      <div className={styles.state}>
        <p role="alert">دریافت فهرست ممکن نشد.</p>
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
      </div>
    );
  }
  const { items, has_more: hasMore } = state.data;

  return (
    <>
      {items.length ? (
        <ul className={styles.cards}>
          {items.map((item) => (
            <CatalogCard key={item.id} item={item} />
          ))}
        </ul>
      ) : (
        <div className={styles.state} role="status">
          <Search size={25} aria-hidden="true" />
          <p>
            {kind === "event"
              ? "رویدادی با این شرایط پیدا نشد."
              : "سالنی با این شرایط پیدا نشد."}
          </p>
          <span>واژهٔ جستجو یا محدودهٔ فیلترها را تغییر دهید.</span>
        </div>
      )}
      {(page > 1 || hasMore) && (
        <nav className={styles.pagination} aria-label="صفحه‌بندی فهرست">
          {page > 1 ? (
            <Link
              className={styles.secondary}
              href={
                discoverUrl({ ...filters, page: page - 1 }) + "#results-title"
              }
            >
              <ArrowRight size={16} aria-hidden="true" /> قبلی
            </Link>
          ) : (
            <span />
          )}
          <span aria-current="page">صفحهٔ {number(page)}</span>
          {hasMore && page < maxPage ? (
            <Link
              className={styles.secondary}
              href={
                discoverUrl({ ...filters, page: page + 1 }) + "#results-title"
              }
            >
              بعدی <ArrowLeft size={16} aria-hidden="true" />
            </Link>
          ) : (
            <span />
          )}
        </nav>
      )}
    </>
  );
}

export function CatalogContent() {
  const params = useSearchParams();
  const filters: Filters = {
    kind: params.get("kind") === "event" ? "event" : "venue",
    search: (params.get("q") ?? "").trim().slice(0, maxSearchLength),
    capacity: wholeNumber(params.get("capacity"), maxCapacity),
    price: wholeNumber(params.get("price"), maxPrice),
    day: params.get("kind") === "event" ? calendarDay(params.get("day")) : null,
    page: Math.max(1, wholeNumber(params.get("page"), maxPage) ?? 1),
  };

  return (
    <section className={styles.catalog} aria-labelledby="results-title">
      <nav className={styles.tabs} aria-label="نوع فهرست">
        <Link
          href={discoverUrl({ ...filters, kind: "venue", page: 1 })}
          aria-current={filters.kind === "venue" ? "page" : undefined}
          scroll={false}
        >
          <Building2 size={18} aria-hidden="true" /> سالن‌ها
        </Link>
        <Link
          href={discoverUrl({ ...filters, kind: "event", page: 1 })}
          aria-current={filters.kind === "event" ? "page" : undefined}
          scroll={false}
        >
          <CalendarDays size={18} aria-hidden="true" /> رویدادها
        </Link>
      </nav>
      <SearchForm
        key={discoverUrl({ ...filters, page: 1 })}
        filters={filters}
      />
      <h2 id="results-title" tabIndex={-1}>
        {filters.kind === "venue" ? "سالن‌های قابل اجاره" : "رویدادهای پیش‌رو"}
      </h2>
      <CatalogResults key={discoverUrl(filters)} filters={filters} />
    </section>
  );
}
