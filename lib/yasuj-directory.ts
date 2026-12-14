// Public directory research reviewed 2026-12-15. Not bookable inventory.
export type LocalVenue={id:string;title:string;category:string;address:string;source:string;map?:string;status:"directory"|"historical"|"institutional";gallery?:string;photos?:string[];photoLabel?:string;photoCredit?:string;imageSearch?:string};
export const localVenues:LocalVenue[] = [
  {
    "id": "balout",
    "title": "تالار پذیرایی بلوط",
    "category": "تالار",
    "address": "بنسنجان، خیابان خلیج فارس، حوالی فرعی ۱۲",
    "source": "https://bilbooard.ir/yasuj/b/talar-baloot",
    "map": "https://www.google.com/maps/search/?api=1&query=MHW9%2BQW3%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6zXAzu-ksD8RQudZhub-6jo",
    "status": "directory",
    "gallery": "https://www.bia2aroosi.com/54530/تالار-بلوط",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D9%BE%D8%B0%DB%8C%D8%B1%D8%A7%DB%8C%DB%8C%20%D8%A8%D9%84%D9%88%D8%B7%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "star",
    "title": "تالار ستاره شهر",
    "category": "تالار",
    "address": "یاسوج، JJR3+PJ3",
    "source": "https://bilbooard.ir/yasuj/c/events-photography",
    "status": "directory",
    "gallery": "https://instagram.com/talar_setareh_shahr",
    "map": "https://www.google.com/maps/search/?api=1&query=JJR3%2BPJ3%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ0VZLU4e8sD8RnZbo9kOxfTM",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%B3%D8%AA%D8%A7%D8%B1%D9%87%20%D8%B4%D9%87%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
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
    "photoCredit": "سلطان سفر / جاباما",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%D8%A7%D9%84%D9%86%20%D8%A7%D8%AC%D8%AA%D9%85%D8%A7%D8%B9%D8%A7%D8%AA%20%D9%87%D8%AA%D9%84%20%D9%BE%D8%A7%D8%B1%D8%B3%DB%8C%D8%A7%D9%86%20%D8%A2%D8%B2%D8%A7%D8%AF%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "laleh",
    "title": "تالار لاله",
    "category": "تالار",
    "address": "یاسوج، JJ27+GV4",
    "source": "https://www.google.com/maps/search/?api=1&query=JJ27%2BGV4%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJo3QTrKa-sD8R8HnzEtk2yiY",
    "map": "https://www.google.com/maps/search/?api=1&query=JJ27%2BGV4%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJo3QTrKa-sD8R8HnzEtk2yiY",
    "status": "directory",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D9%84%D8%A7%D9%84%D9%87%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "il",
    "title": "تالار ایل دهدشت",
    "category": "تالار",
    "address": "ایستگاه شهرک امام علی و شهرک جهاد؛ محل نیازمند بررسی",
    "source": "https://www.waze.com/fa-IR/live-map/directions/ir/yaswj/talar-ayl-dhdsht?to=place.ChIJpUHuwYu7sD8RO8LZXdkNU18",
    "map": "https://www.google.com/maps/search/?api=1&query=MH9R%2B8GC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJpUHuwYu7sD8RO8LZXdkNU18",
    "status": "directory",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%A7%DB%8C%D9%84%20%D8%AF%D9%87%D8%AF%D8%B4%D8%AA%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "bakhtiari",
    "title": "تالار بختیاری",
    "category": "تالار",
    "address": "محمودآباد، جاده محمودآباد علیا",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical",
    "map": "https://www.google.com/maps/search/?api=1&query=MJ59%2BP7X%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJi6aODZO8sD8RK0CCp3D7yYs",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%A8%D8%AE%D8%AA%DB%8C%D8%A7%D8%B1%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "zeytoon",
    "title": "باغ و تالار زیتون",
    "category": "باغ تالار",
    "address": "یاسوج، PH4R+FXR",
    "source": "https://senfyab.com/state/kahgiloye-boyer-ahmad?page=14",
    "map": "https://www.google.com/maps/search/?api=1&query=PH4R%2BFXR%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJa_t6T1OlsD8RF0UxCz8s-Zs",
    "status": "directory",
    "gallery": "https://senfyab.com/12093",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%A8%D8%A7%D8%BA%20%D9%88%20%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%B2%DB%8C%D8%AA%D9%88%D9%86%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "homa",
    "title": "عمارت هما",
    "category": "تالار",
    "address": "مسیر محمودآباد علیا، MJ5F+WX9",
    "source": "https://mail.senfyab.com/12039",
    "status": "directory",
    "gallery": "https://mail.senfyab.com/12039",
    "map": "https://www.google.com/maps/search/?api=1&query=MJ5F%2BWX9%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJjWYUPAC9sD8Rsw0R4hETIIs",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B9%D9%85%D8%A7%D8%B1%D8%AA%20%D9%87%D9%85%D8%A7%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "barati",
    "title": "تالار و باغ تالار رحیم براتی",
    "category": "باغ تالار",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://senfyab.com/12087",
    "status": "directory",
    "gallery": "https://senfyab.com/12087",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D9%88%20%D8%A8%D8%A7%D8%BA%20%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%B1%D8%AD%DB%8C%D9%85%20%D8%A8%D8%B1%D8%A7%D8%AA%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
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
    "photoCredit": "بیاتو عروسی",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%B4%D8%B1%DB%8C%D9%81%D8%A7%D8%AA%20%D8%A2%D8%B1%DB%8C%D8%A7%DB%8C%DB%8C%20%D9%BE%DB%8C%D9%88%D9%86%D8%AF%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "sepahan",
    "title": "تالار سپاهان",
    "category": "تالار",
    "address": "کیلومتر ۷ جاده سی‌سخت، روستای گوشه",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%B3%D9%BE%D8%A7%D9%87%D8%A7%D9%86%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "golha",
    "title": "تالار گل‌ها",
    "category": "تالار",
    "address": "جاده سی‌سخت، انتهای بنسنجان",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%DA%AF%D9%84%E2%80%8C%D9%87%D8%A7%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "panahi",
    "title": "تالار پناهی",
    "category": "تالار",
    "address": "تل خسرو، جنب پلیس راه",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D9%BE%D9%86%D8%A7%D9%87%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "hamidi",
    "title": "تالار حمیدی",
    "category": "تالار",
    "address": "روستای محمودآباد",
    "source": "https://payju.ir/content/لیست-تالار-های-پذیرایی-و-عروسی-در-یاسوج",
    "status": "historical",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%AD%D9%85%DB%8C%D8%AF%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "askarian",
    "title": "تالار دکتر محسن عسکریان دانشگاه یاسوج",
    "category": "همایش",
    "address": "دانشگاه یاسوج، پشت کتابخانه مرکزی",
    "source": "https://t.me/s/uniyasuj_ir/1114",
    "map": "https://www.google.com/maps/search/?api=1&query=MH2V%2BHF7%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ86ffWXO7sD8Rjjf_FcwzGpU",
    "status": "institutional",
    "gallery": "https://sedayejonoob.ir/گزارش-تصویری-آیین-تجلیل-از-گروه-های-ج/",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D8%AF%DA%A9%D8%AA%D8%B1%20%D9%85%D8%AD%D8%B3%D9%86%20%D8%B9%D8%B3%DA%A9%D8%B1%DB%8C%D8%A7%D9%86%20%D8%AF%D8%A7%D9%86%D8%B4%DA%AF%D8%A7%D9%87%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "izad",
    "title": "سالن شهید ایزدپناه",
    "category": "همایش",
    "address": "محدوده میدان معلم، دانشگاه فرهنگیان",
    "source": "https://www.google.com/maps/search/?api=1&query=JJX3%2BVWH%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJib-eMQC9sD8R-gE8kYUBUdw",
    "map": "https://www.google.com/maps/search/?api=1&query=JJX3%2BVWH%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJib-eMQC9sD8R-gE8kYUBUdw",
    "status": "institutional",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%D8%A7%D9%84%D9%86%20%D8%B4%D9%87%DB%8C%D8%AF%20%D8%A7%DB%8C%D8%B2%D8%AF%D9%BE%D9%86%D8%A7%D9%87%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "dehrab",
    "title": "سالن اجتماعات شهید عین‌الله دهراب‌پور",
    "category": "فرهنگی",
    "address": "کتابخانه مرکزی، بلوار کاشانی",
    "source": "https://www.google.com/maps/search/?api=1&query=MJ63%2BM6W%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJV_ZYG6m9sD8R15A9Dml8LVM",
    "map": "https://www.google.com/maps/search/?api=1&query=MJ63%2BM6W%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJV_ZYG6m9sD8R15A9Dml8LVM",
    "status": "institutional",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%D8%A7%D9%84%D9%86%20%D8%A7%D8%AC%D8%AA%D9%85%D8%A7%D8%B9%D8%A7%D8%AA%20%D8%B4%D9%87%DB%8C%D8%AF%20%D8%B9%DB%8C%D9%86%E2%80%8C%D8%A7%D9%84%D9%84%D9%87%20%D8%AF%D9%87%D8%B1%D8%A7%D8%A8%E2%80%8C%D9%BE%D9%88%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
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
    "photoCredit": "شرکت تجهیزات مدارس ایران",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%A2%D9%85%D9%81%DB%8C%E2%80%8C%D8%AA%D8%A6%D8%A7%D8%AA%D8%B1%20%D8%A8%DB%8C%D9%85%D8%A7%D8%B1%D8%B3%D8%AA%D8%A7%D9%86%20%D8%B4%D9%87%DB%8C%D8%AF%20%D8%AF%DA%A9%D8%AA%D8%B1%20%D8%AC%D9%84%DB%8C%D9%84%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "jorjani",
    "title": "سالن حکیم جرجانی دانشگاه علوم پزشکی",
    "category": "همایش",
    "address": "دانشگاه علوم پزشکی یاسوج",
    "source": "https://www.sarkhat.com/fa/news/136690341/",
    "status": "institutional",
    "gallery": "https://sedayejonoob.ir/category/province/page/66/?page=271",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%D8%A7%D9%84%D9%86%20%D8%AD%DA%A9%DB%8C%D9%85%20%D8%AC%D8%B1%D8%AC%D8%A7%D9%86%DB%8C%20%D8%AF%D8%A7%D9%86%D8%B4%DA%AF%D8%A7%D9%87%20%D8%B9%D9%84%D9%88%D9%85%20%D9%BE%D8%B2%D8%B4%DA%A9%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "chamber",
    "title": "سالن همایش اتاق بازرگانی",
    "category": "همایش",
    "address": "یاسوج، نشانی دقیق نیازمند استعلام",
    "source": "https://t.me/s/yccima",
    "status": "institutional",
    "gallery": "https://t.me/s/yccima",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%D8%A7%D9%84%D9%86%20%D9%87%D9%85%D8%A7%DB%8C%D8%B4%20%D8%A7%D8%AA%D8%A7%D9%82%20%D8%A8%D8%A7%D8%B2%D8%B1%DA%AF%D8%A7%D9%86%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "cinema",
    "title": "سینما هنر یاسوج",
    "category": "فرهنگی",
    "address": "میدان معلم",
    "source": "https://www.google.com/maps/search/?api=1&query=%D8%B3%DB%8C%D9%86%D9%85%D8%A7%20%D9%87%D9%86%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJRWms-XK9sD8RXZkEb6HnSmA",
    "map": "https://www.google.com/maps/search/?api=1&query=%D8%B3%DB%8C%D9%86%D9%85%D8%A7%20%D9%87%D9%86%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJRWms-XK9sD8RXZkEb6HnSmA",
    "status": "institutional",
    "gallery": "https://khabarfarsi.com/u/257727008",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%B3%DB%8C%D9%86%D9%85%D8%A7%20%D9%87%D9%86%D8%B1%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "expo",
    "title": "محل دائمی نمایشگاه‌های یاسوج",
    "category": "نمایشگاهی",
    "address": "یاسوج، MHJF+HW2",
    "source": "https://www.google.com/maps/search/?api=1&query=MHJF%2BHW2%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJUbYTRsaksD8Rr0M15XhmtGA",
    "map": "https://www.google.com/maps/search/?api=1&query=MHJF%2BHW2%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJUbYTRsaksD8Rr0M15XhmtGA",
    "status": "institutional",
    "gallery": "https://sedayejonoob.ir/?p=31955",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D9%85%D8%AD%D9%84%20%D8%AF%D8%A7%D8%A6%D9%85%DB%8C%20%D9%86%D9%85%D8%A7%DB%8C%D8%B4%DA%AF%D8%A7%D9%87%E2%80%8C%D9%87%D8%A7%DB%8C%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  },
  {
    "id": "parsian",
    "title": "تالار پذیرایی پارسیان",
    "category": "تالار",
    "address": "تل خسرو، JH2Q+QJ9",
    "source": "https://www.google.com/maps/search/?api=1&query=JH2Q%2BQJ9%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6d545Eu7sD8RN7ZUdJGwYts",
    "map": "https://www.google.com/maps/search/?api=1&query=JH2Q%2BQJ9%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC%20%D8%A7%DB%8C%D8%B1%D8%A7%D9%86&query_place_id=ChIJ6d545Eu7sD8RN7ZUdJGwYts",
    "status": "directory",
    "imageSearch": "https://www.google.com/search?tbm=isch&q=%D8%AA%D8%A7%D9%84%D8%A7%D8%B1%20%D9%BE%D8%B0%DB%8C%D8%B1%D8%A7%DB%8C%DB%8C%20%D9%BE%D8%A7%D8%B1%D8%B3%DB%8C%D8%A7%D9%86%20%DB%8C%D8%A7%D8%B3%D9%88%D8%AC"
  }
];
export const featuredVenueIds=["hotel","peyvand","jalil","balout","star","askarian"];
export const statusLabel={directory:"نیازمند استعلام",historical:"فهرست سال ۱۳۹۸؛ فعالیت فعلی نامشخص",institutional:"نیازمند هماهنگی سازمانی"};
