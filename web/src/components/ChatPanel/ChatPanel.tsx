import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { sendChatMessage } from "@/services/api";
import type { AgentAction, ChatMessage, ChatResponse } from "@/types";
import "./ChatPanel.css";

interface ChatPanelProps {
  veteranUsername: string;
  formId: string;
  /**
   * Optional instant first message from Sarah, rendered without an API call.
   * Used by FormPage to give the veteran an immediate, personalized greeting
   * ("Hi {name}, I have your info on file — should I fill it in?") before
   * any GPT-4o latency. The veteran's response to this message goes to the
   * backend normally.
   */
  scriptedOpener?: string;
  onFormDataUpdate: (formData: Record<string, unknown>) => void;
  onActionsUpdate: (actions: AgentAction[]) => void;
}

function formatTime(date: Date): string {
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function ChatPanel({
  veteranUsername,
  formId,
  scriptedOpener,
  onFormDataUpdate,
  onActionsUpdate,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    scriptedOpener
      ? [
          {
            id: crypto.randomUUID(),
            role: "assistant",
            content: scriptedOpener,
            timestamp: new Date(),
          },
        ]
      : [],
  );
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState<string | undefined>();
  const [loading, setLoading] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    inputRef.current?.focus();
  }, [loading]);

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || loading) return;

    const userMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: text,
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setLoading(true);

    try {
      const result: ChatResponse = await sendChatMessage(
        text,
        formId,
        veteranUsername,
        threadId,
      );

      setThreadId(result.thread_id);

      if (result.form_data && Object.keys(result.form_data).length > 0) {
        onFormDataUpdate(result.form_data);
      }

      if (result.actions && result.actions.length > 0) {
        onActionsUpdate(result.actions);
      }

      const assistantMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: "assistant",
        content: result.response,
        timestamp: new Date(),
        actions: result.actions,
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      const errorMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: "assistant",
        content: `I'm sorry, I encountered an error. ${err instanceof Error ? err.message : "Please try again."}`,
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="chat-panel">
      <div className="chat-panel__header">
        <div className="chat-panel__avatar">SA</div>
        <div>
          <div className="chat-panel__name">Sarah — VA Claims Assistant</div>
          <div className="chat-panel__status">● Online</div>
        </div>
      </div>

      <div
        className="chat-panel__messages"
        role="log"
        aria-label="Chat messages"
      >
        {messages.length === 0 && (
          <div
            style={{
              textAlign: "center",
              color: "var(--va-gray)",
              padding: "var(--va-space-8)",
            }}
          >
            <p
              style={{
                fontSize: "var(--va-font-size-lg)",
                marginBottom: "var(--va-space-2)",
              }}
            >
              Welcome to the VA Form Assistant
            </p>
            <p style={{ fontSize: "var(--va-font-size-sm)" }}>
              Say hello to Sarah to start filing your Intent to File.
            </p>
          </div>
        )}

        {messages.map((msg) => (
          <div key={msg.id} className={`chat-bubble chat-bubble--${msg.role}`}>
            <div>{msg.content}</div>
            {msg.actions && msg.actions.length > 0 && (
              <div className="chat-bubble__actions">
                {msg.actions.map((action, i) => (
                  <span key={i} className="chat-bubble__action-tag">
                    {action.tool.replace(/_/g, " ")}
                  </span>
                ))}
              </div>
            )}
            <div className="chat-bubble__timestamp">
              {formatTime(msg.timestamp)}
            </div>
          </div>
        ))}

        {loading && (
          <div className="chat-typing" aria-label="Sarah is typing">
            <div className="va-typing-dots">
              <span />
              <span />
              <span />
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      <form className="chat-panel__input" onSubmit={handleSend}>
        <input
          ref={inputRef}
          className="va-input"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type your message to Sarah…"
          disabled={loading}
          aria-label="Chat message input"
        />
        <button
          type="submit"
          className="va-button va-button--primary"
          disabled={loading || !input.trim()}
        >
          Send
        </button>
      </form>
    </div>
  );
}
