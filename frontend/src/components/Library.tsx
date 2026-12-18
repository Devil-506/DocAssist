import { useEffect, useRef, useState } from "react";
import {
  listDocuments,
  uploadDocument,
  deleteDocument,
  reindexAll,
  listDbSources,
  previewDbSource,
  createDbSource,
  syncDbSource,
  deleteDbSource,
  type DocumentInfo,
  type DbSourceInfo,
} from "../lib/api";

function formatDate(ts: number): string {
  return new Date(ts * 1000).toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
}

export function Library() {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [category, setCategory] = useState("Non classé");
  const [reindexing, setReindexing] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [dbSources, setDbSources] = useState<DbSourceInfo[] | null>(null);
  const [srcName, setSrcName] = useState("");
  const [srcQuery, setSrcQuery] = useState("");
  const [srcCategory, setSrcCategory] = useState("Base de données");
  const [srcPreview, setSrcPreview] = useState<{ columns: string[]; rows: Record<string, unknown>[] } | null>(null);
  const [srcBusy, setSrcBusy] = useState(false);
  const [srcMessage, setSrcMessage] = useState<string | null>(null);

  async function refreshDbSources() {
    try {
      setDbSources(await listDbSources());
    } catch {
      setDbSources([]);
    }
  }

  async function refresh() {
    try {
      const data = await listDocuments();
      setDocs(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erreur inconnue");
    }
  }

  useEffect(() => {
    refresh();
    refreshDbSources();
  }, []);

  async function handlePreview() {
    setSrcMessage(null);
    try {
      setSrcPreview(await previewDbSource(srcQuery));
    } catch (err) {
      setSrcMessage(`Échec de l'aperçu : ${err instanceof Error ? err.message : "erreur inconnue"}`);
      setSrcPreview(null);
    }
  }

  async function handleCreateSource() {
    setSrcBusy(true);
    setSrcMessage(null);
    try {
      await createDbSource(srcName, srcQuery, srcCategory);
      setSrcMessage(`Source "${srcName}" créée et indexée.`);
      setSrcName("");
      setSrcQuery("");
      setSrcPreview(null);
      await refreshDbSources();
    } catch (err) {
      setSrcMessage(`Échec : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    } finally {
      setSrcBusy(false);
    }
  }

  async function handleSyncSource(id: number) {
    setSrcBusy(true);
    try {
      await syncDbSource(id);
      await refreshDbSources();
    } catch (err) {
      setSrcMessage(`Échec de la synchronisation : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    } finally {
      setSrcBusy(false);
    }
  }

  async function handleDeleteSource(id: number, name: string) {
    if (!confirm(`Supprimer la source "${name}" et son contenu indexé ?`)) return;
    try {
      await deleteDbSource(id);
      await refreshDbSources();
    } catch (err) {
      setSrcMessage(`Échec : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    }
  }

  async function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setMessage(null);
    try {
      const result = await uploadDocument(file, category);
      setMessage(`"${result.filename}" indexé — ${result.chunks_indexed} fragment(s).`);
      await refresh();
    } catch (err) {
      setMessage(`Échec : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleDelete(filename: string) {
    if (!confirm(`Supprimer "${filename}" de l'index ? Cette action est irréversible.`)) return;
    try {
      await deleteDocument(filename);
      await refresh();
    } catch (err) {
      setMessage(`Échec de la suppression : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    }
  }

  async function handleReindex() {
    setReindexing(true);
    setMessage(null);
    try {
      const result = await reindexAll();
      setMessage(`Réindexation complète : ${result.files_indexed} fichier(s), ${result.chunks_indexed} fragment(s).`);
      await refresh();
    } catch (err) {
      setMessage(`Échec : ${err instanceof Error ? err.message : "erreur inconnue"}`);
    } finally {
      setReindexing(false);
    }
  }

  return (
    <div className="panel-view">
      <div className="panel-section">
        <h2>Ajouter un document</h2>
        <div className="upload-row">
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option>Non classé</option>
            <option>Sécurité</option>
            <option>Maintenance</option>
            <option>RH</option>
            <option>Finance</option>
          </select>
          <input ref={fileInputRef} type="file" accept=".pdf,.txt,.md" onChange={handleFileChange} disabled={uploading} />
        </div>
        {uploading && <p className="hint">Indexation en cours…</p>}
        {message && <p className="hint">{message}</p>}
      </div>

      <div className="panel-section">
        <div className="panel-section-header">
          <h2>Documents indexés {docs ? `(${docs.length})` : ""}</h2>
          <button type="button" className="ghost-btn" onClick={handleReindex} disabled={reindexing}>
            {reindexing ? "Réindexation…" : "Réindexer tout"}
          </button>
        </div>

        {error && <p className="hint error-text">{error}</p>}
        {docs === null && !error && <p className="hint">Chargement…</p>}
        {docs && docs.length === 0 && <p className="hint">Aucun document indexé pour l'instant.</p>}

        <div className="doc-list">
          {docs?.map((d) => (
            <div className="doc-row" key={d.id}>
              <div className="doc-info">
                <span className="doc-filename">{d.filename}</span>
                <span className="doc-meta">
                  {d.category} · {d.chunk_count} fragment(s) · {formatDate(d.uploaded_at)}
                </span>
              </div>
              <button type="button" className="danger-btn" onClick={() => handleDelete(d.filename)}>
                Supprimer
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="panel-section">
        <h2>Sources base de données (Mode A — indexation)</h2>
        <p className="hint">
          Connecte une requête SQL en lecture seule ; ses résultats deviennent des contenus interrogeables, comme un
          document. Nécessite <code>DOCASSIST_DB_INGEST_URL</code> configuré côté serveur.
        </p>
        <div className="db-source-form">
          <input
            type="text"
            placeholder="Nom de la source (ex : etat_equipements)"
            value={srcName}
            onChange={(e) => setSrcName(e.target.value)}
          />
          <select value={srcCategory} onChange={(e) => setSrcCategory(e.target.value)}>
            <option>Base de données</option>
            <option>Sécurité</option>
            <option>Maintenance</option>
            <option>RH</option>
            <option>Finance</option>
          </select>
          <textarea
            placeholder="SELECT ... FROM ... (lecture seule uniquement)"
            value={srcQuery}
            onChange={(e) => setSrcQuery(e.target.value)}
            rows={2}
          />
          <div className="db-source-actions">
            <button type="button" className="ghost-btn" onClick={handlePreview} disabled={!srcQuery}>
              Aperçu
            </button>
            <button
              type="button"
              className="ghost-btn primary"
              onClick={handleCreateSource}
              disabled={srcBusy || !srcName || !srcQuery}
            >
              {srcBusy ? "Indexation…" : "Créer et indexer"}
            </button>
          </div>
        </div>

        {srcMessage && <p className="hint">{srcMessage}</p>}

        {srcPreview && (
          <div className="source-excerpt sql-block">
            <table className="result-table">
              <thead>
                <tr>
                  {srcPreview.columns.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {srcPreview.rows.map((r, i) => (
                  <tr key={i}>
                    {srcPreview.columns.map((c) => (
                      <td key={c}>{String(r[c])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="doc-list" style={{ marginTop: 14 }}>
          {dbSources?.map((s) => (
            <div className="doc-row" key={s.id}>
              <div className="doc-info">
                <span className="doc-filename">db:{s.name}</span>
                <span className="doc-meta">
                  {s.category} · {s.row_count} ligne(s)
                  {s.last_synced_at ? ` · synchronisé ${formatDate(s.last_synced_at)}` : ""}
                </span>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <button type="button" className="ghost-btn" onClick={() => handleSyncSource(s.id)} disabled={srcBusy}>
                  Resynchroniser
                </button>
                <button type="button" className="danger-btn" onClick={() => handleDeleteSource(s.id, s.name)}>
                  Supprimer
                </button>
              </div>
            </div>
          ))}
          {dbSources && dbSources.length === 0 && <p className="hint">Aucune source configurée.</p>}
        </div>
      </div>
    </div>
  );
}
