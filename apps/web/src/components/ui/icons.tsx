import type { ReactElement } from "react";

// Journey icons: 24-unit stroke paths drawn in currentColor.
const PATHS = {
  home: ["M3 11 12 4l9 7", "M5 10v10h14V10"],
  bringIn: ["M12 3v12", "m7 10 5 5 5-5", "M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"],
  check: ["m3 7 2 2 4-4", "m3 17 2 2 4-4", "M13 6h8", "M13 12h8", "M13 18h8"],
  find: ["M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14z", "m21 21-4.3-4.3"],
  negotiate: ["M8 3 4 7l4 4", "M4 7h16", "m16 21 4-4-4-4", "M20 17H4"],
  approve: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "m8.5 12 2.5 2.5 4.5-5"],
  prove: ["m3 17 6-6 4 4 8-8", "M15 7h6v6"],
  records: ["M4 5h16v4H4z", "M4 13h16v6H4z"],
  settings: ["M4 7h10", "M18 7h2", "M4 17h4", "M12 17h8", "M16 5v4", "M10 15v4"],
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "size-[15px]" }: { name: IconName; className?: string }): ReactElement {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className={`shrink-0 fill-none stroke-current ${className}`}
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {PATHS[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
