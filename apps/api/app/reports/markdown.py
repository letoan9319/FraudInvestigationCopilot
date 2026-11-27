from datetime import timedelta, timezone

from ..contracts import CaseView, Plan, Report


def _format_vnd(amount: int) -> str:
    return f"{amount:,} VND".replace(",", ".")


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def render(view: CaseView, plan: Plan) -> Report:
    alert = view.alert
    title = f"Bản nháp SAR · {alert.id}"
    local = timezone(timedelta(hours=7))

    def display_time(ts):
        return ts.astimezone(local).strftime("%d/%m/%Y %H:%M GMT+7")

    tx_events = [e for e in view.evidence if e.kind == "transaction"]
    device_events = [e for e in view.evidence if e.kind == "device_event"]
    ip_events = [e for e in view.evidence if e.kind == "ip_event"]
    total_transfer_vnd = sum(e.amount_vnd for e in tx_events if e.amount_vnd is not None)

    lines = [
        f"# {title}",
        "",
        "Bản nháp nội bộ · Dữ liệu giả lập · Chờ chuyên viên duyệt",
        "",
        f"## {alert.title}",
        view.reported_context,
        "",
        f"- Điểm ưu tiên toàn hồ sơ: {alert.score}/100 ({alert.severity})",
        f"- Phạm vi: {plan.intent}, gốc {plan.root_account_id}, {plan.window_hours} giờ, tối đa {plan.max_hops} bước",
        f"- Mốc phân tích: {display_time(alert.as_of)}",
        f"- Phiên bản dữ liệu và phiên điều tra: {view.snapshot_revision}",
        (
            f"- Tổng hợp phạm vi: {len(tx_events)} giao dịch ({_format_vnd(total_transfer_vnd)}), "
            f"{len(device_events)} sự kiện thiết bị, {len(ip_events)} sự kiện IP"
        ),
        "- Bộ phát hiện: rules-v1. Phương thức tạo: mẫu từ bằng chứng đã truy vấn.",
        "",
        "## Dấu hiệu trong phạm vi",
    ]
    for finding in view.findings:
        lines.append(f"- {finding.text} (+{finding.points}) · {', '.join(finding.evidence_ids)}")
    if not view.findings:
        lines.append("Chưa thấy dấu hiệu phù hợp trong phạm vi đã chọn.")

    lines.extend(
        [
            "",
            "## Trình tự sự kiện",
            "| Thời gian (GMT+7) | Mã | Loại sự kiện | Luồng thực thể | Chi tiết |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for e in view.evidence:
        if e.amount_vnd is not None:
            detail = _format_vnd(e.amount_vnd)
        elif e.kind == "ip_event":
            detail = "Ngữ cảnh mạng, 0 điểm"
        elif e.kind == "device_event":
            detail = "Ghi nhận thiết bị"
        else:
            detail = "—"
        flow = " → ".join(e.entity_ids)
        lines.append(
            f"| {_escape_cell(display_time(e.ts))} | {_escape_cell(e.id)} | "
            f"{_escape_cell(e.label)} | {_escape_cell(flow)} | {_escape_cell(detail)} |"
        )
    if not view.evidence:
        lines.append("| — | — | Không có sự kiện trong phạm vi | — | — |")
    if view.graph.truncated:
        lines.append("")
        lines.append("Đã giới hạn phạm vi kết quả.")

    lines.extend(
        [
            "",
            "## Việc cần xác minh",
            (
                "Đối chiếu giao dịch gốc và lời trình báo. "
                "Xác minh người sử dụng thiết bị trước khi bàn giao nhận định."
            ),
        ]
    )
    return Report(
        title=title,
        filename=f"SAR-{alert.id}.md",
        markdown="\n".join(lines) + "\n",
        evidence_ids=[e.id for e in view.evidence],
        snapshot_revision=view.snapshot_revision,
    )
