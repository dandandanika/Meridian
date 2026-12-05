import { redirect } from "next/navigation";

// Retired surface — "Audit a model" now lives in the drawer on the Models page.
export default function TestModelRedirect() {
  redirect("/");
}
