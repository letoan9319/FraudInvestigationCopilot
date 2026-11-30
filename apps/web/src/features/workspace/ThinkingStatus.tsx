/* Lucian UX/UI Prompt #453 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#453 */
import "./chat-effects.css";

const duration = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 });

export function ThinkingStatus({ task, elapsedMs }: {
  task: "analysis" | "explanation";
  elapsedMs?: number;
}) {
  if (elapsedMs === undefined) {
    return <p className="chat-thinking" data-waiting="true">
      {task === "analysis" ? "Đang phân tích hồ sơ…" : "Đang giải thích sâu…"}
    </p>;
  }

  const seconds = elapsedMs / 1000;
  const elapsed = seconds < 0.1 ? "dưới 0,1 giây" : `${duration.format(seconds)} giây`;
  return <p className="chat-thinking" data-waiting="false">
    {task === "analysis" ? "Đã phân tích" : "Đã giải thích"} trong {elapsed}
  </p>;
}
