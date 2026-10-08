/** Border and text classes for an aria-pressed option button, shared by /setup and /policy. */
export function pressedClass(pressed: boolean): string {
  return pressed ? "border-fg text-fg font-semibold" : "border-line text-mut";
}
