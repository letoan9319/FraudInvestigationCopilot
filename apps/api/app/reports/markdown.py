from datetime import timedelta, timezone

from ..contracts import CaseView, Plan, Report


def render(view: CaseView, plan: Plan) -> Report:
    alert = view.alert
    title = f"Bản nháp SAR · {alert.id}"
    local = timezone(timedelta(hours=7))

    def display_time(ts):
        return ts.astimezone(local).strftime("%d/%m/%Y %H:%M GMT+7")

    lines = [
        f"# {title}",
        "",
        "Bản nháp nội bộ · Dữ liệu giả lập · Chờ chuyên viên duyệt",
        "",
        f"## {alert.title}",
        view.reported_context,
        "",
        f"- Điểm ưu tiên toàn hồ sơ: {alert.score}/100 ({alert.severity})",
        f"- Phạm vi: {plan.intent}, gốc {plan.root_account_id}, {plan.window_hours} giờ",
        f"- Mốc phân tích: {display_time(alert.as_of)}",
        f"- Phiên bản dữ liệu và phiên điều tra: {view.snapshot_revision}",
        "- Bộ phát hiện: rules-v1. Phương thức tạo: mẫu từ bằng chứng đã truy vấn.",
        "",
        "## Dấu hiệu trong phạm vi",
    ]
    for finding in view.findings:
        lines.append(f"- {finding.text} (+{finding.points}) · {', '.join(finding.evidence_ids)}")
    if not view.findings:
        lines.append("Chưa thấy dấu hiệu phù hợp trong phạm vi đã chọn.")
    lines.extend(["", "## Trình tự sự kiện"])
    for e in view.evidence:
        amount = f" · {e.amount_vnd:,} VND".replace(",", ".") if e.amount_vnd is not None else ""
        context = " · Ngữ cảnh mạng, 0 điểm" if e.kind == "ip_event" else ""
        lines.append(
            f"- {display_time(e.ts)} · {e.id} · {e.label} · {' → '.join(e.entity_ids)}{amount}{context}"
        )
    if view.graph.truncated:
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
