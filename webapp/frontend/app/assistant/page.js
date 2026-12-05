import { redirect } from "next/navigation";

// Retired surface — the assistant is now an internal engine, not a page.
export default function AssistantRedirect() {
  redirect("/");
}
