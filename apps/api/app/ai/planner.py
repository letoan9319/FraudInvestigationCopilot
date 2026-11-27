from ..contracts import Ask, Plan
from ..graph.store import Case


class Clarify(ValueError):
    pass


TEMPLATES = {
    "Truy vết tiền từ {root} trong 24 giờ qua và xem bên nhận có chung thiết bị không": "trace_flow",
    "Những tài khoản nào trong hồ sơ này dùng chung thiết bị trong 24 giờ qua?": "shared_device",
    "Hồ sơ này có vòng chuyển tiền nào trong 24 giờ qua?": "cycle",
    "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng": "case_summary",
}


def check_scope(case: Case, plan: Plan) -> Plan:
    if plan.root_account_id not in case.accounts():
        raise Clarify("Tài khoản gốc nằm ngoài phạm vi hồ sơ đang mở.")
    if plan.intent in {"case_summary", "shared_device"} and plan.root_account_id != case.root:
        raise Clarify("Thao tác toàn hồ sơ dùng tài khoản gốc của cảnh báo.")
    return plan


def resolve(case: Case, ask: Ask) -> tuple[Plan, str]:
    if ask.quick_plan is not None:
        return check_scope(case, ask.quick_plan), "quick_action"

    def normalize(value: str) -> str:
        return " ".join(value.casefold().rstrip(" ?.").split())

    for template, intent in TEMPLATES.items():
        if normalize(template.format(root=case.root)) == normalize(ask.prompt or ""):
            plan = Plan(
                intent=intent, root_account_id=case.root, include_shared_devices=intent == "trace_flow"
            )
            return check_scope(case, plan), "template"
    raise Clarify("Chế độ mẫu hỗ trợ các câu gợi ý. Hãy chọn một thao tác bên dưới.")
