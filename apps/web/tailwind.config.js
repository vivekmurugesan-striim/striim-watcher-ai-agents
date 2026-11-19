/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "media",
  theme: {
    extend: {
      colors: {
        accent: "#0d9488",
        crit: "#dc2626",
        warn: "#d97706",
        good: "#16a34a",
      },
    },
  },
  plugins: [],
};
