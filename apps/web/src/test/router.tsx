import {
  RouterContextProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

/** A router with no screens, starting at `path`; tests read `router.state.location` after a click. */
export function testRouter(path = "/") {
  return createRouter({
    routeTree: createRootRoute(),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
}

/**
 * Renders `ui` inside a router without rendering any route, so its `Link`s get real hrefs
 * and a click moves the router's memory history instead of reloading the page.
 */
export function withRouter(ui: ReactNode, router = testRouter()): ReactElement {
  return <RouterContextProvider router={router}>{ui}</RouterContextProvider>;
}

/** `withRouter` as a Testing Library `wrapper`, so `rerender` keeps the same router. */
export function routerWrapper(router = testRouter()) {
  return function RouterWrapper({ children }: { children: ReactNode }): ReactElement {
    return withRouter(children, router);
  };
}
