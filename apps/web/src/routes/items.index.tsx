import { createFileRoute } from "@tanstack/react-router";

import { ItemsPage } from "@/components/items/ItemsPage";

/** /items: the item list. /items/$id renders the same page with that item open beside the list. */
export const Route = createFileRoute("/items/")({
  component: ItemsPage,
});
