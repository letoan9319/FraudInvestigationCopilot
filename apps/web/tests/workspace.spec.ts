import { expect, test } from "@playwright/test";

test("truy vết A01, tuỳ chọn phạm vi, chọn bằng chứng và xuất SAR", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Vào bản demo" }).click();
  await expect(page.locator(".inbox .case")).toHaveCount(5);

  await page.getByRole("button", { name: "Dùng câu hỏi gợi ý" }).click();
  await page.getByRole("button", { name: "Phân tích", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Câu hỏi mẫu");
  await expect(page.locator(".facts .points-pos")).toContainText("+25 điểm");

  await page.locator(".ids").getByRole("button", { name: "T102" }).click();
  await expect(page.locator(".evidence")).toContainText("14.500.000 VND");
  await expect(page.locator(".ids")).not.toContainText("T104");

  await page.locator("#param-window").selectOption("72");
  await page.getByRole("button", { name: "Truy vết dòng tiền" }).click();
  await expect(page.getByRole("status")).toContainText("Thao tác trực tiếp");
  await expect(page.getByRole("status")).toContainText("72 giờ");
  await expect(page.locator(".ids")).toContainText("T102");
  await expect(page.locator(".ids")).not.toContainText("T104");

  await page.getByRole("button", { name: "Tạo bản nháp SAR" }).click();
  await expect(page.locator(".report .report-sheet")).toBeVisible();
  await expect(page.locator(".report")).toContainText("T102");
  await expect(page.locator(".report")).not.toContainText("T104");

  await page.getByRole("button", { name: "Xem Markdown gốc" }).click();
  await expect(page.locator(".report .report-md")).toContainText("T102");
  await expect(page.locator(".report .report-md")).not.toContainText("T104");
  await page.getByRole("button", { name: "Xem bản trình bày" }).click();
  await expect(page.locator(".report .report-sheet")).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Tải Markdown" }).click();
  expect((await download).suggestedFilename()).toBe("SAR-A01.md");

  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".columns")).toBeHidden();
  await expect(page.locator(".report")).toBeVisible();
  await expect(page.locator(".report .report-sheet")).toBeVisible();
  const bg = await page.evaluate(() => ({
    html: getComputedStyle(document.documentElement).backgroundColor,
    body: getComputedStyle(document.body).backgroundColor,
  }));
  expect(bg.html).toBe("rgb(255, 255, 255)");
  expect(bg.body).toBe("rgb(255, 255, 255)");
});

test("mô phỏng độc lập, giữ phiên khi reload và kiểm tra màn hình hẹp", async ({ page, browser }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const other = await browser.newContext();
  try {
    const tab = await other.newPage();
    for (const p of [tab, page]) {
      await p.goto("http://127.0.0.1:18080");
      await p.getByRole("button", { name: "Vào bản demo" }).click();
      await expect(p.locator(".inbox .case")).toHaveCount(5);
    }

    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.setViewportSize({ width: 320, height: 667 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.setViewportSize({ width: 390, height: 844 });

    await page.getByRole("button", { name: "Chạy mô phỏng" }).click();
    await expect(page.locator(".inbox .case")).toHaveCount(6, { timeout: 8000 });
    await expect(page.locator(".score")).toContainText("45");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

    // Reloading the second context restores its own 5-case session directly without re-entering.
    await tab.reload();
    await expect(tab.locator(".inbox .case")).toHaveCount(5);
    await expect(tab.getByRole("button", { name: "Vào bản demo" })).toBeHidden();

    await page.getByRole("button", { name: "Đặt lại demo" }).click();
    await expect(page.locator(".inbox .case")).toHaveCount(5);
  } finally {
    await other.close();
  }
});
