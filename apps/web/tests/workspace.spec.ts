import { expect, test, type Page } from "@playwright/test";

const row = (page: Page, id: string) => page.locator(`[data-case="${id}"]`);
const evidence = (page: Page) => page.getByRole("region", { name: "Chi tiết bằng chứng" });

async function openCase(page: Page, id: string) {
  await row(page, id).getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`#ho-so/${id}$`));
}

test("tổng quan dùng dữ liệu phiên, lọc và khôi phục danh sách khi quay lại", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Tổng quan vận hành" })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Điều hướng chính" });
  await expect(nav.getByRole("button", { name: "Tổng quan" })).toHaveAttribute("aria-current", "page");
  await nav.getByRole("button", { name: "Tổng quan" }).focus();
  await page.keyboard.press("ArrowDown");
  await expect(nav.getByRole("button", { name: "Hồ sơ cảnh báo" })).toBeFocused();
  await expect(nav.locator('[data-count="alerts"]')).toHaveText("5");
  await page.getByRole("button", { name: "Thu gọn thanh điều hướng" }).click();
  await expect(page.getByRole("button", { name: "Mở rộng thanh điều hướng" })).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Mở rộng thanh điều hướng" }).click();
  const response = await page.request.get("/api/v1/workspace");
  expect(response.ok()).toBe(true);
  const workspace = await response.json();
  const metrics = page.getByRole("region", { name: "Số liệu phiên hiện tại" });
  await expect(metrics.getByRole("button", { name: /Hồ sơ cảnh báo/ })).toContainText(String(workspace.alerts.length));
  await expect(metrics.getByRole("button", { name: /Cảnh báo mức cao/ }))
    .toContainText(String(workspace.alerts.filter((item: { severity: string }) => item.severity === "HIGH").length));
  await expect(metrics.getByRole("button", { name: /Hồ sơ đối chứng/ })).toContainText(String(workspace.controls.length));
  const order = workspace.alerts.sort((a: { score: number; as_of: string; id: string }, b: typeof a) =>
    b.score - a.score || Date.parse(b.as_of) - Date.parse(a.as_of) || a.id.localeCompare(b.id));
  await expect(page.locator(".case-id")).toHaveText(order.map((item: { id: string }) => item.id));
  const filterGroup = page.getByRole("group", { name: "Lọc hồ sơ" });
  await filterGroup.getByRole("button", { name: "Cảnh báo", exact: true }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(filterGroup.getByRole("button", { name: "Mức cao" })).toHaveAttribute("aria-pressed", "true");
  await metrics.getByRole("button", { name: /Cảnh báo mức cao/ }).click();
  await expect(page.locator("[data-case]")).toHaveCount(workspace.alerts.filter((item: { severity: string }) => item.severity === "HIGH").length);
  await nav.getByRole("button", { name: "Hồ sơ đối chứng" }).click();
  await page.getByRole("searchbox", { name: "Tìm hồ sơ" }).fill("C04");
  await expect(page.locator("[data-case]")).toHaveCount(1);
  const link = row(page, "C04").getByRole("link");
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Vì sao 0 điểm?" })).toBeVisible();
  await page.getByRole("link", { name: /Tổng quan vận hành/ }).click();
  await expect(page.getByRole("searchbox")).toHaveValue("C04");
  await expect(link).toBeFocused();
  await page.getByRole("searchbox").fill("khong-ton-tai");
  await expect(page.getByText("Không tìm thấy hồ sơ phù hợp.")).toBeVisible();
});

test("A01 truy vết, lọc phạm vi, mở bằng chứng và xuất SAR", async ({ page }) => {
  await page.goto("/");
  await openCase(page, "A01");
  await expect(page.locator(".graph-canvas canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "Theo quan hệ" }).click();
  await expect(page.getByRole("button", { name: "Theo quan hệ" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Theo luồng" }).click();
  await page.getByRole("button", { name: "Mở rộng đồ thị" }).click();
  await expect(page.getByRole("button", { name: "Thu gọn đồ thị" })).toHaveAttribute("aria-expanded", "true");
  await page.getByRole("button", { name: "Thu gọn đồ thị" }).click();

  await page.getByRole("button", { name: "Dùng câu hỏi gợi ý" }).click();
  await page.getByRole("button", { name: "Phân tích", exact: true }).click();
  await expect(page.locator(".plan-status")).toContainText("Câu hỏi mẫu");
  await expect(page.locator(".question-message")).toContainText("Truy vết tiền từ V001");
  const assistant = page.getByRole("complementary", { name: "Trợ lý điều tra" });
  const citation = assistant.getByRole("button", { name: "T102", exact: true }).first();
  await citation.click();
  await expect(evidence(page)).toContainText("14.500.000 VND");
  await expect(page.locator("#graph-selection")).toHaveText("Đang tô sáng T102");
  await expect(citation).toHaveAttribute("aria-pressed", "true");
  const graphWidth = () => page.locator(".graph-canvas").evaluate(canvas => canvas.clientWidth);
  const expandedAssistantWidth = await graphWidth();
  await assistant.getByRole("button", { name: "Thu gọn trợ lý" }).click();
  await expect(assistant.getByRole("button", { name: "Mở trợ lý" })).toBeFocused();
  await expect(citation).toBeHidden();
  await expect(page.locator("#graph-selection")).toBeVisible();
  expect(await graphWidth()).toBeGreaterThan(expandedAssistantWidth);
  await assistant.getByRole("button", { name: "Mở trợ lý" }).click();
  await expect(citation).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Xem dấu hiệu" }).click();
  await expect(page.getByRole("heading", { name: "Dấu hiệu trong 24 giờ" })).toBeFocused();
  await expect(page.locator(".findings .points-pos")).toContainText("+25 điểm");

  const branch = page.getByRole("combobox", { name: "Nhánh dòng tiền", exact: true });
  await branch.selectOption({ label: "V001 → M101 → M102 → M103 (T101 → T102 → T103)" });
  const branchEvidence = page.getByRole("group", { name: "Giao dịch theo thứ tự trong nhánh" });
  await expect(branchEvidence.getByRole("button")).toHaveText(["T101", "T102", "T103"]);
  await branchEvidence.getByRole("button", { name: "T102" }).click();
  await expect(evidence(page)).toContainText("14.500.000 VND");

  await page.getByLabel("Cửa sổ", { exact: true }).selectOption("72");
  await page.getByRole("button", { name: "Truy vết dòng tiền", exact: true }).click();
  await expect(page.locator(".plan-status")).toContainText("Thao tác trực tiếp");
  await expect(page.locator(".plan-status")).toContainText("72 giờ");
  await expect(branch).toHaveValue("");
  await expect(branchEvidence).toBeHidden();
  await expect(page.locator(".ids")).toContainText("T102");
  await expect(page.locator(".ids")).not.toContainText("T104");

  await page.getByRole("button", { name: "Vì sao loại T104?" }).click();
  const explanation = page.getByRole("region", { name: "Giải trình hồ sơ A01" });
  const excluded = explanation.getByRole("group", { name: "Vì sao T104 bị loại khỏi nhánh này?" });
  await expect(explanation).toContainText("trước khi M101 nhận tiền từ V001 qua T101");
  await excluded.getByRole("button", { name: "T104", exact: true }).click();
  await expect(evidence(page)).toBeFocused();
  await expect(evidence(page)).toContainText("M101 → M104");
  await expect(evidence(page)).toContainText("900.000 VND");
  await expect(evidence(page)).toContainText("Bằng chứng từ bản tóm tắt hồ sơ");
  for (const id of ["T101", "T102", "T103", "E101", "E102"]) {
    await explanation.getByRole("button", { name: id, exact: true }).first().click();
    await expect(evidence(page).locator("dt")).toContainText(id);
  }
  await expect(evidence(page)).toContainText("M103 → D007");

  await page.getByRole("button", { name: "Tạo bản nháp SAR" }).click();
  const report = page.getByRole("region", { name: "Bản nháp SAR" });
  await expect(report.locator(".report-sheet")).toBeVisible();
  await expect(report).toContainText("T102");
  await expect(report).not.toContainText("T104");
  await page.getByRole("button", { name: "Xem Markdown gốc" }).click();
  await expect(report.locator("pre")).toBeVisible();
  await expect(report.locator("pre")).toContainText("T102");
  await expect(report.locator("pre")).not.toContainText("T104");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Tải Markdown" }).click();
  expect((await download).suggestedFilename()).toBe("SAR-A01.md");
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".investigation-grid")).toBeHidden();
  await expect(report.locator(".report-sheet")).toBeVisible();
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(255, 255, 255)");

  await page.emulateMedia({ media: "screen" });
  await page.getByRole("link", { name: /Tổng quan vận hành/ }).click();
  await openCase(page, "A03");
  await expect(branch).toBeHidden();
  await page.getByRole("button", { name: "Truy vết dòng tiền", exact: true }).click();
  await branch.selectOption({ label: "M301 → M302 (T304)" });
  await branchEvidence.getByRole("button", { name: "T304" }).click();
  await expect(evidence(page)).toContainText("100.000 VND");
});

test("điện thoại soạn câu hỏi rồi mở bằng chứng và cạnh đã tô sáng", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce", colorScheme: "dark" });
  await page.goto("/#ho-so/A01");
  await page.getByRole("button", { name: "Trợ lý", exact: true }).click();
  const question = page.getByRole("textbox", { name: "Câu hỏi tiếng Việt" });
  const analyze = page.getByRole("button", { name: "Phân tích", exact: true });
  await expect(analyze).toBeDisabled();
  await question.fill("Dòng tiền\n".repeat(62));
  await expect(question).toHaveCSS("height", "144px");
  await expect(analyze).toBeDisabled();
  await expect(page.getByText("Câu hỏi vượt quá giới hạn ký tự.")).toHaveCount(1);
  await page.getByRole("button", { name: "Dùng câu hỏi gợi ý" }).click();
  await expect(question).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(analyze).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByRole("complementary", { name: "Trợ lý điều tra" })
    .getByRole("button", { name: "T102", exact: true }).first().click();
  await expect(evidence(page)).toBeFocused();
  await expect(evidence(page)).toContainText("14.500.000 VND");
  await page.getByRole("button", { name: "Xem trên đồ thị" }).click();
  await expect(page.locator("#graph-selection")).toHaveText("Đang tô sáng T102");
  await expect(page.locator("#graph-selection")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("giải trình C04 0 điểm ở 320px và quay về từng mã đã chọn", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 667 });
  await page.goto("/");
  await page.getByRole("button", { name: "Đối chứng", exact: true }).click();
  await openCase(page, "C04");
  await page.getByRole("button", { name: "Vì sao 0 điểm?" }).click();
  const explanation = page.getByRole("region", { name: "Giải trình hồ sơ C04" });
  await expect(explanation.getByRole("heading", { name: "Vì sao C04 được 0 điểm?" })).toBeVisible();
  await expect(explanation).toContainText("mỗi tài khoản dùng một thiết bị riêng");
  await page.getByRole("button", { name: "Thiết bị chung", exact: true }).click();

  for (const id of ["IC401", "IC402", "IC403", "EC401", "EC402", "EC403", "TC401"]) {
    const button = explanation.getByRole("button", { name: id, exact: true });
    await button.click();
    await expect(evidence(page).locator("dt")).toContainText(id);
    await expect(evidence(page)).toBeFocused();
    await expect(page.locator(".ids button")).toHaveCount(0);
    if (id === "TC401") await expect(evidence(page)).toContainText("350.000 VND");
    await page.getByRole("button", { name: "Quay về vị trí đã chọn" }).click();
    await expect(button).toBeFocused();
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("mô phỏng cập nhật tổng quan, cô lập phiên và cho mở hồ sơ sau khi tải lại", async ({ page, browser, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const other = await browser.newContext({ baseURL });
  try {
    const tab = await other.newPage();
    for (const item of [tab, page]) {
      await item.goto("/");
      await expect(item.locator("[data-case]")).toHaveCount(5);
    }
    await page.getByRole("button", { name: "Chạy mô phỏng" }).click();
    await expect(page.locator("[data-case]")).toHaveCount(6, { timeout: 8000 });
    const simulated = page.locator("[data-case]").filter({ hasText: "Mô phỏng" });
    await expect(simulated.locator(".case-score")).toContainText("45");
    await simulated.getByRole("link").click();
    await expect(page.locator(".score")).toHaveText("45/100");
    await page.reload();
    await expect(page.locator(".score")).toHaveText("45/100");
    await tab.reload();
    await expect(tab.locator("[data-case]")).toHaveCount(5);
    await page.getByRole("link", { name: /Tổng quan vận hành/ }).click();
    await page.getByRole("button", { name: "Đặt lại demo" }).click();
    await expect(page.locator("[data-case]")).toHaveCount(5);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  } finally {
    await other.close();
  }
});
