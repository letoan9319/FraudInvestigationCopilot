import { expect, test } from "@playwright/test";

test("truy vết A01, chọn bằng chứng và xuất SAR", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Vào bản demo" }).click();
  await expect(page.locator(".inbox .case")).toHaveCount(5);
  await page.getByRole("button", { name: "Dùng câu hỏi gợi ý" }).click();
  await page.getByRole("button", { name: "Phân tích", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Câu hỏi mẫu");
  await page.locator(".ids").getByRole("button", { name: "T102" }).click();
  await expect(page.locator(".evidence")).toContainText("14.500.000 VND");
  await expect(page.locator(".ids")).not.toContainText("T104");
  await page.getByRole("button", { name: "Tạo bản nháp SAR" }).click();
  await expect(page.locator(".report pre")).toContainText("T102");
  await expect(page.locator(".report pre")).not.toContainText("T104");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Tải Markdown" }).click();
  expect((await download).suggestedFilename()).toBe("SAR-A01.md");
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".columns")).toBeHidden();
  await expect(page.locator(".report pre")).toBeVisible();
});

test("mô phỏng độc lập và reset trên màn hình hẹp", async ({ page, browser }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const other = await browser.newContext();
  try {
    const tab = await other.newPage();
    for (const p of [tab, page]) {
      await p.goto("http://127.0.0.1:18080");
      await p.getByRole("button", { name: "Vào bản demo" }).click();
      await expect(p.locator(".inbox .case")).toHaveCount(5);
    }
    await page.getByRole("button", { name: "Chạy mô phỏng" }).click();
    await expect(page.locator(".inbox .case")).toHaveCount(6, { timeout: 8000 });
    await expect(page.locator(".score")).toContainText("45");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await tab.reload();
    await tab.getByRole("button", { name: "Vào bản demo" }).click();
    await expect(tab.locator(".inbox .case")).toHaveCount(5);
    await page.getByRole("button", { name: "Đặt lại demo" }).click();
    await expect(page.locator(".inbox .case")).toHaveCount(5);
  } finally { await other.close(); }
});
