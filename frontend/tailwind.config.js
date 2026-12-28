export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["Manrope", "Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        serif: ["'Playfair Display'", "Georgia", "serif"],
      },
      colors: {
        lux: {
          coffee: "#493629",
          "coffee-dark": "#33251C",
          gold: "#B69A65",
          "gold-soft": "#F3EDE0",
          ivory: "#F7F5F0",
          ink: "#242424",
          muted: "#64748B",
          pos: "#25805B",
          neg: "#C45454",
          border: "#E7E2D9",
        },
        ss: {
          primary: "#174C36",
          "primary-dark": "#103727",
          "primary-soft": "#EAF2EE",
          accent: "#E88B32",
          "accent-soft": "#FDF3E7",
          bg: "#F5F7F9",
          card: "#FFFFFF",
          ink: "#172B3A",
          muted: "#526575",
          border: "#E2E8EE",
        },
        brand: {
          50: "#EEF5F1",
          100: "#D5E7DD",
          200: "#B1D1C0",
          500: "#1F6347",
          600: "#174C36",
          700: "#113B29",
          900: "#0B261B",
        },
      },
    },
  },
  plugins: [],
};
