import { expect, test } from "@playwright/test";

const MIXED = "Which of our critical ICT providers have no exit plan, and what does DORA require?";

test("mixed question: agent steps, SQL shown, clickable citations", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText(/pas un conseil juridique/)).toBeVisible();

  await page.getByLabel("Question posée par").selectOption("alice.compliance@example.com");
  await page.getByRole("textbox").fill(MIXED);
  await page.getByRole("button", { name: "Envoyer" }).click();

  // Agent steps: routed to texts + register, chunks retrieved, SQL executed.
  const steps = page.getByRole("list", { name: "Étapes" });
  await expect(steps.getByText(/textes \+ registre/)).toBeVisible();
  await expect(steps.locator('[data-state="done"]')).toHaveCount(4);

  // The SQL that ran (validated, LIMIT enforced) and its result on the synthetic register.
  await expect(page.getByTestId("executed-sql")).toContainText("LIMIT 100");
  await expect(page.getByRole("cell", { name: /NimbusCloud/ })).toBeVisible();

  // The answer cites a source; its chip opens the cited text.
  await expect(page.getByTestId("answer")).toBeVisible();
  const chip = page
    .getByRole("article")
    .getByRole("button", { name: /·|Art\./ })
    .filter({ hasNotText: "Register" })
    .first();
  await chip.click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("same question, user outside the register readers: no SQL", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Question posée par").selectOption("carol.analyst@example.com");
  await page.getByRole("textbox").fill(MIXED);
  await page.getByRole("button", { name: "Envoyer" }).click();

  await expect(page.getByText(/ne peut pas interroger le registre/)).toBeVisible();
  await expect(page.getByTestId("answer")).toBeVisible();
  await expect(page.getByTestId("sql-panel")).toHaveCount(0);
});

test("a greeting gets a reply about RegLens, with no source and no SQL", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("textbox").fill("Bonjour, que peux-tu faire ?");
  await page.getByRole("button", { name: "Envoyer" }).click();

  await expect(page.getByTestId("answer")).toContainText("RegLens");
  await expect(page.getByRole("list", { name: "Étapes" }).getByText(/conversation/)).toBeVisible();
  await expect(page.getByTestId("sql-panel")).toHaveCount(0);
});
