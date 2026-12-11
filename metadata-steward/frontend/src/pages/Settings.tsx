import { useState } from "react";
import { KeyRound, Save } from "lucide-react";
import { api } from "../api";
import { EmptyState, Loading } from "../components/ui";
import { useAsync } from "../lib/useAsync";

export default function Settings() {
  const { data, loading, error, reload } = useAsync(() => api.settings(), []);
  const [apiKey, setApiKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  if (loading) return <Loading />;
  if (error) return <EmptyState text={error} />;
  const settings = data ?? [];
  const configured = Boolean(settings.find((s) => s.key === "openai_configured")?.value?.value);

  async function saveKey() {
    setSaving(true);
    try {
      await api.saveOpenAIKey(apiKey);
      setApiKey("");
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
      reload();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="grid cols-2" style={{ alignItems: "start" }}>
      <div className="card">
        <div className="card-header">
          <KeyRound size={17} color="#7b5fc7" />
          <div>
            <div className="card-title">OpenAI API key</div>
            <div className="card-sub">Lets agents read documents, recordings and chats, and write answers in Ask</div>
          </div>
        </div>
        <div style={{ marginBottom: 10 }}>
          {configured ? (
            <span className="onto-status onto-status-APPROVED">Language model active</span>
          ) : (
            <span className="onto-status onto-status-DRAFT">No key — sentence-pattern extraction only</span>
          )}
        </div>
        <input
          className="input"
          type="password"
          style={{ width: "100%", marginBottom: 10 }}
          placeholder="sk-..."
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          autoComplete="off"
        />
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button className="btn btn-success btn-sm" onClick={saveKey} disabled={saving || !apiKey.trim()}>
            <Save size={15} /> Save key
          </button>
          {saved && <span className="onto-status onto-status-APPROVED">Saved</span>}
        </div>
        <p className="muted" style={{ margin: "12px 0 0", fontSize: 12 }}>
          Stored in this app's database and used immediately. You can set <code>OPENAI_API_KEY</code> in the environment instead.
          Glossary imports never need a key.
        </p>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Configuration</div>
            <div className="card-sub">Runtime settings</div>
          </div>
        </div>
        <table className="table">
          <tbody>
            {settings
              .filter((s) => s.key !== "openai_configured")
              .map((s) => {
                const val = (s.value as { value?: unknown })?.value ?? JSON.stringify(s.value);
                return (
                  <tr key={s.key}>
                    <td className="mono" style={{ fontSize: 12.5 }}>
                      {s.key}
                    </td>
                    <td>
                      <code>{String(val)}</code>
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
