import Image from "next/image";
import logo from "../images/meridian-logo.svg";

/** Meridian wordmark — SVG with burgundy period accent baked in. */
export default function MeridianLogo({ compact = false }) {
  return (
    <Image
      src={logo}
      alt="Meridian"
      width={compact ? 120 : 168}
      height={compact ? 38 : 54}
      className={compact ? "brand-logo brand-logo--compact" : "brand-logo"}
      priority
      unoptimized
    />
  );
}
