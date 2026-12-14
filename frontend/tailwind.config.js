export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        terminal: {
          bg: 'var(--bg-base)',
          panel: 'var(--bg-panel)',
          card: 'var(--bg-card)',
          border: 'var(--border-subtle)',
          hover: 'var(--bg-hover)',
        },
      },
    },
  },
  plugins: [],
}
