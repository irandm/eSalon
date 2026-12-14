// Public directory research reviewed 2026-12-15. Not bookable inventory.
export type LocalVenue={id:string;title:string;category:string;address:string;source:string;map?:string;status:"directory"|"historical"|"institutional";gallery?:string;photos?:string[];photoLabel?:string;photoCredit?:string};
export const localVenues:LocalVenue[] = [
  {
    "id": "balout",
    "title": "تالار پذیرایی بلوط",
    "category": "تالار",
    "address": "بنسنجان، خیابان خلیج فارس، حوالی فرعی ۱۲",
    "source": "https://bilbooard.ir/yasuj/b/talar-baloot",
    "map": "https://www.google.com/maps/search/?api=1&query=MHW9%2BQW3%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6zXAzu-ksD8RQudZhub-6jo",
    "status": "directory",
    "gallery": "https://www.bia2aroosi.com/54530/تالار-بلوط"
  },
  {
    "id": "star",
    "title": "تالار ستاره شهر",
    "category": "تالار",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://bilbooard.ir/yasuj/c/events-photography",
    "status": "directory",
    "gallery": "https://mail.senfyab.com/12032"
  },
  {
    "id": "hotel",
    "title": "سالن اجتماعات هتل پارسیان آزادی",
    "category": "همایش",
    "address": "بلوار نماز",
    "source": "https://bilbooard.ir/yasuj/b/hotel-parsian-yasuj",
    "status": "directory",
    "gallery": "https://soltansafar.com/YasujHotels/ParsianAzadiHotel.html",
    "photos": [
      "https://soltansafar.com/properties/814/original/ParsianAzadiHotel-1639992.jpg",
      "https://soltansafar.com/properties/814/original/ParsianAzadiHotel-1639993.jpg"
    ],
    "photoLabel": "تصاویر هتل؛ نه لزوماً سالن اجتماعات",
    "photoCredit": "سلطان سفر / جاباما"
  },
  {
    "id": "laleh",
    "title": "تالار لاله",
    "category": "تالار",
    "address": "یاسوج، JJ27+GV4",
    "source": "https://www.google.com/maps/search/?api=1&query=JJ27%2BGV4%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJo3QTrKa-sD8R8HnzEtk2yiY",
    "map": "https://www.google.com/maps/search/?api=1&query=JJ27%2BGV4%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJo3QTrKa-sD8R8HnzEtk2yiY",
    "status": "directory"
  },
  {
    "id": "il",
    "title": "تالار ایل دهدشت",
    "category": "تالار",
    "address": "ایستگاه شهرک امام علی و شهرک جهاد؛ محل نیازمند بررسی",
    "source": "https://www.waze.com/fa-IR/live-map/directions/ir/yaswj/talar-ayl-dhdsht?to=place.ChIJpUHuwYu7sD8RO8LZXdkNU18",
    "map": "https://www.google.com/maps/search/?api=1&query=MH9R%2B8GC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJpUHuwYu7sD8RO8LZXdkNU18",
    "status": "directory"
  },
  {
    "id": "bakhtiari",
    "title": "تالار بختیاری",
    "category": "تالار",
    "address": "محمودآباد، جاده محمودآباد علیا",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical"
  },
  {
    "id": "zeytoon",
    "title": "باغ و تالار زیتون",
    "category": "باغ تالار",
    "address": "یاسوج، PH4R+FXR",
    "source": "https://senfyab.com/state/kahgiloye-boyer-ahmad?page=14",
    "map": "https://www.google.com/maps/search/?api=1&query=PH4R%2BFXR%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJa_t6T1OlsD8RF0UxCz8s-Zs",
    "status": "directory"
  },
  {
    "id": "homa",
    "title": "عمارت هما",
    "category": "تالار",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://mail.senfyab.com/12039",
    "status": "directory"
  },
  {
    "id": "barati",
    "title": "تالار و باغ تالار رحیم براتی",
    "category": "باغ تالار",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://senfyab.com/12087",
    "status": "directory"
  },
  {
    "id": "peyvand",
    "title": "تشریفات آریایی پیوند",
    "category": "باغ تالار",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://www.bia2aroosi.com/87384/تشریفات-آریایی-پیوند",
    "status": "directory",
    "gallery": "https://www.bia2aroosi.com/87384/تشریفات-آریایی-پیوند",
    "photos": [
      "https://www.bia2aroosi.com/gallery/87384-110074.jpg"
    ],
    "photoLabel": "تصویر منتشرشده برای مجموعه",
    "photoCredit": "بیاتو عروسی"
  },
  {
    "id": "sepahan",
    "title": "تالار سپاهان",
    "category": "تالار",
    "address": "کیلومتر ۷ جاده سی‌سخت، روستای گوشه",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical"
  },
  {
    "id": "golha",
    "title": "تالار گل‌ها",
    "category": "تالار",
    "address": "جاده سی‌سخت، انتهای بنسنجان",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical"
  },
  {
    "id": "panahi",
    "title": "تالار پناهی",
    "category": "تالار",
    "address": "تل خسرو، جنب پلیس راه",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical"
  },
  {
    "id": "hamidi",
    "title": "تالار حمیدی",
    "category": "تالار",
    "address": "روستای محمودآباد",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical"
  },
  {
    "id": "askarian",
    "title": "تالار دکتر محسن عسکریان دانشگاه یاسوج",
    "category": "همایش",
    "address": "دانشگاه یاسوج، پشت کتابخانه مرکزی",
    "source": "https://t.me/s/uniyasuj_ir/1114",
    "map": "https://www.google.com/maps/search/?api=1&query=MH2V%2BHF7%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ86ffWXO7sD8Rjjf_FcwzGpU",
    "status": "institutional",
    "gallery": "https://sedayejonoob.ir/گزارش-تصویری-آیین-تجلیل-از-گروه-های-ج/"
  },
  {
    "id": "izad",
    "title": "سالن شهید ایزدپناه",
    "category": "همایش",
    "address": "محدوده میدان معلم، دانشگاه فرهنگیان",
    "source": "https://www.google.com/maps/search/?api=1&query=JJX3%2BVWH%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJib-eMQC9sD8R-gE8kYUBUdw",
    "map": "https://www.google.com/maps/search/?api=1&query=JJX3%2BVWH%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJib-eMQC9sD8R-gE8kYUBUdw",
    "status": "institutional"
  },
  {
    "id": "dehrab",
    "title": "سالن اجتماعات شهید عین‌الله دهراب‌پور",
    "category": "فرهنگی",
    "address": "کتابخانه مرکزی، بلوار کاشانی",
    "source": "https://www.google.com/maps/search/?api=1&query=MJ63%2BM6W%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJV_ZYG6m9sD8R15A9Dml8LVM",
    "map": "https://www.google.com/maps/search/?api=1&query=MJ63%2BM6W%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJV_ZYG6m9sD8R15A9Dml8LVM",
    "status": "institutional"
  },
  {
    "id": "jalil",
    "title": "آمفی‌تئاتر بیمارستان شهید دکتر جلیل",
    "category": "همایش",
    "address": "بیمارستان شهید دکتر جلیل",
    "source": "https://www.tmi-co.ir/projects/سالن-آمفی-تئاتر-بیمارستان-شهید-دکتر-جل/",
    "status": "institutional",
    "gallery": "https://www.tmi-co.ir/projects/سالن-آمفی-تئاتر-بیمارستان-شهید-دکتر-جل/",
    "photos": [
      "https://www.tmi-co.ir/wp-content/uploads/2022/01/%D8%B3%D8%A7%D9%84%D9%86-%D8%A2%D9%85%D9%81%DB%8C-%D8%AA%D8%A6%D8%A7%D8%AA%D8%B1-10.jpg",
      "https://www.tmi-co.ir/wp-content/uploads/2022/01/%D8%B3%D8%A7%D9%84%D9%86-%D9%87%D9%85%D8%A7%DB%8C%D8%B4-7.jpg"
    ],
    "photoLabel": "تصاویر پروژه سالن، اجرای ۱۳۹۷–۱۳۹۸",
    "photoCredit": "شرکت تجهیزات مدارس ایران"
  },
  {
    "id": "jorjani",
    "title": "سالن حکیم جرجانی دانشگاه علوم پزشکی",
    "category": "همایش",
    "address": "دانشگاه علوم پزشکی یاسوج",
    "source": "https://www.sarkhat.com/fa/news/136690341/",
    "status": "institutional"
  },
  {
    "id": "chamber",
    "title": "سالن همایش اتاق بازرگانی",
    "category": "همایش",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://t.me/s/yccima",
    "status": "institutional"
  },
  {
    "id": "cinema",
    "title": "سینما هنر یاسوج",
    "category": "فرهنگی",
    "address": "میدان معلم",
    "source": "https://www.google.com/maps/search/?api=1&query=%D8%B3%DB%8C%D9%86%D9%85%D8%A7%20%D9%87%D9%86%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJRWms-XK9sD8RXZkEb6HnSmA",
    "map": "https://www.google.com/maps/search/?api=1&query=%D8%B3%DB%8C%D9%86%D9%85%D8%A7%20%D9%87%D9%86%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJRWms-XK9sD8RXZkEb6HnSmA",
    "status": "institutional"
  },
  {
    "id": "expo",
    "title": "محل دائمی نمایشگاه‌های یاسوج",
    "category": "نمایشگاهی",
    "address": "یاسوج، MHJF+HW2",
    "source": "https://www.google.com/maps/search/?api=1&query=MHJF%2BHW2%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJUbYTRsaksD8Rr0M15XhmtGA",
    "map": "https://www.google.com/maps/search/?api=1&query=MHJF%2BHW2%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJUbYTRsaksD8Rr0M15XhmtGA",
    "status": "institutional"
  },
  {
    "id": "parsian",
    "title": "تالار پذیرایی پارسیان",
    "category": "تالار",
    "address": "تل خسرو، JH2Q+QJ9",
    "source": "https://www.google.com/maps/search/?api=1&query=JH2Q%2BQJ9%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6d545Eu7sD8RN7ZUdJGwYts",
    "map": "https://www.google.com/maps/search/?api=1&query=JH2Q%2BQJ9%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6d545Eu7sD8RN7ZUdJGwYts",
    "status": "directory"
  }
];
export const featuredVenueIds=["hotel","peyvand","jalil","balout","star","askarian"];
export const statusLabel={directory:"نیازمند استعلام",historical:"فهرست سال ۱۳۹۸؛ فعالیت فعلی نامشخص",institutional:"نیازمند هماهنگی سازمانی"};
