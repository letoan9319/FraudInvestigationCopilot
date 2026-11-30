import json
import re

from pydantic import ValidationError

from ..contracts import CaseView, Explanation, Plan
from .providers import ProviderError, parse_json_object
from .providers.deepseek import DeepSeekProvider

SOURCE_LIMIT = 24
SYSTEM_PROMPT = (
    "Giải thích kết quả điều tra bằng tiếng Việt dễ hiểu cho người mới. "
    "Chỉ dùng sự kiện trong dữ liệu JSON được cung cấp. Nêu ngắn gọn diễn biến, ý nghĩa hoặc điều cần xác minh. "
    "Phân biệt điều quan sát được với giả thuyết. Không kết luận gian lận, danh tính, quan hệ nhân quả "
    "hoặc rằng tiền thuộc cùng một nguồn. Thiết bị chung chỉ cho thấy có liên kết cần kiểm tra. "
    "Không viết mã, số tiền hoặc chữ số trong lời giải thích, giao diện sẽ hiển thị các chi tiết này. "
    "Mỗi ý dùng một hoặc hai câu và dẫn từ một đến năm mã nguồn thuộc chính ý đó. "
    'Trả đúng JSON dạng {"points":[{"text":"Câu giải thích.","evidence_ids":["S1"]}]}, tối đa ba ý.'
)


def explain(view: CaseView, plan: Plan, provider: DeepSeekProvider) -> Explanation:
    evidence = {item.id: item for item in view.evidence}
    priority_ids = (eid for finding in view.findings for eid in finding.evidence_ids if eid in evidence)
    ids = list(dict.fromkeys([*priority_ids, *evidence]))[:SOURCE_LIMIT]
    sources = {f"S{index}": eid for index, eid in enumerate(ids, 1)}
    excerpt = {
        "intent": plan.intent,
        "window_hours": plan.window_hours,
        "max_hops": plan.max_hops,
        "partial_evidence": view.graph.truncated or len(ids) < len(evidence),
        "findings": [finding.text for finding in view.findings],
        "evidence": {
            alias: {
                **event.model_dump(mode="json", exclude={"id", "entity_ids"}),
                "entity_ids": [re.sub(r"^L[a-f0-9]{12}-", "", key) for key in event.entity_ids],
            }
            for alias, eid in sources.items()
            for event in [evidence[eid]]
        },
    }
    raw = provider.complete_json(
        {
            "reasoning_effort": "high",
            "max_tokens": 2304,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(excerpt, ensure_ascii=False)},
            ],
        },
        timeout_s=22,
    )
    try:
        result = Explanation.model_validate(parse_json_object(raw))
    except ValidationError as exc:
        raise ProviderError("Explanation did not match the response contract") from exc
    for point in result.points:
        if not point.text.strip() or any(ch.isdigit() for ch in point.text):
            raise ProviderError("Explanation contained an unsupported numeric claim")
        if not sources.keys() >= set(point.evidence_ids):
            raise ProviderError("Explanation cited evidence outside the provided selection")
        point.evidence_ids = list(dict.fromkeys(sources[alias] for alias in point.evidence_ids))
    return result
