/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        // A slate neutral biased slightly toward the indigo accent, so the greys
        // read as chosen rather than default.
        ink: {
          50: "#f6f7f9",
          100: "#eceef2",
          200: "#d6dae2",
          300: "#b2b9c7",
          400: "#8892a5",
          500: "#66708a",
          600: "#4d566d",
          700: "#3c4256",
          800: "#282d3c",
          900: "#191c26",
          950: "#0f1117",
        },
        // Resolved from the ramp in styles/tokens.css, which themes.css swaps
        // per accent choice. Hardcoding hexes here made the Appearance → accent
        // setting a no-op for every Tailwind-styled component.
        accent: {
          400: "var(--friday-accent-400)",
          500: "var(--friday-accent-500)",
          600: "var(--friday-accent-600)",
        },
      },
      fontFamily: {
        sans: ["Inter Variable", "Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono Variable", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
    },
  },
  plugins: [],
};
