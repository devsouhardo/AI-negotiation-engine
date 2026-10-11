/** Button looks from the approved mock; use on <button> and <Link> alike. */
export type ButtonVariant = "primary" | "secondary" | "need" | "danger" | "ghost";

const BASE =
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-xs transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40";

const VARIANT: Record<ButtonVariant, string> = {
  primary: "bg-fg font-semibold text-bg hover:bg-fg/85",
  secondary: "border border-line text-fg hover:border-fg",
  need: "bg-need font-semibold text-bg hover:bg-need/85",
  danger: "border border-bad/40 text-bad hover:border-bad",
  ghost: "text-mut hover:text-fg",
};

export function buttonClass(variant: ButtonVariant = "secondary", size: "sm" | "md" = "md"): string {
  return `${BASE} ${VARIANT[variant]} ${size === "sm" ? "px-2.5 py-1" : "px-3 py-1.5"}`;
}
