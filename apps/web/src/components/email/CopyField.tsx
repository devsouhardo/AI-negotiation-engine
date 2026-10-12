import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";

/** Copies `value` to the clipboard, with a fallback where the Clipboard API is missing, and says "Copied". */
export function CopyButton({ value, label = "Copy" }: { value: string; label?: string }): ReactElement {
  const [copied, setCopied] = useState(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timeoutRef.current !== null) {
        clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  const triggerSuccess = () => {
    setCopied(true);
    timeoutRef.current = setTimeout(() => {
      setCopied(false);
      timeoutRef.current = null;
    }, 2000);
  };

  const fallback = () => {
    if (typeof document === "undefined") return;
    try {
      const textarea = document.createElement("textarea");
      textarea.value = value;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.left = "-9999px";
      document.body.appendChild(textarea);
      textarea.select();
      // eslint-disable-next-line @typescript-eslint/no-deprecated
      const ok = document.execCommand("copy");
      document.body.removeChild(textarea);
      if (ok) {
        triggerSuccess();
      }
    } catch {
      // ignore
    }
  };

  const handleCopy = () => {
    if (timeoutRef.current !== null) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }

    const clipboard: Clipboard | undefined = (navigator as { clipboard?: Clipboard }).clipboard;

    if (clipboard) {
      clipboard
        .writeText(value)
        .then(() => {
          triggerSuccess();
        })
        .catch(() => {
          fallback();
        });
    } else {
      fallback();
    }
  };

  return (
    <>
      <button type="button" onClick={handleCopy} className={buttonClass("secondary", "sm")}>
        {label}
      </button>
      {copied && <span className="font-mono text-xs text-ok">Copied</span>}
    </>
  );
}

export type CopyFieldProps = {
  label: string;
  value: string;
  testId?: string;
};

/** "Label: value [Copy]" on one line, e.g. the forwarding address in the documents header. */
export function CopyField({ label, value, testId }: CopyFieldProps): ReactElement {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="text-mut">{label}:</span>
      <span data-testid={testId} className="font-mono text-fg select-all">
        {value}
      </span>
      <CopyButton value={value} />
    </div>
  );
}
