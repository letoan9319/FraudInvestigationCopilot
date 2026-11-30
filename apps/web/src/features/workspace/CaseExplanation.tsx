import type { CaseView } from "../../api/client";

type Explanation = {
  title: string;
  text: string;
  evidenceIds: string[];
};

const explanations: Partial<Record<string, Explanation[]>> = {
  A01: [
    {
      title: "Nhánh dòng tiền theo thời gian",
      text: "Tiền đi từ V001 qua M101, M102 rồi đến M103. Ba giao dịch nối tiếp đúng chiều và thứ tự thời gian.",
      evidenceIds: ["T101", "T102", "T103"],
    },
    {
      title: "Vì sao T104 bị loại khỏi nhánh này?",
      text: "T104 chuyển tiền từ M101 đến M104 trước khi M101 nhận tiền từ V001 qua T101. Vì vậy, T104 không thể là chặng tiếp theo của dòng tiền xuất phát từ V001.",
      evidenceIds: ["T104", "T101"],
    },
    {
      title: "Dùng chung thiết bị · +25 điểm",
      text: "E101 và E102 ghi nhận hai tài khoản nhận tiền M102 và M103 cùng sử dụng thiết bị D007. Đây là dấu hiệu cần xác minh.",
      evidenceIds: ["E101", "E102"],
    },
  ],
  C04: [
    {
      title: "Vì sao C04 được 0 điểm?",
      text: "Ba tài khoản cùng truy cập từ IP của Wi-Fi quán cà phê, nhưng mỗi tài khoản dùng một thiết bị riêng. Trùng IP chỉ là ngữ cảnh mạng và không cộng điểm. Giao dịch TC401 không làm khớp quy tắc cảnh báo nào trong hồ sơ.",
      evidenceIds: ["IC401", "IC402", "IC403", "EC401", "EC402", "EC403", "TC401"],
    },
  ],
};

type Props = {
  summary: CaseView;
  selected?: string;
  disabled: boolean;
  onSelect: (id: string) => void;
};

export function CaseExplanation({ summary, selected, disabled, onSelect }: Props) {
  const evidenceIds = new Set(summary.evidence.map(event => event.id));
  const rows = explanations[summary.alert.id]?.filter(row => row.evidenceIds.every(id => evidenceIds.has(id)));
  if (!rows?.length) return null;

  return (
    <section className="case-explanation" aria-labelledby="case-explanation-title">
      <h3 id="case-explanation-title">Giải trình hồ sơ {summary.alert.id}</h3>
      <p className="explanation-scope">Dựa trên phạm vi tóm tắt mặc định của hồ sơ.</p>
      {rows.map(row => (
        <div className="finding" key={row.title}>
          <h4>{row.title}</h4>
          <p>{row.text}</p>
          <div className="finding-ids" role="group" aria-label={row.title}>
            {row.evidenceIds.map(id => (
              <button
                key={id}
                type="button"
                disabled={disabled}
                aria-controls="evidence-details"
                aria-pressed={selected === id}
                onClick={() => onSelect(id)}
              >
                {id}
              </button>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}
