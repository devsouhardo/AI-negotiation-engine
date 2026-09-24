import { useEffect } from "react";
import { createFileRoute } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { UploadFile } from "@/components/UploadFile";

export const Route = createFileRoute("/documents/upload")({
  component: UploadPage,
});

export function UploadPage(): ReactElement {
  useEffect(() => {
    document.title = "Upload document · APRON";
  }, []);

  const onCreated = (): void => undefined;

  return (
    <div className="p-4 text-sm">
      <h1 className="text-base font-semibold">Upload document</h1>
      <p className="mt-2 max-w-2xl text-xs text-mut">
        Files go browser to object storage via presigned PUT. The Document
        record is created after the upload succeeds. No file bytes pass through
        the API.
      </p>
      <div className="mt-5">
        <UploadFile onCreated={onCreated} />
      </div>
    </div>
  );
}
