// Fonts are self-hosted via Fontsource (npm) rather than fetched from Google at build time.
// next/font/google needs a live connection to Google's font CDN when the dev server / build runs;
// on a restricted or offline network (e.g. Google blocked in HK) that fetch fails and the UI
// silently drops to the system fallback. Fontsource ships the .woff2 files inside node_modules,
// so the fonts always load with no external request. Inter = UI/body; Newsreader = h1 titles.
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/newsreader/400.css";
import "@fontsource/newsreader/500.css";
import "@fontsource/newsreader/600.css";
import "./globals.css";
import Sidebar from "../components/Sidebar";
import JobProgressStrip from "../components/JobProgressStrip";
import PageTransition from "../components/PageTransition";

export const metadata = {
  title: "Meridian — AI Hiring Bias Audit",
  description: "Audit AI hiring tools for demographic bias.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <div className="app">
          <Sidebar />
          <main className="main"><PageTransition>{children}</PageTransition></main>
        </div>
        <JobProgressStrip />
      </body>
    </html>
  );
}
