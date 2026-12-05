import { redirect } from "next/navigation";

// Methodology surface retired — the nav tab and in-app backlinks were removed. Any lingering
// deep-link falls back to Home.
export default function MethodologyRedirect() {
  redirect("/");
}
