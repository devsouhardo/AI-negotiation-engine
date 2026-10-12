import { useQueryClient } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { UploadFile } from "@/components/UploadFile";
import { isSpreadsheet } from "@/lib/documentPipeline";

export const Route = createFileRoute("/documents/upload")({
  component: UploadPage,
});

/** The drop box on its own; one spreadsheet goes on to mapping, as on the documents page. */
export function UploadPage(): ReactElement {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useEffect(() => {
    document.title = "Upload documents · APRON";
  }, []);

  return (
    <section aria-labelledby="upload-heading" className="max-w-4xl">
      <h1 id="upload-heading" className="text-lg font-semibold">
        Upload documents
      </h1>
      <p className="mt-0.5 text-xs text-mut">
        APRON reads each file and shows every step in{" "}
        <Link className="underline underline-offset-2 hover:text-fg" to="/documents">
          Documents
        </Link>
        .
      </p>
      <div className="mt-4">
        <UploadFile
          onCreated={(created, _message, batch) => {
            void queryClient.invalidateQueries({ queryKey: ["documents"] });
            if (batch === 1 && isSpreadsheet(created)) {
              void navigate({ to: "/documents/$id/map", params: { id: created.id } });
            }
          }}
        />
      </div>
    </section>
  );
}
