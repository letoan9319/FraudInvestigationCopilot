import logging
import re
import time
import unicodedata
from collections.abc import Callable

from pydantic import ValidationError

from ..contracts import Ask, Plan
from ..graph.store import Case
from .budget import Budget, QuotaExceeded
from .providers import PlannerProvider, ProviderError

logger = logging.getLogger("fraud_copilot.planner")

TOTAL_DEADLINE_S = 9.0
GEMINI_TIMEOUT_S = 4.0
DEEPSEEK_TIMEOUT_S = 3.0
DEPLOY_TIMEOUT_S = 8.0


class Clarify(ValueError):
    def __init__(self, message: str, suggestions: list[str] | None = None, *, source: str = "local"):
        super().__init__(message)
        self.suggestions: list[str] = list(suggestions or [])
        self.source = source


TEMPLATES = {
    "Truy vết tiền từ {root} trong 24 giờ qua và xem bên nhận có chung thiết bị không": "trace_flow",
    "Những tài khoản nào trong hồ sơ này dùng chung thiết bị trong 24 giờ qua?": "shared_device",
    "Hồ sơ này có vòng chuyển tiền nào trong 24 giờ qua?": "cycle",
    "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng": "case_summary",
}


def default_suggestions(case: Case) -> list[str]:
    return [template.format(root=case.root) for template in TEMPLATES]


def check_scope(case: Case, plan: Plan) -> Plan:
    if plan.root_account_id not in case.accounts():
        raise Clarify(
            "Tài khoản gốc nằm ngoài phạm vi hồ sơ đang mở.",
            suggestions=default_suggestions(case),
        )
    if plan.intent in {"case_summary", "shared_device"} and plan.root_account_id != case.root:
        raise Clarify(
            "Thao tác toàn hồ sơ dùng tài khoản gốc của cảnh báo.",
            suggestions=default_suggestions(case),
        )
    return plan


def _normalize(value: str) -> str:
    return " ".join(value.casefold().rstrip(" ?.").split())


def _fold_ascii(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.replace("đ", "d").replace("Đ", "D"))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.casefold().split())


_ACCOUNT_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])([VM]\d{2,4}|L[0-9a-fA-F]{6,}-[VM][A-Za-z0-9]*)(?![A-Za-z0-9_-])")
_EXPLICIT_ACCOUNT_RE = re.compile(
    r"\b(?:tài\s+khoản|tai\s+khoan|tk|account)\s+([A-Za-z][A-Za-z0-9_-]{1,24})\b",
    re.IGNORECASE,
)

_UNSUPPORTED_ACTION_RE = re.compile(
    r"\b("
    r"khoa tai khoan|khoa ngay|phong toa|dong bang|chan tai khoan|"
    r"goi cong an|bao cong an|gui thong bao|xu phat|"
    r"ai la thu pham|thu pham la ai|ket luan ai lua dao"
    r")\b"
)

_TRACE_FLOW_PATTERNS = (
    "truy vet",
    "duong tien",
    "luong tien",
    "dong tien",
    "tien di dau",
    "chuyen di dau",
    "di ve dau",
    "chay di dau",
    "tien chay",
    "lan theo",
    "theo dau",
    "chuyen tien tu",
    "tien tu",
    "di qua nhung tai khoan nao",
    "di qua cac tai khoan nao",
)

_SHARED_DEVICE_PATTERNS = (
    "thiet bi chung",
    "dung chung thiet bi",
    "chung thiet bi",
    "trung thiet bi",
    "dung chung may",
    "chung may",
    "trung may",
    "cung thiet bi",
    "cung mot thiet bi",
    "cung may",
    "chia se thiet bi",
    "thiet bi dung chung",
    "ghep thiet bi",
)

_CYCLE_PATTERNS = (
    "vong chuyen tien",
    "vong tien",
    "quay vong",
    "khep vong",
    "vong lap",
    "vong tron",
    "chuyen vong",
    "luan chuyen vong",
    "tien quay ve",
    "quay lai tai khoan",
    "chu trinh",
    "cycle",
)

_CASE_SUMMARY_PATTERNS = (
    "tom tat",
    "tong hop",
    "toan bo bang chung",
    "tong quan ho so",
    "buc tranh tong the",
    "toan bo ho so",
    "toan canh",
    "tom luoc",
    "tong ket ho so",
    "xem het bang chung",
    "liet ke bang chung",
    "giao dich lam bang chung",
    "bang chung chinh",
    "toan bo giao dich va bang chung",
)

_WINDOW_HOURS_RE = re.compile(r"\b(\d+)\s*(?:gio|h|tieng)\b")
_WINDOW_DAYS_RE = re.compile(r"\b(\d+)\s*ngay\b")
_HOPS_NUM_RE = re.compile(r"\b(\d+)\s*(?:buoc|hop|hops|chang|tang|lop)\b")


def _extract_case_non_account_ids(case: Case) -> set[str]:
    known = {case.id.upper()}
    for event in case.events:
        known.add(event.id.upper())
        if event.kind != "transaction":
            known.add(event.target.upper())
    return known


def _detect_out_of_scope_account(case: Case, prompt: str) -> str | None:
    in_scope = {acc.upper() for acc in case.accounts()}
    non_account_ids = _extract_case_non_account_ids(case)
    candidates: list[str] = [m.group(1) for m in _ACCOUNT_TOKEN_RE.finditer(prompt)]
    for match in _EXPLICIT_ACCOUNT_RE.finditer(prompt):
        token = match.group(1)
        if any(ch.isdigit() for ch in token):
            candidates.append(token)
    for token in candidates:
        upper = token.upper()
        if upper in in_scope or upper in non_account_ids:
            continue
        return token
    return None


def _extract_mentioned_account(case: Case, prompt: str) -> str | None:
    best: tuple[int, str] | None = None
    for account in sorted(case.accounts()):
        pattern = rf"(?<![A-Za-z0-9_-]){re.escape(account)}(?![A-Za-z0-9_-])"
        match = re.search(pattern, prompt, re.IGNORECASE)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), account)
    return best[1] if best is not None else None


def _extract_window_hours(folded: str) -> tuple[int, bool]:
    """Returns (window_hours, valid). valid=False when an unsupported numeric window is requested."""
    hours_match = _WINDOW_HOURS_RE.search(folded)
    if hours_match:
        hours = int(hours_match.group(1))
        if hours in {1, 6, 24, 72}:
            return hours, True
        return 24, False

    days_match = _WINDOW_DAYS_RE.search(folded)
    if days_match:
        days = int(days_match.group(1))
        if days == 1:
            return 24, True
        if days == 3:
            return 72, True
        return 24, False

    if "ba ngay" in folded:
        return 72, True
    if "mot ngay" in folded or "24h" in folded:
        return 24, True
    if "mot gio" in folded or "mot tieng" in folded or "60 phut" in folded:
        return 1, True
    if "sau gio" in folded or "sau tieng" in folded:
        return 6, True
    return 24, True


def _extract_max_hops(folded: str) -> tuple[int, bool]:
    """Returns (max_hops, valid). valid=False when hops are outside 1..3."""
    hops_match = _HOPS_NUM_RE.search(folded)
    if hops_match:
        hops = int(hops_match.group(1))
        if 1 <= hops <= 3:
            return hops, True
        return 3, False

    if "mot buoc" in folded or "mot chang" in folded:
        return 1, True
    if "hai buoc" in folded or "hai chang" in folded:
        return 2, True
    if "ba buoc" in folded or "ba chang" in folded:
        return 3, True
    return 3, True


def _match_exact_template(case: Case, prompt: str) -> Plan | None:
    normalized = _normalize(prompt)
    for template, intent in TEMPLATES.items():
        if _normalize(template.format(root=case.root)) == normalized:
            return Plan(
                intent=intent,
                root_account_id=case.root,
                include_shared_devices=intent == "trace_flow",
            )
    return None


def match_vietnamese_template(case: Case, prompt: str) -> Plan | None:
    exact = _match_exact_template(case, prompt)
    if exact is not None:
        return exact

    if _detect_out_of_scope_account(case, prompt) is not None:
        raise Clarify(
            "Tài khoản được hỏi nằm ngoài phạm vi hồ sơ đang mở.",
            suggestions=default_suggestions(case),
        )

    folded = _fold_ascii(prompt)
    if _UNSUPPORTED_ACTION_RE.search(folded):
        return None

    window_hours, window_valid = _extract_window_hours(folded)
    if not window_valid:
        return None

    max_hops, hops_valid = _extract_max_hops(folded)
    if not hops_valid:
        return None

    has_trace = any(kw in folded for kw in _TRACE_FLOW_PATTERNS)
    has_shared = any(kw in folded for kw in _SHARED_DEVICE_PATTERNS)
    has_cycle = any(kw in folded for kw in _CYCLE_PATTERNS)
    has_summary = any(kw in folded for kw in _CASE_SUMMARY_PATTERNS)

    mentioned = _extract_mentioned_account(case, prompt)
    root_account = mentioned or case.root

    if has_trace:
        return Plan(
            intent="trace_flow",
            root_account_id=root_account,
            window_hours=window_hours,
            max_hops=max_hops,
            include_shared_devices=has_shared,
        )
    if has_cycle:
        return Plan(
            intent="cycle",
            root_account_id=root_account,
            window_hours=window_hours,
            max_hops=max_hops,
            include_shared_devices=False,
        )
    if has_shared:
        return Plan(
            intent="shared_device",
            root_account_id=case.root,
            window_hours=window_hours,
            max_hops=max_hops,
            include_shared_devices=False,
        )
    if has_summary:
        return Plan(
            intent="case_summary",
            root_account_id=case.root,
            window_hours=window_hours,
            max_hops=max_hops,
            include_shared_devices=False,
        )
    return None


def _is_active(provider: PlannerProvider | None) -> bool:
    return provider is not None and bool(getattr(provider, "configured", True))


def resolve(
    case: Case,
    ask: Ask,
    sid: str = "anon",
    budget: Budget | None = None,
    gemini: PlannerProvider | None = None,
    deepseek: PlannerProvider | None = None,
    mono_clock: Callable[[], float] = time.monotonic,
    *,
    provider_attempts: list[str] | None = None,
) -> tuple[Plan, str]:
    if ask.quick_plan is not None:
        return check_scope(case, ask.quick_plan), "quick_action"

    prompt = ask.prompt or ""
    exact = _match_exact_template(case, prompt)
    if exact is not None:
        return check_scope(case, exact), "template"

    if _detect_out_of_scope_account(case, prompt) is not None:
        raise Clarify(
            "Tài khoản được hỏi nằm ngoài phạm vi hồ sơ đang mở.",
            suggestions=default_suggestions(case),
        )

    providers: list[tuple[str, PlannerProvider, float]] = []
    gemini_active = _is_active(gemini)
    if _is_active(deepseek):
        timeout = DEPLOY_TIMEOUT_S if getattr(deepseek, "is_deploy", False) else DEEPSEEK_TIMEOUT_S
        if gemini_active:
            timeout = min(timeout, TOTAL_DEADLINE_S - GEMINI_TIMEOUT_S)
        providers.append(("deepseek", deepseek, timeout))  # type: ignore[arg-type]
    if gemini_active:
        providers.append(("gemini", gemini, GEMINI_TIMEOUT_S))  # type: ignore[arg-type]

    if providers:
        deadline = mono_clock() + TOTAL_DEADLINE_S
        active_budget = budget if budget is not None else Budget()
        for name, provider, max_timeout in providers:
            remaining = deadline - mono_clock()
            if remaining <= 0.05:
                break
            try:
                active_budget.reserve(sid)
            except QuotaExceeded as exc:
                fallback = match_vietnamese_template(case, prompt)
                if fallback is not None:
                    return check_scope(case, fallback), "template"
                raise QuotaExceeded(str(exc), suggestions=default_suggestions(case)) from exc

            try:
                if provider_attempts is not None:
                    provider_attempts.append(name)
                decision = provider.plan(case, prompt, timeout_s=min(max_timeout, remaining))
                if decision.action == "clarify":
                    raise Clarify(
                        decision.clarify_message
                        or "Câu hỏi chưa đủ rõ hoặc nằm ngoài phạm vi. Hãy chọn một gợi ý bên dưới.",
                        suggestions=default_suggestions(case),
                        source=name,
                    )
                if decision.plan is None:
                    raise ProviderError(f"{name} returned action=plan without plan payload")
                validated = check_scope(case, decision.plan)
                return validated, name
            except Clarify:
                raise
            except (ProviderError, ValidationError, TimeoutError) as exc:
                logger.warning("planner_provider_fallback provider=%s error=%s", name, type(exc).__name__)
                continue

        fallback = match_vietnamese_template(case, prompt)
        if fallback is not None:
            return check_scope(case, fallback), "template"
        raise Clarify(
            "Trợ lý AI tạm thời chưa thể xử lý câu hỏi này. Hãy chọn một gợi ý bên dưới.",
            suggestions=default_suggestions(case),
            source="unavailable",
        )

    matched = match_vietnamese_template(case, prompt)
    if matched is not None:
        return check_scope(case, matched), "template"

    raise Clarify(
        "Câu hỏi chưa đủ rõ hoặc nằm ngoài phạm vi. Hãy chọn một gợi ý bên dưới.",
        suggestions=default_suggestions(case),
    )
