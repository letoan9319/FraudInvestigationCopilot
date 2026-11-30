import { expect, test } from "@playwright/test";

test("ô chat tự giãn, dừng chờ và phản hồi với chế độ giảm chuyển động", async ({ page }) => {
  let release = () => {};
  const heldRequest = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/investigations", async route => {
    await heldRequest;
    await route.abort().catch(() => {});
  }, { times: 1 });
  try {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("button", { name: "Vào bản demo" }).click();
    const input = page.getByLabel("Câu hỏi tiếng Việt");
    const initialHeight = (await input.boundingBox())!.height;
    await input.fill("Dòng thứ nhất\nDòng thứ hai\nDòng thứ ba\nDòng thứ tư");
    expect((await input.boundingBox())!.height).toBeGreaterThan(initialHeight);
    await input.press("Shift+Enter");
    await expect(page.locator(".chat-turn")).toHaveCount(0);
    await input.press("Enter");
    await expect(page.getByText("Đang phân tích hồ sơ…", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Dừng chờ" })).toBeEnabled();
    expect(await page.locator(".chat-prompt").evaluate(form =>
      getComputedStyle(form, "::before").animationName)).toBe("none");
    await input.press("Escape");
    await expect(page.getByText("Đã dừng chờ phân tích.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Dừng chờ" })).toBeHidden();
  } finally {
    release();
  }
  await page.getByText("Thao tác nhanh", { exact: true }).click();
  await page.locator(".tool-list").getByRole("button", { name: "Truy vết dòng tiền" }).click();
  await expect(page.getByText(/Đã phân tích trong/)).toBeVisible();
  await expect(page.getByRole("status")).toHaveText(/Thao tác trực tiếp/);
});

test("truy vết A01, tuỳ chọn phạm vi, chọn bằng chứng và xuất SAR", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Vào bản demo" }).click();
  await expect(page.locator(".inbox .case")).toHaveCount(5);
  await expect(page.locator("#case-inspector")).toBeHidden();

  await page.getByRole("button", { name: "Dùng câu hỏi gợi ý" }).click();
  await page.getByRole("button", { name: "Phân tích", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Câu hỏi mẫu");
  await expect(page.locator("#case-inspector")).toBeHidden();
  await page.getByRole("button", { name: /Xem đồ thị và bằng chứng/ }).click();
  await expect(page.locator(".facts .points-pos")).toContainText("+25 điểm");

  const branch = page.getByLabel("Nhánh dòng tiền");
  await branch.selectOption({ label: "V001 → M101 → M102 → M103 (T101 → T102 → T103)" });
  const branchEvidence = page.getByRole("group", { name: "Giao dịch theo thứ tự trong nhánh" });
  await expect(branchEvidence.getByRole("button")).toHaveText(["T101", "T102", "T103"]);
  await branchEvidence.getByRole("button", { name: "T102" }).click();
  await expect(page.locator(".evidence")).toContainText("14.500.000 VND");
  await expect(page.locator(".ids")).not.toContainText("T104");

  await page.getByText("Thao tác nhanh", { exact: true }).click();
  await page.locator("#param-window").selectOption("72");
  await page.getByRole("button", { name: "Truy vết dòng tiền" }).click();
  await expect(page.getByRole("status")).toContainText("Thao tác trực tiếp");
  await expect(page.getByRole("status")).toContainText("72 giờ");
  await page.locator(".chat-turn").last().getByRole("button", { name: /Xem đồ thị và bằng chứng/ }).click();
  await expect(branch).toHaveValue("");
  await expect(branchEvidence).toBeHidden();
  await expect(page.locator(".ids")).toContainText("T102");
  await expect(page.locator(".ids")).not.toContainText("T104");
  await expect(page.locator(".chat-turn")).toHaveCount(2);
  await page.locator(".chat-turn").first().getByText(/Mã bằng chứng/).click();
  await page.locator(".chat-turn").first().getByRole("button", { name: "T102", exact: true }).click();
  await expect(page.locator(".evidence")).toContainText("14.500.000 VND");
  await page.locator(".chat-turn").last().getByRole("button", { name: /Xem đồ thị và bằng chứng/ }).click();
  await expect(page.getByRole("status")).toContainText("72 giờ");
  await page.getByRole("button", { name: "Ẩn chi tiết hồ sơ" }).click();
  await expect(page.locator("#case-inspector")).toBeHidden();
  await page.getByRole("button", { name: "Xem chi tiết hồ sơ" }).click();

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

  await page.emulateMedia({ media: "screen" });
  await page.locator(".inbox .case").filter({ hasText: "A03" }).click();
  await expect(branch).toBeHidden();
  await expect(page.locator(".chat-turn")).toHaveCount(0);
  await page.locator(".tool-list").getByRole("button", { name: "Truy vết dòng tiền" }).click();
  await page.getByRole("button", { name: /Xem đồ thị và bằng chứng/ }).click();
  await branch.selectOption({ label: "M301 → M302 (T304)" });
  await expect(branchEvidence.getByRole("button")).toHaveText(["T304"]);
  await branchEvidence.getByRole("button", { name: "T304" }).click();
  await expect(page.locator(".evidence")).toContainText("100.000 VND");
  await page.getByRole("button", { name: "Hội thoại mới" }).click();
  await expect(page.locator(".chat-case-id")).toHaveText("Hồ sơ A03");
  await expect(page.locator(".chat-turn")).toHaveCount(0);
  await expect(page.locator("#case-inspector")).toBeHidden();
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
    await page.getByRole("button", { name: "Đổi hồ sơ" }).click();
    await expect(page.locator(".inbox .case").first()).toBeVisible();
    await page.getByRole("button", { name: "Thu gọn" }).click();
    await page.getByText("Thao tác nhanh", { exact: true }).click();
    await page.locator(".tool-list").getByRole("button", { name: "Truy vết dòng tiền" }).click();
    await page.getByRole("button", { name: /Xem đồ thị và bằng chứng/ }).click();
    await page.getByLabel("Nhánh dòng tiền").selectOption("0");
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
