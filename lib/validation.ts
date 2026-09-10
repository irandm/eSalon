import { z } from "zod";
export const venueSchema = z.object({
  name: z.string().trim().min(2, "نام سالن حداقل دو حرف باشد").max(120),
  address: z.string().trim().min(3, "آدرس را وارد کنید").max(500),
  capacity: z.coerce.number().int().min(1).max(100000),
  price: z.coerce.number().int().min(0).max(1000000000000),
  facilities: z.array(z.string().max(60)).max(20),
  images: z
    .array(
      z
        .string()
        .url()
        .refine((v) => v.startsWith("https://"), "لینک تصویر باید HTTPS باشد"),
    )
    .max(10),
  active: z.boolean(),
});
export const authSchema = z.object({
  email: z.string().email("ایمیل معتبر وارد کنید"),
  password: z.string().min(8, "رمز عبور حداقل ۸ کاراکتر باشد").max(128),
});
export function overlaps(
  aStart: string,
  aEnd: string,
  bStart: string,
  bEnd: string,
) {
  return new Date(aStart) < new Date(bEnd) && new Date(bStart) < new Date(aEnd);
}
