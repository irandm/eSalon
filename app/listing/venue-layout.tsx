"use client";

import { useEffect, useId, useState } from "react";
import { Armchair, LayoutGrid, UsersRound } from "lucide-react";
import { number } from "@/lib/format";
import styles from "./venue-layout.module.css";

type Layout = "theater" | "classroom" | "round";
type EventKind = "conference" | "workshop" | "celebration";
const layouts: Record<
  Layout,
  { label: string; detail: string; perUnit: number; maximumSymbols: number }
> = {
  theater: {
    label: "سینمایی",
    detail: "ردیف صندلی روبه‌روی جایگاه",
    perUnit: 1,
    maximumSymbols: 180,
  },
  classroom: {
    label: "کلاسی",
    detail: "میزهای دونفره برای یادداشت و کار",
    perUnit: 2,
    maximumSymbols: 80,
  },
  round: {
    label: "میز گرد",
    detail: "میزهای حداکثر هشت‌نفره",
    perUnit: 8,
    maximumSymbols: 60,
  },
};
const eventKinds: Record<EventKind, { label: string; layout: Layout }> = {
  conference: { label: "همایش و سخنرانی", layout: "theater" },
  workshop: { label: "کارگاه آموزشی", layout: "classroom" },
  celebration: { label: "مراسم و ضیافت", layout: "round" },
};

function Plan({
  layout,
  guests,
  eventKind,
  descriptionId,
}: {
  layout: Layout;
  guests: number;
  eventKind: EventKind;
  descriptionId: string;
}) {
  const id = useId();
  const settings = layouts[layout];
  const units = Math.ceil(guests / settings.perUnit);
  const grouping = Math.max(1, Math.ceil(units / settings.maximumSymbols));
  const symbols = Math.ceil(units / grouping);
  const columns = Math.min(
    layout === "theater" ? 12 : 6,
    Math.max(2, Math.ceil(Math.sqrt(symbols * 1.3) / 2) * 2),
  );
  const rows = Math.ceil(symbols / columns);
  const rowHeight = layout === "theater" ? 44 : 102;
  const height = 210 + rows * rowHeight;
  const cellWidth = 660 / columns;
  const groups = Array.from({ length: symbols }, (_, index) => {
    const firstUnit = index * grouping;
    const groupUnits = Math.min(grouping, units - firstUnit);
    return {
      x:
        70 +
        (index % columns) * cellWidth +
        cellWidth / 2 +
        (index % columns >= columns / 2 ? 40 : 0),
      y: 145 + Math.floor(index / columns) * rowHeight,
      seats: Math.min(
        groupUnits * settings.perUnit,
        guests - firstUnit * settings.perUnit,
      ),
      units: groupUnits,
    };
  });

  return (
    <figure className={styles.figure}>
      <svg
        viewBox={`0 0 840 ${height}`}
        className={styles.plan}
        role="img"
        aria-labelledby={`${id}-title ${id}-desc`}
        aria-describedby={descriptionId}
      >
        <title id={`${id}-title`}>
          پیش‌نمایش چیدمان {settings.label} برای {number(guests)} نفر
        </title>
        <desc id={`${id}-desc`}>
          {number(units)} {layout === "theater" ? "صندلی" : "میز"} در چیدمان
          مفهومی با مسیر حرکت میان ردیف‌ها.{" "}
          {grouping > 1
            ? "نمادها به‌صورت گروهی نمایش داده شده‌اند و تعداد واقعی زیر آن‌ها نوشته شده است."
            : "هر نماد یک صندلی یا میز را نمایش می‌دهد."}{" "}
          جایگاه در بالا و ورودی پیشنهادی در پایین است.
        </desc>
        <rect
          x="20"
          y="10"
          width="800"
          height={height - 20}
          rx="24"
          className={styles.floor}
        />
        <path d={`M420 105 V${height - 55}`} className={styles.aisle} />
        <rect
          x="225"
          y="30"
          width="390"
          height="56"
          rx="12"
          className={styles.stage}
        />
        <text x="420" y="65" className={styles.stageText}>
          {eventKind === "celebration" ? "جایگاه مراسم" : "جایگاه ارائه"}
        </text>
        {groups.map((group, index) => (
          <g
            key={index}
            transform={`translate(${group.x} ${group.y})`}
            aria-hidden="true"
          >
            {layout === "theater" ? (
              <>
                <rect
                  x="-17"
                  y="-12"
                  width="34"
                  height="24"
                  rx="6"
                  className={styles.chair}
                />
                <path d="M-12 -8 H12" className={styles.chairBack} />
                {grouping > 1 && (
                  <text x="0" y="31" className={styles.groupText}>
                    {number(group.seats)} نفر
                  </text>
                )}
              </>
            ) : layout === "classroom" ? (
              <>
                <rect
                  x="-34"
                  y="-20"
                  width="68"
                  height="29"
                  rx="5"
                  className={styles.table}
                />
                <rect
                  x="-26"
                  y="15"
                  width="21"
                  height="16"
                  rx="4"
                  className={styles.chair}
                />
                {(group.seats > 1 || grouping > 1) && (
                  <rect
                    x="5"
                    y="15"
                    width="21"
                    height="16"
                    rx="4"
                    className={styles.chair}
                  />
                )}
                {grouping > 1 && (
                  <text x="0" y="55" className={styles.groupText}>
                    {number(group.units)} میز · {number(group.seats)} نفر
                  </text>
                )}
              </>
            ) : (
              <>
                <circle r="25" className={styles.table} />
                {Array.from(
                  { length: grouping > 1 ? 8 : group.seats },
                  (_, seat) => {
                    const angle = (seat / 8) * Math.PI * 2 - Math.PI / 2;
                    return (
                      <circle
                        key={seat}
                        cx={Math.cos(angle) * 37}
                        cy={Math.sin(angle) * 37}
                        r="6"
                        className={styles.chair}
                      />
                    );
                  },
                )}
                <text x="0" y="5" className={styles.tableText}>
                  {number(grouping > 1 ? group.units : group.seats)}{" "}
                  {grouping > 1 ? "میز" : "نفر"}
                </text>
                {grouping > 1 && (
                  <text x="0" y="59" className={styles.groupText}>
                    {number(group.seats)} نفر
                  </text>
                )}
              </>
            )}
          </g>
        ))}
        <rect
          x="325"
          y={height - 57}
          width="190"
          height="34"
          rx="7"
          className={styles.entry}
        />
        <text x="420" y={height - 35} className={styles.entryText}>
          ورودی پیشنهادی
        </text>
      </svg>
      <figcaption>
        {grouping > 1
          ? `نمای فشرده برای ${number(guests)} مهمان؛ تعداد هر گروه روی نقشه نوشته شده است.`
          : "نمای بالا · رنگ سبز: صندلی · رنگ روشن: میز یا جایگاه"}{" "}
        نقشه مقیاس واقعی ندارد.
      </figcaption>
    </figure>
  );
}

export function VenueLayout({
  capacity,
  venueName,
}: {
  capacity?: number | null;
  venueName?: string;
}) {
  const id = useId();
  const maxGuests =
    typeof capacity === "number" &&
    Number.isSafeInteger(capacity) &&
    capacity > 0
      ? capacity
      : 0;
  const [eventKind, setEventKind] = useState<EventKind>("conference");
  const [layout, setLayout] = useState<Layout>("theater");
  const [guestInput, setGuestInput] = useState(() =>
    String(Math.min(maxGuests, 60) || ""),
  );
  useEffect(() => {
    setGuestInput(String(Math.min(maxGuests, 60) || ""));
  }, [maxGuests]);
  const guests = Number(guestInput);
  const validGuests =
    guestInput.trim() !== "" &&
    Number.isSafeInteger(guests) &&
    guests >= 1 &&
    guests <= maxGuests;
  const selected = layouts[layout];
  const units = validGuests ? Math.ceil(guests / selected.perUnit) : 0;
  let error = "";
  if (maxGuests && !validGuests)
    error =
      guests > maxGuests
        ? `ظرفیت اعلام‌شدهٔ سالن ${number(maxGuests)} نفر است؛ تعداد مهمان‌ها را کاهش دهید.`
        : `تعداد مهمان‌ها را به‌صورت عدد صحیح بین ۱ و ${number(maxGuests)} وارد کنید.`;

  return (
    <section className={styles.section} aria-labelledby={`${id}-heading`}>
      <div className={styles.heading}>
        <div>
          <p className={styles.kicker}>پیش‌نمایش مفهومی</p>
          <h2 id={`${id}-heading`}>
            <LayoutGrid size={23} aria-hidden="true" /> چیدمان رویداد خود را
            تصور کنید
          </h2>
          <p>
            نوع برنامه و تعداد مهمان‌ها را انتخاب کنید و سه چیدمان را با هم
            مقایسه کنید.
          </p>
        </div>
        <span className={styles.capacity}>
          <UsersRound size={16} aria-hidden="true" /> ظرفیت اعلام‌شده:{" "}
          {maxGuests ? `${number(maxGuests)} نفر` : "مشخص نشده"}
        </span>
      </div>
      <p className={styles.notice} id={`${id}-note`}>
        این ابزار فقط برای برنامه‌ریزی اولیه است. نقشهٔ واقعی، ابعاد و محل درهای
        سالن در آن ثبت نشده‌اند؛ انتخاب‌ها رزرو صندلی یا تجهیزات ایجاد نمی‌کنند.
        امکان اجرای چیدمان را با مدیر سالن هماهنگ کنید.
      </p>
      {!maxGuests ? (
        <p className={styles.empty} role="status">
          برای ساخت پیش‌نمایش، ابتدا باید ظرفیت سالن توسط مدیر ثبت شود.
        </p>
      ) : (
        <>
          <div className={styles.controls}>
            <label htmlFor={`${id}-kind`}>
              نوع رویداد
              <select
                id={`${id}-kind`}
                value={eventKind}
                onChange={(event) => {
                  const next = event.target.value as EventKind;
                  setEventKind(next);
                  setLayout(eventKinds[next].layout);
                }}
              >
                {Object.entries(eventKinds).map(([value, item]) => (
                  <option key={value} value={value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label htmlFor={`${id}-guests`}>
              تعداد مهمان‌ها
              <input
                id={`${id}-guests`}
                type="number"
                inputMode="numeric"
                min={1}
                max={maxGuests}
                step={1}
                value={guestInput}
                aria-invalid={!validGuests}
                aria-describedby={error ? `${id}-error` : `${id}-note`}
                onChange={(event) => setGuestInput(event.target.value)}
              />
            </label>
          </div>
          {error && (
            <p className={styles.error} id={`${id}-error`} role="alert">
              {error}
            </p>
          )}
          <fieldset className={styles.presets}>
            <legend>نوع چیدمان</legend>
            {Object.entries(layouts).map(([value, item]) => (
              <label
                key={value}
                className={
                  layout === value ? styles.selectedPreset : styles.preset
                }
              >
                <input
                  type="radio"
                  name={`${id}-layout`}
                  value={value}
                  checked={layout === value}
                  onChange={() => setLayout(value as Layout)}
                />
                <span>
                  <strong>{item.label}</strong>
                  <small>{item.detail}</small>
                </span>
              </label>
            ))}
          </fieldset>
          {validGuests ? (
            <div className={styles.preview}>
              <Plan
                layout={layout}
                guests={guests}
                eventKind={eventKind}
                descriptionId={`${id}-note`}
              />
              <aside
                className={styles.summary}
                aria-label="خلاصهٔ چیدمان"
                aria-live="polite"
              >
                <Armchair size={25} aria-hidden="true" />
                <h3>طرح پیشنهادی شما</h3>
                {venueName && <p className={styles.venueName}>{venueName}</p>}
                <dl>
                  <div>
                    <dt>نوع برنامه</dt>
                    <dd>{eventKinds[eventKind].label}</dd>
                  </div>
                  <div>
                    <dt>چیدمان</dt>
                    <dd>{selected.label}</dd>
                  </div>
                  <div>
                    <dt>تعداد مهمان</dt>
                    <dd>{number(guests)} نفر</dd>
                  </div>
                  <div>
                    <dt>
                      {layout === "theater" ? "صندلی پیشنهادی" : "میز پیشنهادی"}
                    </dt>
                    <dd>
                      {number(units)} {layout === "theater" ? "صندلی" : "میز"}
                    </dd>
                  </div>
                </dl>
                {layout !== "theater" && guests % selected.perUnit !== 0 && (
                  <p>
                    میز آخر برای {number(guests % selected.perUnit)} نفر در نظر
                    گرفته شده است.
                  </p>
                )}
                <p>
                  ظرفیت واقعی هر چیدمان به ابعاد سالن و فضای مورد نیاز میزها و
                  مسیرهای حرکت بستگی دارد.
                </p>
              </aside>
            </div>
          ) : (
            <div className={styles.empty} role="status">
              با اصلاح تعداد مهمان‌ها، پیش‌نمایش به‌روز می‌شود.
            </div>
          )}
        </>
      )}
    </section>
  );
}
