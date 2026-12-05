"use client";
import { usePathname } from "next/navigation";

// Replays a short fade/slide-in whenever the route changes. Keying the wrapper on the pathname
// remounts it on navigation, which restarts the CSS animation. The animation resolves to
// `transform:none`, so it won't interfere with the sticky page header once it settles.
export default function PageTransition({ children }) {
  const path = usePathname();
  return <div key={path} className="page-transition">{children}</div>;
}
