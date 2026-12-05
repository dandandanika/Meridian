"use client";
import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import MeridianLogo from "./MeridianLogo";
import NavIcon, { SettingsIcon } from "./NavIcon";

const LINKS = [
  { href: "/", label: "Home", icon: "home", match: (p) => p === "/" },
  { href: "/models", label: "Models", icon: "models", match: (p) => p.startsWith("/models") || p.startsWith("/compare") },
  { href: "/test-cv", label: "Test a CV", icon: "test-cv", match: (p) => p.startsWith("/test-cv") },
];

export default function Sidebar() {
  const path = usePathname() || "/";
  const [open, setOpen] = useState(false);

  return (
    <>
      <div className="mobile-bar">
        <button className="hamburger" aria-label="Toggle navigation" aria-expanded={open}
          onClick={() => setOpen((o) => !o)}>Menu</button>
        <Link href="/" className="brand" onClick={() => setOpen(false)}>
          <MeridianLogo compact />
        </Link>
      </div>

      {open && <div className="overlay nav-overlay" onClick={() => setOpen(false)} />}

      <aside className={"sidebar" + (open ? " open" : "")}>
        <Link href="/" className="brand" onClick={() => setOpen(false)}>
          <MeridianLogo />
        </Link>
        <div className="section">Audit</div>
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} onClick={() => setOpen(false)}
            className={"navlink" + (l.match(path) ? " active" : "")} aria-current={l.match(path) ? "page" : undefined}>
            <NavIcon name={l.icon} />
            {l.label}
          </Link>
        ))}
        <div className="spacer" />
        <Link href="/settings" onClick={() => setOpen(false)}
          className={"navlink" + (path.startsWith("/settings") ? " active" : "")}>
          <SettingsIcon />
          Settings
        </Link>
        <div className="me">
          <span className="avatar">DK</span>
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 13, color: "var(--color-text-primary)", fontWeight: 500 }}>Danika</div>
            <div style={{ fontSize: 11.5, color: "var(--color-text-tertiary)" }}>Hiring team</div>
          </div>
        </div>
      </aside>
    </>
  );
}
