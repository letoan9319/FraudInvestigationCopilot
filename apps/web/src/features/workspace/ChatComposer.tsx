/* Lucian UX/UI Prompt #452 · MIT License (c) 2026 Seokwoooo · https://lucianlabs.dev/uxui-prompt/#452 */
import type { Ref } from "react";
import "./chat-effects.css";

export function ChatComposer({ value, onChange, onSubmit, onStop, inputRef, mode, disabled, readOnly, pending }: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  inputRef: Ref<HTMLTextAreaElement>;
  mode: string;
  disabled: boolean;
  readOnly: boolean;
  pending: boolean;
}) {
  const ready = !disabled && Boolean(value.trim());

  return (
    <form className="chat-prompt" data-pending={pending} onSubmit={event => {
      event.preventDefault();
      if (ready) onSubmit();
    }}>
      <label className="chat-prompt-label" htmlFor="question">Câu hỏi tiếng Việt</label>
      <textarea
        ref={inputRef}
        id="question"
        rows={2}
        maxLength={500}
        value={value}
        disabled={readOnly}
        onChange={event => onChange(event.target.value)}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
          if (event.key === "Escape" && pending) {
            event.preventDefault();
            onStop();
          } else if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }
        }}
        placeholder="Hỏi về dòng tiền, tài khoản hoặc thiết bị trong hồ sơ…"
      />
      <div className="chat-prompt-footer">
        <span className="chat-prompt-mode">{mode}</span>
        {pending ? (
          <button type="button" className="chat-prompt-action" onClick={onStop}>Dừng chờ</button>
        ) : (
          <button type="submit" className="chat-prompt-action" disabled={!ready}>Phân tích</button>
        )}
      </div>
    </form>
  );
}
