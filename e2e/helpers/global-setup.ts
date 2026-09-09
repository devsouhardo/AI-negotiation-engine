import { refuseProduction } from "./guard";
import { ensureSessions } from "./session";
import { env } from "./env";

// Runs once before the suite: refuse production, check the stack is seeded, mint one real session per role.
export default async function globalSetup(): Promise<void> {
  await refuseProduction();
  const seed = await fetch(`${env.apiUrl}/testing/seed-status`);
  if (!seed.ok) throw new Error(`e2e: /testing/seed-status returned ${seed.status}; run make seed against this stack first`);
  const status = (await seed.json()) as { seeded: boolean; tenant?: string };
  if (!status.seeded) throw new Error("e2e: stack is not seeded with the Harbor Fresh Foods dataset; run make seed");
  await ensureSessions();
}
