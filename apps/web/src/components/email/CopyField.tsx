import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

export type CopyFieldProps = {
  label: string;
  value: string;
  testId?: string;
};

export function CopyField({ label, value, testId }: CopyFieldProps): ReactElement {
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
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="text-mut">{label}:</span>
      <span data-testid={testId} className="font-mono text-fg select-all">
        {value}
      </span>
      <button
        type="button"
        onClick={handleCopy}
        className="border border-fg px-2 py-0.5 text-xs hover:bg-fg hover:text-bg cursor-pointer disabled:opacity-50"
      >
        Copy
      </button>
      {copied && <span className="text-ok font-mono text-xs">Copied</span>}
    </div>
  );
}
