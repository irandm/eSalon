import type { Config } from "tailwindcss";
export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { brand: "#28634e" },
      fontFamily: { sans: ["Vazirmatn", "sans-serif"] },
    },
  },
  plugins: [],
} satisfies Config;
