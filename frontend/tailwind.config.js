/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        terminal: {
          bg: "#090d16",
          surface: "#0f1623",
          card: "#131c2e",
          border: "#22304a",
          muted: "#7e91b3",
          accent: "#38bdf8",
        },
      },
    },
  },
  plugins: [],
};
