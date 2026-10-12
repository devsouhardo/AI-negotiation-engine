/** Border and text classes for an aria-pressed option button, used by /policy. */
export function pressedClass(pressed: boolean): string {
  return pressed ? "border-fg text-fg font-semibold" : "border-line text-mut";
}

/** One option of a segmented control (/setup's region and tax): the chosen one is filled white. */
export function segmentClass(pressed: boolean): string {
  return pressed ? "bg-fg font-semibold text-bg" : "text-mut hover:text-fg";
}
