import { createFileRoute } from "@tanstack/react-router";

import { ItemsPage } from "@/components/items/ItemsPage";

/**
 * /items/$id: the Items page with this item selected. Same component as /items, so moving
 * between them keeps the list's search and filter; a phone shows the record alone.
 */
export const Route = createFileRoute("/items/$id")({
  component: ItemsPage,
});
