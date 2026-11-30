import type { Explanation, Investigation } from "../../api/client";
import { ThinkingStatus } from "./ThinkingStatus";
import { displayId } from "../../displayId";

const planSources: Record<Investigation["plan_source"], string> = {
  gemini: "AI · Gemini",
  deepseek: "AI · DeepSeek",
  template: "Câu hỏi mẫu",
  quick_action: "Thao tác trực tiếp",
};

function Citations({ ids, disabled, onEvidence }: {
  ids: string[];
  disabled: boolean;
  onEvidence: (id: string) => void;
}) {
  return <div className="finding-ids">
    {ids.map(id => (
      <button key={id} type="button" disabled={disabled} onClick={() => onEvidence(id)}>
        {displayId(id)}
      </button>
    ))}
  </div>;
}

export function InvestigationAnswer({ investigation, active, disabled, canExplain, explaining,
  explanation, explanationElapsedMs, explanationError, onExplain, onEvidence, onOpen }: {
  investigation: Investigation;
  active: boolean;
  disabled: boolean;
  canExplain: boolean;
  explaining?: boolean;
  explanation?: Explanation;
  explanationElapsedMs?: number;
  explanationError?: string;
  onExplain: () => void;
  onEvidence: (id: string) => void;
  onOpen: () => void;
}) {
  const { plan, result } = investigation;
  const transfers = result.evidence.filter(event => event.kind === "transaction").length;
  const count = result.evidence.length;
  const paths = result.trace_paths?.length ?? 0;
  const cited = [...new Set(result.findings.flatMap(finding => finding.evidence_ids))];

  return <>
    <p className="chat-meta" role={active ? "status" : undefined}>
      {planSources[investigation.plan_source]} · {plan.window_hours} giờ · {displayId(plan.root_account_id)}
    </p>
    <div className="answer-overview">
      {count === 0 ? <p>Chưa tìm thấy sự kiện phù hợp trong phạm vi này.</p> : (
        <p>
          {paths > 0 ? (
            <>Tìm thấy <strong>{paths} nhánh dòng tiền</strong> với <strong>{transfers} giao dịch</strong>.</>
          ) : <>Có <strong>{count} sự kiện</strong> để đối chiếu{transfers ? `, gồm ${transfers} giao dịch` : ""}.</>}
        </p>
      )}
      {result.findings.length > 0 && (
        <ul className="chat-findings">
          {result.findings.map(finding => <li key={finding.rule}>{finding.text}</li>)}
        </ul>
      )}
      {result.graph.truncated && <small>Kết quả đã được rút gọn theo giới hạn hiển thị.</small>}
    </div>

    {explaining && <ThinkingStatus task="explanation" />}
    {explanation && (
      <section className="deep-explanation" aria-label="Diễn giải AI">
        <h4>Diễn giải AI</h4>
        <ThinkingStatus task="explanation" elapsedMs={explanationElapsedMs} />
        {explanation.points.map((point, index) => (
          <div key={index}>
            <p>{point.text}</p>
            <Citations ids={point.evidence_ids} disabled={disabled} onEvidence={onEvidence} />
          </div>
        ))}
      </section>
    )}
    {explanationError && <p className="explanation-error" role="alert">{explanationError}</p>}
    <div className="answer-actions">
      {canExplain && count > 0 && !explanation && (
        <button type="button" className="primary" disabled={disabled} onClick={onExplain}>
          {explaining ? "Đang giải thích…" : explanationError ? "Thử giải thích lại" : "Giải thích sâu"}
        </button>
      )}
      <button type="button" disabled={disabled} onClick={onOpen}>
        Xem đồ thị và bằng chứng ({count})
      </button>
    </div>
    {cited.length > 0 && (
      <details className="answer-citations">
        <summary>Mã bằng chứng ({cited.length})</summary>
        <Citations ids={cited} disabled={disabled} onEvidence={onEvidence} />
      </details>
    )}
  </>;
}
